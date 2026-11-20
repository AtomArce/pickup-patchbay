"""plan.md store: the one state file of a design job (docs/design-process.md).

Only this module rewrites the header and task blocks. Every write is atomic (temp file +
os.replace) and happens under an flock on `<job_dir>/.plan.lock`. Reads need no lock.
"""

from __future__ import annotations

import argparse
import contextlib
import copy
import fcntl
import json
import os
import re
import subprocess
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterator

import yaml

from r2p.state import UserError

ROOT = Path(__file__).resolve().parent.parent  # pipelines/ref-to-print
# Task checks run from the repo root, the same cwd a dsh card check gets in its worktree, so one
# check string works in both places (write "cd pipelines/ref-to-print && ..." for pipeline commands).
CHECK_CWD = ROOT.parent.parent
PHASES = ["align", "plan", "implement", "verify", "done"]
KINDS = ["spec", "question", "study", "model", "check", "review", "fix", "verify"]
# The lead does spec, question and verify tasks (and fixes under a spec task); workers pull the rest.
LEAD_KINDS = {"spec", "question", "verify"}
GATE_NAMES = ["spec", "part"]
LEADS = ["dsh:flash-q4", "dsh:flash", "dsh:deepseek", "claude"]
# Which kinds may be pulled in each phase. `plan` belongs to the lead; `done` has no work.
PHASE_KINDS: dict[str, set[str]] = {
    # align: the lead's spec work, plus `study` tasks (references, cameras, blockout, parameter fits) that workers pull
    "align": {"spec", "question", "study", "check", "fix"}, "plan": set(), "implement": set(KINDS),
    "verify": {"verify", "check", "fix", "review"}, "done": set(),
}
TASK_KEYS = ["id", "parent", "title", "kind", "contract", "check", "owns", "deps", "status",
             "claimed_by", "gate", "result", "notes"]
CHECK_TIMEOUT_S = 900
DEFAULT_BUDGET = {"max_tasks": 300, "max_depth": 10}
DEFAULT_PREAMBLE = ("# Design plan: {job}\n(free text: goals, notes; r2p plan keeps everything above "
                    "\"## Header\" unchanged)\n\n")


class _Loader(yaml.SafeLoader):
    """Safe loader that keeps timestamps as strings, so the header round-trips."""


_Loader.yaml_implicit_resolvers = {
    k: [(tag, rx) for tag, rx in v if tag != "tag:yaml.org,2002:timestamp"]
    for k, v in yaml.SafeLoader.yaml_implicit_resolvers.items()}


def _dump(data: Any) -> str:
    return yaml.safe_dump(data, sort_keys=False, default_flow_style=False, allow_unicode=True, width=10**6)


def now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%MZ")


def natural_key(task_id: str) -> list[Any]:
    """T2 < T10 < T10.1; split into text and int parts, alternating."""
    return [int(p) if i % 2 else p for i, p in enumerate(re.split(r"(\d+)", task_id))]


def depth(task_id: str) -> int:
    return task_id.count(".") + 1


class Plan:
    """In-memory plan.md: raw preamble text, header dict, task dicts in file order."""

    def __init__(self, preamble: str, header: dict[str, Any], tasks: list[dict[str, Any]]) -> None:
        self.preamble, self.header, self.tasks = preamble, header, tasks

    def get(self, task_id: str) -> dict[str, Any]:
        for t in self.tasks:
            if t["id"] == task_id:
                return t
        raise UserError(f"unknown task id {task_id}")

    def children(self, task_id: str) -> list[dict[str, Any]]:
        return [t for t in self.tasks if t.get("parent") == task_id]

    def render(self) -> str:
        out = [self.preamble, "## Header\n```yaml\n", _dump(self.header), "```\n\n## Tasks\n"]
        for t in self.tasks:
            ordered = {k: t[k] for k in TASK_KEYS if k in t}
            ordered.update({k: v for k, v in t.items() if k not in ordered})
            out.append("```yaml\n" + _dump(ordered) + "```\n\n")
        text = "".join(out)
        return text if self.tasks else text.rstrip("\n") + "\n"


def plan_path(job_dir: Path) -> Path:
    return Path(job_dir) / "plan.md"


