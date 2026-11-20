"""Loopback web server for the ref-to-print viewer.

Serves the page in web/r2p-viewer/, printer profiles, and job files under
jobs/ (manifests, reports, meshes, renderer PNGs) plus /api/jobs. The only write is
POST /api/review: it appends one line to jobs/<job>/review/comments.jsonl or
approvals.jsonl (for a run, the run's job folder) and, for a verdict with a task,
runs `r2p plan gate` through an injectable runner. It needs the per-start token
(X-Review-Token header or ?t=) and a same-origin Origin. The optional --tailnet flag
publishes the server on tailscale serve port 8445 and removes only that entry on exit.
"""

from __future__ import annotations

import argparse
import glob as _glob
import hmac
import json
import os
import re
import secrets
import signal
import subprocess
import sys
import threading
import time
from dataclasses import dataclass
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Callable
from urllib.parse import parse_qs, unquote, urlsplit

DEFAULT_ROOT = Path(__file__).resolve().parents[1]
HTTPS_PORT = 8445
_LOOPBACK = frozenset({"127.0.0.1", "localhost", "::1"})

# Mirror of the step order in r2p/state.py (ORDER); kept here so the viewer
# imports nothing from the driver.
STEPS = ("S0", "S1", "G1", "S2", "G2", "S3", "G3", "S4")
GATES = ("G1", "G2", "G3")

_SEG = r"[A-Za-z0-9_-][A-Za-z0-9_.-]*"  # no leading dot, so "." and ".." never match
_JOBFILE = r"(?:parts\.manifest|job\.state|brief|form\.manifest)\.json"

_CTYPES = {
    ".html": "text/html; charset=utf-8",
    ".mjs": "text/javascript",
    ".js": "text/javascript",
    ".css": "text/css",
    ".json": "application/json",
    ".stl": "model/stl",
    ".png": "image/png",
}


MAX_REVIEW_BYTES = 16 * 1024
_TASK = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.-]{0,63}")
_review_lock = threading.Lock()


class LaunchError(RuntimeError):
    """A tailnet step refused or failed; printed as one line by main()."""


@dataclass
class CmdResult:
    returncode: int
    stdout: str
    stderr: str


def _text(value: object) -> str:
    if value is None:
        return ""
    if isinstance(value, bytes):
        return value.decode("utf-8", errors="replace")
    return str(value)


def run(cmd: list[str], timeout: float = 15.0) -> CmdResult:
    """Run one command. Never raises: 127 for a missing binary, 124 for a timeout."""
    try:
        proc = subprocess.run(
            cmd, capture_output=True, text=True, timeout=timeout, check=False
        )
    except FileNotFoundError as exc:
        return CmdResult(127, "", f"{cmd[0]}: not found ({exc})")
    except subprocess.TimeoutExpired as exc:
        return CmdResult(124, _text(exc.stdout), _text(exc.stderr) or f"timed out after {timeout}s")
    except OSError as exc:
        return CmdResult(126, "", f"{cmd[0]}: {exc}")
    return CmdResult(proc.returncode, proc.stdout, proc.stderr)


# ---------------------------------------------------------------- file access


def _host_name(value: str) -> str | None:
    """Hostname from a Host header or extra host: drops brackets and any port."""
    v = value.strip().lower()
    if not v:
        return None
    if v.startswith("["):
        end = v.find("]")
        if end < 0:
            return None
        rest = v[end + 1 :]
        if rest and not rest.startswith(":"):
            return None
        return v[1:end]
    if v.count(":") == 1:
        return v.split(":", 1)[0]
    return v  # a plain name, or a bare IPv6 address such as ::1