def parse(text: str) -> Plan:
    m = re.search(r"^## Header[ \t]*$", text, re.M)
    if not m:
        raise UserError("plan.md has no '## Header' section")
    preamble, rest = text[:m.start()], text[m.end():]
    t = re.search(r"^## Tasks[ \t]*$", rest, re.M)
    head_text, task_text = (rest[:t.start()], rest[t.end():]) if t else (rest, "")
    blocks = re.findall(r"```yaml\n(.*?)```", head_text, re.S)
    if len(blocks) != 1:
        raise UserError("plan.md '## Header' must hold exactly one yaml block")
    try:
        header = yaml.load(blocks[0], Loader=_Loader)
        tasks = [yaml.load(b, Loader=_Loader) for b in re.findall(r"```yaml\n(.*?)```", task_text, re.S)]
    except yaml.YAMLError as e:
        raise UserError(f"plan.md has invalid YAML: {e}") from e
    if not isinstance(header, dict) or not all(isinstance(x, dict) and "id" in x for x in tasks):
        raise UserError("plan.md header or task blocks are malformed")
    for x in tasks:
        x.setdefault("deps", [])
        x.setdefault("owns", [])
        x.setdefault("notes", [])
        x.setdefault("parent", None)
        x.setdefault("status", "open")
    return Plan(preamble, header, tasks)


def load(job_dir: Path) -> Plan:
    path = plan_path(job_dir)
    if not path.is_file():
        raise UserError(f"no plan for this job ({path}); run: r2p plan init --job-dir {job_dir}")
    return parse(path.read_bytes().decode("utf-8"))


def _save(job_dir: Path, plan: Plan) -> None:
    path = plan_path(job_dir)
    tmp = path.with_name(f"{path.name}.{os.getpid()}.tmp")
    tmp.write_bytes(plan.render().encode("utf-8"))
    os.replace(tmp, path)


@contextlib.contextmanager
def locked(job_dir: Path) -> Iterator[None]:
    Path(job_dir).mkdir(parents=True, exist_ok=True)
    with open(Path(job_dir) / ".plan.lock", "a") as f:
        fcntl.flock(f, fcntl.LOCK_EX)
        try:
            yield
        finally:
            fcntl.flock(f, fcntl.LOCK_UN)


@contextlib.contextmanager
def edit(job_dir: Path) -> Iterator[Plan]:
    """Lock, load, yield the plan, auto-finish split parents, save. An error saves nothing."""
    with locked(job_dir):
        plan = load(job_dir)
        yield plan
        settle(plan)
        _save(job_dir, plan)


# ---------------------------------------------------------------- rules

def settle(plan: Plan) -> None:
    """A `blocked` parent whose children are all done turns done (repeats up the tree)."""
    changed = True
    while changed:
        changed = False
        for t in plan.tasks:
            kids = plan.children(t["id"])
            if t["status"] == "blocked" and kids and all(k["status"] == "done" for k in kids):
                if t.pop("regate", False):
                    # sent back at a human gate: the fix is done, but only Atom can pass the gate again
                    t["status"] = "open"
                    add_note(t, "plan", f"fix done; needs a new {t.get('gate')} gate (re-gate)")
                else:
                    t["status"] = "done"
                    add_note(t, "plan", "all children done")
                changed = True


def add_note(task: dict[str, Any], who: str, text: str) -> None:
    task.setdefault("notes", []).append(f"{now()} {who}: {text}")


def is_ready(plan: Plan, t: dict[str, Any]) -> bool:
    """open, deps done, phase allows the kind, parent is not waiting on a human or failed.

    A `blocked` parent does NOT block its children: blocked means "waiting for children"
    (split, or a gate revise), and the children are what unblock it.
    """
    if t["status"] != "open" or t["kind"] not in PHASE_KINDS.get(plan.header.get("phase"), set()):
        return False
    if any(plan.get(d)["status"] != "done" for d in t.get("deps") or []):
        return False
    par = t.get("parent")
    return par is None or plan.get(par)["status"] not in ("needs_human", "failed")


def is_lead_work(plan: Plan, t: dict[str, Any]) -> bool:
    """spec/question/verify tasks, and any fix whose parent is lead work (e.g. a spec sent back at its gate)."""
    if t["kind"] in LEAD_KINDS:
        return True
    par = t.get("parent")
    return t["kind"] == "fix" and par is not None and is_lead_work(plan, plan.get(par))


def _next(plan: Plan) -> dict[str, Any] | None:
    ready = [t for t in plan.tasks if is_ready(plan, t)]
    return min(ready, key=lambda t: natural_key(t["id"])) if ready else None


def _add(plan: Plan, parent: str | None, f: dict[str, Any]) -> dict[str, Any]:
    budget = {**DEFAULT_BUDGET, **(plan.header.get("budget") or {})}
    title = f.get("title")
    if not title:
        raise UserError("add: title is required")
    kind = f.get("kind") or "model"
    if kind not in KINDS:
        raise UserError(f"add: kind must be one of {' '.join(KINDS)}, got {kind}")
    if len(plan.tasks) >= budget["max_tasks"]:
        raise UserError(f"add refused: budget max_tasks {budget['max_tasks']} reached")
    if parent is None:
        n = max((int(t["id"][1:]) for t in plan.tasks if t.get("parent") is None and t["id"][1:].isdigit()),
                default=0) + 1
        new_id = f"T{n}"
    else:
        plan.get(parent)
        n = max((int(t["id"].rsplit(".", 1)[1]) for t in plan.children(parent)), default=0) + 1
        new_id = f"{parent}.{n}"
    if depth(new_id) > budget["max_depth"]:
        raise UserError(f"add refused: {new_id} is deeper than budget max_depth {budget['max_depth']}")
    deps = list(f.get("deps") or [])
    for d in deps:
        plan.get(d)
    task = {"id": new_id, "parent": parent, "title": title, "kind": kind, "contract": f.get("contract"),
            "check": f.get("check") or "human", "owns": list(f.get("owns") or []), "deps": deps,
            "status": "open", "claimed_by": None, "gate": None, "result": None, "notes": []}
    plan.tasks.append(task)
    return task


def _live(plan: Plan, task_id: str, *allowed: str) -> dict[str, Any]:
    t = plan.get(task_id)
    if allowed and t["status"] not in allowed:
        raise UserError(f"{task_id} is {t['status']}; expected {' or '.join(allowed)}")
    return t


def run_check(command: str, cwd: Path) -> tuple[int, str]:
    """The one place a task check starts. Tests may replace it."""
    try:
        p = subprocess.run(command, shell=True, cwd=cwd, capture_output=True, text=True,
                           timeout=CHECK_TIMEOUT_S)
    except (OSError, subprocess.TimeoutExpired) as e:
        return 127, str(e)
    return p.returncode, (p.stdout + p.stderr)


def _done(plan: Plan, task_id: str, result: str | None, run: bool, by: str = "plan") -> bool:
    t = _live(plan, task_id, "open", "claimed")
    cmd = (t.get("check") or "human").strip()
    if run and cmd != "human":
        rc, out = run_check(cmd, CHECK_CWD)
        if rc != 0:
            tail = " ".join(out.strip().splitlines()[-3:])[:300]
            t["status"], t["result"] = "failed", f"check failed (exit {rc}): {tail}"
            add_note(t, by, t["result"])
            return False
    t["status"] = "done"
    t["result"] = result if result is not None else t.get("result")
    add_note(t, by, f"done: {result or '-'}")
    return True


# ---------------------------------------------------------------- public API