def _map_path(path: str) -> str | None:
    """Map an unquoted request path to a path relative to the root, or None."""
    if path == "/web/r2p-viewer/":
        return "web/r2p-viewer/index.html"
    m = re.fullmatch(rf"/web/r2p-viewer/({_SEG}\.(?:html|mjs|css|json))", path)
    if m:
        return f"web/r2p-viewer/{m.group(1)}"
    m = re.fullmatch(rf"/printer/({_SEG}\.json)", path)
    if m:
        return f"printer/{m.group(1)}"
    m = re.fullmatch(rf"/jobs/({_SEG})/({_JOBFILE})", path)
    if m:
        return f"jobs/{m.group(1)}/{m.group(2)}"
    m = re.fullmatch(rf"/jobs/({_SEG})/(reports/{_SEG}\.json)", path)
    if m:
        return f"jobs/{m.group(1)}/{m.group(2)}"
    m = re.fullmatch(rf"/jobs/({_SEG})/(parts/{_SEG}\.stl)", path)
    if m:
        return f"jobs/{m.group(1)}/{m.group(2)}"
    m = re.fullmatch(rf"/jobs/({_SEG})/(views/(?:{_SEG}/)*{_SEG}\.png)", path)
    if m:
        return f"jobs/{m.group(1)}/{m.group(2)}"
    return None


def _safe_file(root: Path, rel: str) -> Path | None:
    """The file at root/rel if it resolves inside its top folder, else None."""
    try:
        allowed = (root / rel.split("/", 1)[0]).resolve(strict=True)
        target = (root / rel).resolve()
    except OSError:
        return None
    if not target.is_relative_to(allowed) or not target.is_file():
        return None
    return target


def _safe_in(allowed: Path, path: Path) -> Path | None:
    """`path` resolved, if it is a file inside the resolved folder `allowed`, else None."""
    try:
        allowed = allowed.resolve(strict=True)
        target = path.resolve()
    except (OSError, RuntimeError):
        return None
    if not target.is_relative_to(allowed) or not target.is_file():
        return None
    return target