def init(job_dir: Path, lead: str = "dsh:flash-q4", gates: list[str] | None = None,
         budget: dict[str, int] | None = None) -> Plan:
    job_dir = Path(job_dir)
    with locked(job_dir):
        if plan_path(job_dir).exists():
            raise UserError(f"{plan_path(job_dir)} already exists")
        header = {"job": job_dir.name, "phase": "align", "lead": lead,
                  "gates": list(gates if gates is not None else GATE_NAMES),
                  "budget": {**DEFAULT_BUDGET, **(budget or {})},
                  "created": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")}
        plan = Plan(DEFAULT_PREAMBLE.format(job=job_dir.name), header, [])
        _save(job_dir, plan)
        return plan


def next_task(job_dir: Path, worker: bool = False) -> dict[str, Any] | None:
    """The next ready task; `worker=True` skips lead work (spec, question, verify, and fixes to them)."""
    plan = load(job_dir)
    if not worker:
        return _next(plan)
    ready = [t for t in plan.tasks if is_ready(plan, t) and not is_lead_work(plan, t)]
    return min(ready, key=lambda t: natural_key(t["id"])) if ready else None


def claim(job_dir: Path, task_id: str, by: str) -> dict[str, Any]:
    with edit(job_dir) as plan:
        t = _live(plan, task_id, "open")
        if any(plan.get(d)["status"] != "done" for d in t.get("deps") or []):
            raise UserError(f"{task_id} has deps that are not done")
        t["status"], t["claimed_by"] = "claimed", by
        add_note(t, by, "claimed")
        return copy.deepcopy(t)


def done(job_dir: Path, task_id: str, result: str | None = None, run_check: bool = True,
         by: str = "plan") -> dict[str, Any]:
    """Mark done after running the task's check (skipped for `human`). A failing check means `failed`."""
    with edit(job_dir) as plan:
        _done(plan, task_id, result, run_check, by)
        return copy.deepcopy(plan.get(task_id))


def fail(job_dir: Path, task_id: str, result: str, by: str = "plan") -> dict[str, Any]:
    with edit(job_dir) as plan:
        t = _live(plan, task_id)
        if t["status"] == "done":
            raise UserError(f"{task_id} is already done")
        t["status"], t["result"] = "failed", result
        add_note(t, by, f"failed: {result}")
        return copy.deepcopy(t)


def add(job_dir: Path, parent: str | None, fields: dict[str, Any] | list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Add one task or a list under `parent` (None = top level); returns the new tasks."""
    items = fields if isinstance(fields, list) else [fields]
    with edit(job_dir) as plan:
        return copy.deepcopy([_add(plan, parent, f) for f in items])


def _split(plan: Plan, task_id: str, result: str | None) -> None:
    t = _live(plan, task_id, "open", "claimed")
    kids = plan.children(task_id)
    if not kids:
        raise UserError(f"split: {task_id} has no children; add them first")
    t["status"] = "blocked"
    t["result"] = result or f"split into {kids[0]['id']}..{kids[-1]['id']}"
    add_note(t, "plan", t["result"])


def split(job_dir: Path, task_id: str, result: str | None = None) -> dict[str, Any]:
    with edit(job_dir) as plan:
        _split(plan, task_id, result)
        return copy.deepcopy(plan.get(task_id))


def _ask(plan: Plan, task_id: str, question: str, options: list[str] | None, by: str = "plan") -> None:
    if not question:
        raise UserError("ask: question is required")
    t = _live(plan, task_id, "open", "claimed")
    t["status"] = "needs_human"
    t["ask"] = {"question": question, "options": list(options or [])}
    add_note(t, by, f"ask: {question}")


def ask(job_dir: Path, task_id: str, question: str, options: list[str] | None = None) -> dict[str, Any]:
    with edit(job_dir) as plan:
        _ask(plan, task_id, question, options)
        return copy.deepcopy(plan.get(task_id))


def answer(job_dir: Path, task_id: str, text: str, by: str = "cli") -> dict[str, Any]:
    """Record the answer and put the task back to `open` so it is pulled again."""
    with edit(job_dir) as plan:
        t = _live(plan, task_id, "needs_human")
        if "ask" not in t:
            raise UserError(f"{task_id} is waiting on a gate, not a question; use: r2p plan gate")
        t.pop("ask")
        t["status"], t["claimed_by"] = "open", None
        add_note(t, by, f"answer: {text}")
        return copy.deepcopy(t)


def _request_gate(plan: Plan, task_id: str, gate: str, summary: str | None, images: list[str] | None,
                  link: str | None, by: str = "plan") -> None:
    if gate not in GATE_NAMES:
        raise UserError(f"gate must be one of {' '.join(GATE_NAMES)}, got {gate}")
    t = _live(plan, task_id, "open", "claimed", "done")
    t["status"], t["gate"] = "needs_human", gate
    t["gate_payload"] = {"gate": gate, "summary": summary, "images": list(images or []), "link": link}
    add_note(t, by, f"gate {gate}: {summary or '-'}")


def request_gate(job_dir: Path, task_id: str, gate: str, summary: str | None = None,
                 images: list[str] | None = None, link: str | None = None) -> dict[str, Any]:
    with edit(job_dir) as plan:
        _request_gate(plan, task_id, gate, summary, images, link)
        return copy.deepcopy(plan.get(task_id))


def gate(job_dir: Path, task_id: str, verdict: str, comment: str | None = None, by: str = "cli",
         log: bool = True) -> dict[str, Any]:
    """approve: the waiting task is done. revise: add a `fix` child quoting the comment and
    leave the task `blocked` until the fix is done; then it is `open` again and needs a new gate
    (a gate is passed only by Atom, never by a fix finishing)."""
    if verdict not in ("approve", "revise"):
        raise UserError("verdict must be approve or revise")
    with edit(job_dir) as plan:
        t = _live(plan, task_id, "needs_human")
        if "gate_payload" not in t:
            raise UserError(f"{task_id} is waiting on a question, not a gate; use: r2p plan answer")
        gate_name = t.get("gate")
        t.pop("gate_payload", None)
        if verdict == "approve":
            t["status"] = "done"
            t["result"] = f"approved by {by}"
            add_note(t, by, f"gate {gate_name} approved" + (f": {comment}" if comment else ""))
        else:
            if not comment:
                raise UserError("revise needs a comment")
            _add(plan, task_id, {
                "title": f"Fix: {t['title']}", "kind": "fix", "owns": t.get("owns"),
                "check": t.get("check") or "human",
                "contract": f"Atom sent {task_id} back at gate {gate_name}. Comment: \"{comment}\". "
                            f"Meet the original contract: {t.get('contract')}"})
            t["status"], t["result"] = "blocked", f"sent back by {by}: {comment}"
            t["regate"] = True  # after the fix: open again, and it needs a new gate (not auto-done)
            add_note(t, by, f"gate {gate_name} revise: {comment}")
        if log:
            line = {"ts": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
                    "job": plan.header.get("job"), "task": task_id, "gate": gate_name,
                    "part": t.get("part"), "verdict": verdict, "comment": comment, "by": by}
            review = Path(job_dir) / "review"
            review.mkdir(parents=True, exist_ok=True)
            with open(review / "approvals.jsonl", "a") as f:
                f.write(json.dumps(line) + "\n")
        return copy.deepcopy(t)


def note(job_dir: Path, task_id: str, text: str, by: str = "cli") -> dict[str, Any]:
    with edit(job_dir) as plan:
        t = plan.get(task_id)
        add_note(t, by, text)
        return copy.deepcopy(t)


def set_phase(job_dir: Path, phase: str) -> Plan:
    if phase not in PHASES:
        raise UserError(f"phase must be one of {' '.join(PHASES)}")
    with edit(job_dir) as plan:
        plan.header["phase"] = phase
        return plan


def set_lead(job_dir: Path, lead: str) -> Plan:
    if lead not in LEADS:
        raise UserError(f"lead must be one of {' '.join(LEADS)}")
    with edit(job_dir) as plan:
        plan.header["lead"] = lead
        return plan


def pending_human(job_dir: Path) -> list[dict[str, Any]]:
    """needs_human tasks with their ask or gate payload, for the bot bridge."""
    out = []
    for t in load(job_dir).tasks:
        if t["status"] == "needs_human":
            out.append({**t, "ask": t.get("ask"), "gate": t.get("gate"), "gate_payload": t.get("gate_payload")})
    return sorted(out, key=lambda x: natural_key(x["id"]))


# ---------------------------------------------------------------- ingest

def _in_scope(task_id: str, root: str | None) -> bool:
    return root is None or task_id == root or task_id.startswith(root + ".")


def _apply_drop(plan: Plan, verb: str, doc: Any, root: str | None) -> None:
    items = doc if isinstance(doc, list) else [doc]
    if not all(isinstance(i, dict) for i in items):
        raise UserError("drop must be a mapping or a list of mappings")

    def target(d: dict[str, Any], key: str = "id") -> str:
        tid = d.get(key)
        if not tid:
            raise UserError(f"{verb}: {key} is required")
        plan.get(tid)  # unknown id
        if not _in_scope(tid, root):
            raise UserError(f"{verb}: {tid} is outside the run's task subtree {root}")
        return tid

    for d in items:
        if verb == "add":
            if d.get("parent") is None and root is not None:
                d = {**d, "parent": root}
            _add(plan, target(d, "parent") if d.get("parent") else None, d)
        elif verb == "done":
            _done(plan, target(d), d.get("result"), True, "ingest")
        elif verb == "split":
            tid = target(d)
            for c in d.get("children") or []:
                _add(plan, tid, c)
            _split(plan, tid, d.get("result"))
        elif verb == "ask":
            _ask(plan, target(d), d.get("question") or "", d.get("options"), "ingest")
        elif verb == "gate":
            _request_gate(plan, target(d), d.get("gate", ""), d.get("summary"), d.get("images"),
                          d.get("link"), "ingest")
        elif verb == "note":
            add_note(plan.get(target(d)), "ingest", d.get("text", ""))
        elif verb == "phase":
            if root is not None:
                raise UserError("phase: only the lead (no --task) may change the phase")
            if d.get("set") not in PHASES:
                raise UserError(f"phase: set must be one of {' '.join(PHASES)}")
            plan.header["phase"] = d["set"]
        else:
            raise UserError(f"unknown verb {verb}")


def ingest(job_dir: Path, worktree: Path, task: str | None = None) -> dict[str, Any]:
    """Apply `<worktree>/plan-out/*.yaml` in name order, then delete them. A bad drop is
    rejected whole (its edits are undone) and logged to inbox/ingest-errors.json."""
    job_dir = Path(job_dir)
    drops = sorted(Path(worktree, "plan-out").glob("*.yaml"), key=lambda p: p.name)
    applied: list[str] = []
    errors: list[dict[str, Any]] = []
    with locked(job_dir):
        plan = load(job_dir)
        if task is not None:
            plan.get(task)
        for p in drops:
            m = re.match(r"^\d+-([a-z]+)\.yaml$", p.name)
            try:
                doc = yaml.load(p.read_text(), Loader=_Loader)
                verb = (doc.pop("verb", None) if isinstance(doc, dict) else None) or (m.group(1) if m else None)
                if not verb:
                    raise UserError("file name must be NNN-<verb>.yaml")
                trial = copy.deepcopy(plan)
                _apply_drop(trial, verb, doc, task)
                settle(trial)
                plan = trial
                applied.append(p.name)
            except (UserError, yaml.YAMLError, OSError) as e:
                errors.append({"file": p.name, "error": str(e), "task": task, "ts": now()})
            p.unlink(missing_ok=True)
        _save(job_dir, plan)
        if errors:
            path = job_dir / "inbox" / "ingest-errors.json"
            path.parent.mkdir(parents=True, exist_ok=True)
            try:
                old = json.loads(path.read_text())
            except (OSError, json.JSONDecodeError):
                old = []
            tmp = path.with_name(path.name + f".{os.getpid()}.tmp")
            tmp.write_text(json.dumps(old + errors, indent=2) + "\n")
            os.replace(tmp, path)
    return {"applied": len(applied), "applied_files": applied, "rejected": errors}


# ---------------------------------------------------------------- CLI

def add_parser(sub: Any) -> None:
    """Register `plan <verb>` under the main r2p parser."""
    pp = sub.add_parser("plan", help="plan.md store of a design job")
    ps = pp.add_subparsers(dest="plan_cmd", required=True)

    def verb(name: str, *args: tuple[str, dict[str, Any]]) -> None:
        sp = ps.add_parser(name)
        sp.add_argument("--job-dir", required=True, type=Path)
        sp.add_argument("--json", action="store_true")
        for flag, kw in args:
            sp.add_argument(flag, **kw)

    task = ("--task", {"required": True})
    by = ("--by", {"default": "cli"})
    verb("init", ("--lead", {"default": "dsh:flash-q4"}), ("--gates", {"nargs": "*", "default": None}),
         ("--max-tasks", {"type": int, "default": 300}), ("--max-depth", {"type": int, "default": 10}))
    verb("show")
    verb("next", ("--worker", {"action": "store_true", "help": "skip lead work (spec/question/verify and their fixes)"}))
    verb("claim", task, ("--by", {"required": True}))
    verb("done", task, ("--result", {"default": None}), ("--no-check", {"action": "store_true"}), by)
    verb("fail", task, ("--result", {"required": True}), by)
    verb("add", ("--parent", {"default": None}), ("--title", {"default": None}), ("--kind", {"default": None}),
         ("--contract", {"default": None}), ("--check", {"default": None}),
         ("--owns", {"nargs": "*", "default": None}), ("--deps", {"nargs": "*", "default": None}),
         ("--file", {"type": Path, "default": None, "help": "YAML file with one task or a list"}))
    verb("split", task, ("--result", {"default": None}))
    verb("ask", task, ("--question", {"required": True}), ("--options", {"nargs": "*", "default": None}))
    verb("answer", task, ("--text", {"required": True}), by)
    verb("request-gate", task, ("--gate", {"required": True, "choices": GATE_NAMES}),
         ("--summary", {"default": None}), ("--images", {"nargs": "*", "default": None}),
         ("--link", {"default": None}))
    verb("gate", task, ("--verdict", {"required": True, "choices": ["approve", "revise"]}),
         ("--comment", {"default": None}), by, ("--no-log", {"action": "store_true"}))
    verb("note", task, ("--text", {"required": True}), by)
    verb("set-lead", ("--lead", {"required": True, "choices": LEADS}))
    verb("phase", ("--set", {"required": True, "dest": "phase"}))
    verb("ingest", ("--from", {"required": True, "dest": "worktree", "type": Path}),
         ("--task", {"default": None, "help": "the run's root task id; edits are limited to its subtree"}))
    verb("pending")


def run(a: argparse.Namespace) -> int:
    jd, c = a.job_dir.resolve(), a.plan_cmd
    rc, out = 0, None
    if c == "init":
        out = init(jd, a.lead, a.gates, {"max_tasks": a.max_tasks, "max_depth": a.max_depth}).header
    elif c == "show":
        p = load(jd)
        out = {"header": p.header, "tasks": p.tasks}
    elif c == "next":
        out = next_task(jd, a.worker)
    elif c == "claim":
        out = claim(jd, a.task, a.by)
    elif c == "done":
        out = done(jd, a.task, a.result, not a.no_check, a.by)
        rc = 0 if out["status"] == "done" else 1
    elif c == "fail":
        out = fail(jd, a.task, a.result, a.by)
    elif c == "add":
        fields: Any = yaml.load(a.file.read_text(), Loader=_Loader) if a.file else {
            k: getattr(a, k) for k in ("title", "kind", "contract", "check", "owns", "deps")
            if getattr(a, k) is not None}
        out = add(jd, a.parent, fields)
    elif c == "split":
        out = split(jd, a.task, a.result)
    elif c == "ask":
        out = ask(jd, a.task, a.question, a.options)
    elif c == "answer":
        out = answer(jd, a.task, a.text, a.by)
    elif c == "request-gate":
        out = request_gate(jd, a.task, a.gate, a.summary, a.images, a.link)
    elif c == "gate":
        out = gate(jd, a.task, a.verdict, a.comment, a.by, not a.no_log)
    elif c == "note":
        out = note(jd, a.task, a.text, a.by)
    elif c == "set-lead":
        out = set_lead(jd, a.lead).header
    elif c == "phase":
        out = set_phase(jd, a.phase).header
    elif c == "ingest":
        out = ingest(jd, a.worktree, a.task)
        rc = 1 if out["rejected"] else 0
    elif c == "pending":
        out = pending_human(jd)
    print(json.dumps(out, indent=2) if a.json else _text(c, out))
    return rc


def _text(cmd: str, out: Any) -> str:
    if out is None:
        return "none"
    if cmd == "pending":
        return "\n".join(f"{x['id']} [{'ask' if x['ask'] else 'gate'}] {x['title']}" for x in out) or "none"
    if cmd == "ingest":
        return f"applied {out['applied']}, rejected {len(out['rejected'])}" + "".join(
            f"\n  {e['file']}: {e['error']}" for e in out["rejected"])
    if cmd == "add":
        return "\n".join(f"{t['id']} {t['title']}" for t in out)
    if isinstance(out, dict) and "id" in out:
        return f"{out['id']} {out['status']} {out['title']}"
    return json.dumps(out)