def _read_json_at(allowed: Path, path: Path) -> object | None:
    target = _safe_in(allowed, path)
    if target is None:
        return None
    try:
        return json.loads(target.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None


def _read_json(root: Path, rel: str) -> object | None:
    target = _safe_file(root, rel)
    if target is None:
        return None
    try:
        return json.loads(target.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None


def _describe(allowed: Path, jobdir: Path, name: str) -> dict | None:
    """One /api/jobs entry for `jobdir`, reading only files that stay inside `allowed`."""
    if _safe_in(allowed, jobdir / "parts.manifest.json") is None:
        return None
    manifest = _read_json_at(allowed, jobdir / "parts.manifest.json")
    parts = manifest.get("parts") if isinstance(manifest, dict) else None
    parts_count = len(parts) if isinstance(parts, list) else 0

    brief = _read_json_at(allowed, jobdir / "brief.json")
    printer = brief.get("printer") if isinstance(brief, dict) else None
    if isinstance(printer, str) and printer.endswith(".json"):
        printer = printer[: -len(".json")]
    elif not isinstance(printer, str):
        printer = None

    state = _read_json_at(allowed, jobdir / "job.state.json")
    steps = state.get("steps") if isinstance(state, dict) else None
    if not isinstance(steps, dict):
        steps = {}

    def status(step: str, steps: dict = steps) -> str | None:
        s = steps.get(step)
        value = s.get("status") if isinstance(s, dict) else None
        return value if isinstance(value, str) else None

    next_step = None
    if isinstance(state, dict):
        next_step = next((s for s in STEPS if status(s) != "done"), None)
    gates = {g: status(g) or "pending" for g in GATES}

    reports: list[str] = []
    rdir = jobdir / "reports"
    if rdir.is_dir():
        for f in sorted(rdir.glob("*.json"), key=lambda p: p.name):
            if re.fullmatch(_SEG, f.name) and _safe_in(allowed, f):
                reports.append(f"reports/{f.name}")

    return {
        "job": name,
        "parts": parts_count,
        "printer": printer,
        "next": next_step,
        "gates": gates,
        "reports": reports,
    }


def _run_name(pattern: str, match: Path) -> str:
    """RUN for a glob match: the match's path component at the position of the pattern's
    first wildcard component (so '/w/*/pipelines/ref-to-print' gives the folder under /w/).
    A pattern without a wildcard falls back to the match's 3rd-from-last path component."""
    pparts = Path(pattern).parts
    idx = next((i for i, c in enumerate(pparts) if _glob.has_magic(c)), None)
    mparts = match.parts
    if idx is not None and idx < len(mparts):
        return mparts[idx]
    return mparts[-3] if len(mparts) >= 3 else ""


def _run_jobs(globs: tuple[str, ...]) -> dict[str, tuple[str, Path, Path]]:
    """Rescan the run globs: job id '<RUN>--<job>' -> (run, matched folder, job folder).

    Matched folders are resolved; a job folder that resolves outside its matched
    folder (a symlink) is skipped. Names outside [A-Za-z0-9._-] are skipped."""
    found: dict[str, tuple[str, Path, Path]] = {}
    for pattern in globs:
        for m in sorted(_glob.glob(pattern)):
            match = Path(m)
            try:
                folder = match.resolve(strict=True)
            except (OSError, RuntimeError):
                continue
            run = _run_name(pattern, match)
            if not folder.is_dir() or not re.fullmatch(_SEG, run):
                continue
            jobs_dir = folder / "jobs"
            if not jobs_dir.is_dir():
                continue
            for entry in sorted(jobs_dir.iterdir(), key=lambda e: e.name):
                if not re.fullmatch(_SEG, entry.name) or not entry.is_dir():
                    continue
                try:
                    if not entry.resolve().is_relative_to(folder):
                        continue
                except (OSError, RuntimeError):
                    continue
                found.setdefault(f"{run}--{entry.name}", (run, folder, entry))
    return found


def list_jobs(root: Path, runs_globs: tuple[str, ...] = ()) -> dict:
    """The /api/jobs payload: jobs with a parts.manifest.json, sorted by name.

    Run-glob jobs follow, as '<RUN>--<job>' with an extra "run" key."""
    jobs: list[dict] = []
    jobs_dir = root / "jobs"
    if jobs_dir.is_dir():
        for entry in sorted(jobs_dir.iterdir(), key=lambda e: e.name):
            if not re.fullmatch(_SEG, entry.name) or not entry.is_dir():
                continue
            item = _describe(root / "jobs", entry, entry.name)
            if item:
                jobs.append(item)
    taken = {j["job"] for j in jobs}
    for jid, (run, folder, jobdir) in sorted(_run_jobs(runs_globs).items()):
        if jid in taken:
            continue
        item = _describe(folder, jobdir, jid)
        if item:
            item["run"] = run
            jobs.append(item)
    return {"jobs": jobs}


# ---------------------------------------------------------------- review (POST)


class ReviewError(Exception):
    """A refused review request: carries the HTTP status and a one-line reason."""

    def __init__(self, status: int, message: str) -> None:
        super().__init__(message)
        self.status, self.message = status, message


Runner = Callable[[list[str], Path], CmdResult]


def default_runner(cmd: list[str], cwd: Path) -> CmdResult:
    """Run the plan command in the pipeline folder (it may take a while: uv can sync)."""
    try:
        proc = subprocess.run(cmd, capture_output=True, text=True, timeout=120, check=False, cwd=cwd)
    except FileNotFoundError as exc:
        return CmdResult(127, "", f"{cmd[0]}: not found ({exc})")
    except subprocess.TimeoutExpired as exc:
        return CmdResult(124, _text(exc.stdout), _text(exc.stderr) or "timed out after 120s")
    except OSError as exc:
        return CmdResult(126, "", f"{cmd[0]}: {exc}")
    return CmdResult(proc.returncode, proc.stdout, proc.stderr)


def _job_folder(root: Path, runs_globs: tuple[str, ...], job: object) -> Path:
    """The resolved folder of a served job (plain or '<RUN>--<job>'); ReviewError if bad or unknown."""
    if not isinstance(job, str) or not re.fullmatch(_SEG, job):
        raise ReviewError(400, "bad job name")
    plain = root / "jobs" / job
    if plain.is_dir():
        allowed, folder = root / "jobs", plain
    else:
        hit = _run_jobs(runs_globs).get(job) if runs_globs and "--" in job else None
        if hit is None:
            raise ReviewError(404, "unknown job")
        allowed, folder = hit[1], hit[2]
    try:
        resolved = folder.resolve(strict=True)
        if not resolved.is_relative_to(allowed.resolve(strict=True)):
            raise ReviewError(400, "bad job path")
    except (OSError, RuntimeError):
        raise ReviewError(404, "unknown job") from None
    return resolved


def _short(value: object, limit: int, what: str, required: bool = False) -> str | None:
    if value is None or value == "":
        if required:
            raise ReviewError(400, f"{what} is required")
        return None
    if not isinstance(value, str) or len(value) > limit or "\x00" in value:
        raise ReviewError(400, f"bad {what}")
    return value


def parse_review(doc: object) -> dict:
    """Validate a review body: {job, part, joint?, xyz?, text?, verdict?, task?, gate?}."""
    if not isinstance(doc, dict):
        raise ReviewError(400, "body must be a JSON object")
    out: dict = {
        "job": _short(doc.get("job"), 200, "job", True),
        "part": _short(doc.get("part"), 200, "part", True),
        "joint": _short(doc.get("joint"), 200, "joint"),
        "text": _short(doc.get("text"), 4000, "text"),
        "gate": _short(doc.get("gate"), 32, "gate"),
        "task": _short(doc.get("task"), 64, "task"),
        "verdict": doc.get("verdict"),
        "xyz": doc.get("xyz"),
    }
    if out["verdict"] is not None and out["verdict"] not in ("approve", "revise"):
        raise ReviewError(400, "verdict must be approve or revise")
    if out["task"] is not None and not _TASK.fullmatch(out["task"]):
        raise ReviewError(400, "bad task id")
    xyz = out["xyz"]
    if xyz is not None and not (
        isinstance(xyz, list) and len(xyz) == 3
        and all(isinstance(v, (int, float)) and not isinstance(v, bool) and abs(v) < 1e6 for v in xyz)
    ):
        raise ReviewError(400, "xyz must be three numbers")
    if out["verdict"] is None and not out["text"]:
        raise ReviewError(400, "need text or a verdict")
    return out


def _append_line(folder: Path, name: str, line: dict) -> None:
    review = folder / "review"
    review.mkdir(exist_ok=True)
    if not review.resolve().is_relative_to(folder):
        raise ReviewError(400, "bad review folder")
    data = (json.dumps(line, ensure_ascii=False) + "\n").encode("utf-8")
    with _review_lock:
        try:
            fd = os.open(review / name, os.O_WRONLY | os.O_APPEND | os.O_CREAT | os.O_NOFOLLOW, 0o644)
        except OSError:
            raise ReviewError(400, "bad review file") from None
        try:
            os.write(fd, data)
        finally:
            os.close(fd)


def handle_review(doc: object, root: Path, runs_globs: tuple[str, ...], runner: Runner) -> dict:
    """Record one review action and return the JSON reply. Raises ReviewError for a refusal."""
    req = parse_review(doc)
    folder = _job_folder(root, runs_globs, req["job"])
    ts = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
    if req["verdict"] is None:
        _append_line(folder, "comments.jsonl", {
            "ts": ts, "job": req["job"], "part": req["part"], "joint": req["joint"],
            "xyz": req["xyz"], "text": req["text"], "by": "viewer"})
        return {"ok": True, "recorded": "comments"}
    _append_line(folder, "approvals.jsonl", {
        "ts": ts, "job": req["job"], "task": req["task"], "gate": req["gate"], "part": req["part"],
        "joint": req["joint"], "verdict": req["verdict"], "comment": req["text"] or "", "by": "viewer"})
    reply: dict = {"ok": True, "recorded": "approvals"}
    if req["task"] is None:
        reply["plan"] = "skipped"
        return reply
    cmd = ["uv", "run", "python", "-m", "r2p.cli", "plan", "gate", "--job-dir", str(folder), "--task", req["task"],
           "--verdict", req["verdict"], "--comment", req["text"] or "", "--by", "viewer"]
    res = runner(cmd, Path(root))
    err = res.stderr or ""
    if res.returncode == 0:
        reply["plan"] = "ok"
    elif res.returncode == 2 and "invalid choice" in err and "plan" in err:
        reply["plan"] = "skipped"   # r2p plan is not written yet: the verdict is recorded only
    else:
        reply["plan"] = "failed"
        reply["detail"] = (err.strip() or res.stdout.strip())[-300:]
    return reply


# ----------------------------------------------------------------- HTTP server


class _Handler(BaseHTTPRequestHandler):
    root: Path = DEFAULT_ROOT
    allowed_hosts: frozenset[str] = _LOOPBACK
    runs_globs: tuple[str, ...] = ()
    token: str = ""
    runner: Runner = staticmethod(default_runner)

    def log_message(self, format: str, *args: object) -> None:
        sys.stderr.write(f"viewer: {format % args}\n")

    def parse_request(self) -> bool:
        """Host and method checks run before dispatch; a refusal is answered here."""
        if not super().parse_request():
            return False
        if _host_name(self.headers.get("Host") or "") not in self.allowed_hosts:
            self._reply(403, b"forbidden host\n", "text/plain; charset=utf-8")
            return False
        if self.command == "POST" and urlsplit(self.path).path == "/api/review":
            return True
        if self.command not in ("GET", "HEAD"):
            self._reply(
                405, b"method not allowed\n", "text/plain; charset=utf-8", [("Allow", "GET, HEAD")]
            )
            return False
        return True

    def do_GET(self) -> None:
        self._route()

    def do_HEAD(self) -> None:
        self._route()

    def do_POST(self) -> None:
        """POST /api/review only (parse_request lets nothing else through)."""
        query = parse_qs(urlsplit(self.path).query)
        given = self.headers.get("X-Review-Token") or (query.get("t") or [""])[0]
        if not self.token or not hmac.compare_digest(given.encode("utf-8"), self.token.encode("utf-8")):
            self._json(403, {"ok": False, "error": "bad or missing review token"})
            return
        origin = self.headers.get("Origin")
        if origin is not None and (
            origin == "null" or urlsplit(origin).netloc.lower() != (self.headers.get("Host") or "").strip().lower()
        ):
            self._json(403, {"ok": False, "error": "foreign origin"})
            return
        try:
            length = int(self.headers.get("Content-Length") or "")
        except ValueError:
            self._json(411, {"ok": False, "error": "Content-Length required"})
            return
        if length < 0 or length > MAX_REVIEW_BYTES:
            self.close_connection = True
            self._json(413, {"ok": False, "error": f"body over {MAX_REVIEW_BYTES} bytes"})
            return
        try:
            doc = json.loads(self.rfile.read(length).decode("utf-8"))
        except (ValueError, UnicodeDecodeError):
            self._json(400, {"ok": False, "error": "body is not JSON"})
            return
        try:
            reply = handle_review(doc, self.root, self.runs_globs, type(self).runner)
        except ReviewError as exc:
            self._json(exc.status, {"ok": False, "error": exc.message})
            return
        except OSError as exc:
            self._json(500, {"ok": False, "error": f"could not write: {exc}"})
            return
        self._json(200, reply)

    def _json(self, status: int, doc: dict) -> None:
        self._reply(status, (json.dumps(doc) + "\n").encode("utf-8"), "application/json")

    def _route(self) -> None:
        path = unquote(self.path.split("?", 1)[0])
        head = self.command == "HEAD"
        if path == "/":
            self._reply(302, b"", "text/plain; charset=utf-8", [("Location", "/web/r2p-viewer/")], head)
            return
        if path == "/api/jobs":
            body = (json.dumps(list_jobs(self.root, self.runs_globs), indent=2) + "\n").encode("utf-8")
            self._reply(200, body, "application/json", [], head)
            return
        rel = _map_path(path)
        target = self._resolve(rel) if rel else None
        ctype = _CTYPES.get(target.suffix.lower()) if target else None
        if target is None or ctype is None:
            self._reply(404, b"not found\n", "text/plain; charset=utf-8", [], head)
            return
        try:
            body = target.read_bytes()
        except OSError:
            self._reply(404, b"not found\n", "text/plain; charset=utf-8", [], head)
            return
        self._reply(200, body, ctype, [], head)

    def _resolve(self, rel: str) -> Path | None:
        """The file for a mapped path; a run-glob job id resolves into its matched folder."""
        m = re.fullmatch(r"jobs/([^/]+)/(.+)", rel)
        if m and self.runs_globs and "--" in m.group(1) and not (self.root / "jobs" / m.group(1)).is_dir():
            hit = _run_jobs(self.runs_globs).get(m.group(1))
            if hit is None:
                return None
            _run, folder, jobdir = hit
            return _safe_in(folder, jobdir / m.group(2))
        return _safe_file(self.root, rel)

    def _reply(
        self,
        status: int,
        body: bytes,
        ctype: str,
        headers: list[tuple[str, str]] | tuple = (),
        head: bool = False,
    ) -> None:
        self.send_response(status)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        for key, value in headers:
            self.send_header(key, value)
        self.end_headers()
        if not head and body:
            self.wfile.write(body)
            self.wfile.flush()


def make_server(
    root: Path,
    port: int = 0,
    extra_hosts: tuple[str, ...] = (),
    runs_globs: tuple[str, ...] = (),
    token: str | None = None,
    runner: Runner | None = None,
) -> ThreadingHTTPServer:
    """A loopback server for the pipeline folder `root`. Port 0 picks a free port.

    `token` (default: random) is the review token, kept as server.review_token. `runner(cmd, cwd)`
    runs the plan command; tests inject a fake."""
    root = Path(root).resolve()
    allowed = set(_LOOPBACK)
    for host in extra_hosts:
        name = _host_name(host)
        if name:
            allowed.add(name)
    handler = type(
        "ViewerHandler",
        (_Handler,),
        {"root": root, "allowed_hosts": frozenset(allowed), "runs_globs": tuple(runs_globs),
         "token": token or secrets.token_urlsafe(24), "runner": staticmethod(runner or default_runner)},
    )
    server = ThreadingHTTPServer(("127.0.0.1", port), handler)
    server.review_token = handler.token  # type: ignore[attr-defined]
    return server


# --------------------------------------------------------------------- tailnet


def served_ports() -> set[int]:
    """Ports that `tailscale serve status --json` currently serves (TCP and Web keys)."""
    result = run(["tailscale", "serve", "status", "--json"])
    if result.returncode != 0:
        # Unknown state must not look like a free port: refuse rather than risk clobbering 8445.
        raise LaunchError(f"`tailscale serve status` failed ({result.returncode}): {result.stderr.strip()}")
    try:
        data = json.loads(result.stdout)
    except (ValueError, TypeError):
        return set()
    ports: set[int] = set()
    if not isinstance(data, dict):
        return ports
    tcp = data.get("TCP")
    if isinstance(tcp, dict):
        for key in tcp:
            try:
                ports.add(int(key))
            except (TypeError, ValueError):
                pass
    web = data.get("Web")
    if isinstance(web, dict):
        for key in web:
            try:
                ports.add(int(str(key).rsplit(":", 1)[-1]))
            except (TypeError, ValueError):
                pass
    return ports


def dns_name() -> str:
    """This machine's tailnet DNS name, from `tailscale status --json`, without the trailing dot."""
    result = run(["tailscale", "status", "--json"])
    try:
        name = json.loads(result.stdout)["Self"]["DNSName"]
    except (ValueError, KeyError, TypeError):
        name = None
    if result.returncode != 0 or not isinstance(name, str) or not name.strip():
        detail = (result.stderr or result.stdout).strip() or "no DNSName in output"
        raise LaunchError(f"could not read the tailnet DNS name: {detail}")
    return name.strip().rstrip(".")


def tailnet_up(local_port: int) -> str:
    """Publish 127.0.0.1:local_port on tailnet port 8445 and return the https URL."""
    if HTTPS_PORT in served_ports():
        raise LaunchError(
            f"port {HTTPS_PORT} is already served (is `hanger up` running?); stop it first"
        )
    host = dns_name()
    result = run(
        [
            "tailscale",
            "serve",
            "--bg",
            f"--https={HTTPS_PORT}",
            f"http://127.0.0.1:{local_port}",
        ]
    )
    if result.returncode != 0:
        detail = (result.stderr or result.stdout).strip() or "no output"
        raise LaunchError(f"tailscale serve failed (exit {result.returncode}): {detail}")
    return f"https://{host}:{HTTPS_PORT}/"


def tailnet_down() -> CmdResult:
    """Remove only the port 8445 serve entry."""
    return run(["tailscale", "serve", f"--https={HTTPS_PORT}", "off"])


# ------------------------------------------------------------------------ CLI


def _raise_interrupt(signum: int, frame: object) -> None:
    raise KeyboardInterrupt


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="viewer.serve",
        description="Read-only web viewer for ref-to-print jobs (loopback only).",
    )
    parser.add_argument("--port", type=int, default=0, help="local port (default: any free port)")
    parser.add_argument(
        "--root", type=Path, default=DEFAULT_ROOT, help="pipeline folder (default: this project)"
    )
    parser.add_argument(
        "--tailnet", action="store_true", help=f"also publish on tailscale serve port {HTTPS_PORT}"
    )
    parser.add_argument(
        "--runs-glob",
        action="append",
        default=[],
        metavar="GLOB",
        help="repeatable; each match is a pipeline folder whose jobs/<job>/ is served as "
        "<RUN>--<job> (RUN = folder name at the glob's first '*'); rescanned per request",
    )
    args = parser.parse_args(argv)

    extra: tuple[str, ...] = ()
    if args.tailnet:
        try:
            extra = (dns_name(),)
        except LaunchError as exc:
            print(f"viewer.serve: {exc}", file=sys.stderr)
            return 2

    server = make_server(args.root, args.port, extra, tuple(args.runs_glob))
    port = server.server_address[1]
    tailnet_on = False
    try:
        tok = server.review_token  # type: ignore[attr-defined]
        print(f"viewer: http://127.0.0.1:{port}/web/r2p-viewer/?t={tok}", flush=True)
        print(f"from the Mac: ssh -N -L {port}:127.0.0.1:{port} ciara-ai  (then open the URL above)", flush=True)
        print(f"review token: {tok}  (add &t=TOKEN to a ?job= link to comment or approve)", flush=True)
        if args.tailnet:
            try:
                url = tailnet_up(port)
            except LaunchError as exc:
                print(f"viewer.serve: {exc}", file=sys.stderr)
                return 2
            tailnet_on = True
            print(f"tailnet: {url}web/r2p-viewer/?t={tok}", flush=True)
            signal.signal(signal.SIGTERM, _raise_interrupt)
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        if tailnet_on:
            off = tailnet_down()
            if off.returncode != 0:
                detail = (off.stderr or off.stdout).strip()
                print(f"viewer.serve: could not remove port {HTTPS_PORT}: {detail}", file=sys.stderr)
        server.server_close()
    return 0


if __name__ == "__main__":
    sys.exit(main())
