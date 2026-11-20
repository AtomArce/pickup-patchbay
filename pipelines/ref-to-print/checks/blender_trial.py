"""One judge for a job whose parts were made in Blender (no bpy import, runs anywhere).

Usage:
    python -m checks.blender_trial --job-dir DIR [--min-iou 0.6] [--ref refs/ref-side.png]
                                   [--view side] [--out FILE] [--require-modular] [--blender PATH]
                                   [--spec checks/chomp_part_spec.json] [--features FILE | --no-features]

Stages, all run even when an earlier one fails (so a loop sees every failure at once):
    G0.modular  (with --require-modular, or whenever DIR/build/ exists) each part has its own
             build/<part>.blend (preferred) or build/<part>.py. A .py has no sibling or other-part
             reference and run alone with only interface.json reproduces DIR/parts/<part>.stl. A .blend
             is inspected (checks/blend_export.py --inspect: no linked library, exactly one visible mesh
             CHOMP_<part>, millimetre units, no importing text block), then exported alone and compared
             with parts/<part>.stl (see docs/blender-route.md)
    G0.spec  (with --spec FILE) every part the spec names is in parts.manifest.json with its STL, its
             bbox within the spec's bbox_tol_mm per axis, its volume within volume_tol, its triangles
             under max_triangles (checks/chomp_part_spec.json is the Chain Chomp head's spec)
    G1.mesh  checks.mesh_check on form.manifest.json (watertight, winding, volume, brief limits)
    G2.fit   checks.fit_check on parts.manifest.json
    G2.mate  checks.mate_check on parts.manifest.json
    G2.joints  checks.joint_check, only when a mate in parts.manifest.json declares a joint
    G2.iou   viz.render of --view into DIR/views/trial/, then viz.compare silhouette IoU against
             DIR/<ref>. ADVISORY by default: the IoU is reported (reference value 0.6) but does not
             count toward `passed`; trial.json marks the stage "advisory": true. It gates only when
             --min-iou is given.
    G3.features  checks.feature_check on the job, only with --features FILE (the Chain Chomp head's
             features are checks/chomp_features.json; they are job-specific, so never a default) (--no-features
             skips it; skipped silently if checks.feature_check is not importable)
The existing modules are called in-process through their main(argv); nothing is re-implemented.

Writes DIR/reports/trial.json (or --out) and the per-stage reports next to it as
DIR/reports/trial.<stage>.json. trial.json is plain JSON, NOT a check.report/1 document: the
check.report schema is closed to extra keys and has no place for per-stage verdicts or the IoU,
and the schema is left unchanged. The plain document is
    {"schema": "blender.trial/1", "job", "passed", "iou", "min_iou" (the reference 0.6 when advisory), "iou_advisory", "view", "ref",
     "stages": {name: {"passed", "exit_code", "results": [...], ("advisory": true)}}, "failures": [message, ...],
     "report": <every result as one valid check.report/1 with check "gate">}.
The last lines printed say why it failed: which part, which rule, the IoU against its threshold.

Exit codes: 0 every stage passed, 1 a stage failed, 2 bad input (a manifest or the reference is
missing, unknown view). A stage that cannot run on its own input (an unreadable mesh) counts as
a failed stage, not bad usage, so the loop still gets its message.
"""

from __future__ import annotations

import argparse
import contextlib
import ast
import io
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any, Callable

import trimesh

from checks import fit_check, joint_check, mate_check, mesh_check
from checks.report import EXIT_ERROR, EXIT_FAIL, EXIT_PASS, load_json, make_report, result
from viz import compare, render


def run_stage(
    name: str, fn: Callable[[list[str]], int], argv: list[str], out: Path | None = None
) -> dict[str, Any]:
    """Call a module's main(argv) in-process, quietly; with out, pass --out and read the report back."""
    err = io.StringIO()
    if out is not None:
        out.unlink(missing_ok=True)
        argv = [*argv, "--out", str(out)]
    with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(err):
        code = fn(argv)
    results: list[dict[str, Any]] = []
    if out is not None and out.is_file():
        results = json.loads(out.read_text())["results"]
    if code not in (EXIT_PASS, EXIT_FAIL) or not results and out is not None:
        message = (err.getvalue().strip().splitlines() or [f"exit code {code}"])[-1]
        return {"passed": False, "exit_code": EXIT_ERROR,
                "results": [result(name, "ran", False, note=f"could not run: {message}")]}
    if out is None:
        results = [result(name, "ran", code == EXIT_PASS)]
    return {"passed": code == EXIT_PASS, "exit_code": code, "results": results}


def describe(stage: str, r: dict[str, Any]) -> str:
    """One line for a failing result: stage, part, rule, value against limit, note."""
    text = f"{stage}: {r['part']}: {r['rule']}"
    if r.get("value") is not None:
        text += f" = {r['value']:.4g}"
        if r.get("limit") is not None:
            text += f" (limit {r['limit']:.4g})"
        text += f" {r.get('unit', '')}".rstrip()
    if r.get("note"):
        text += f" - {r['note']}"
    return text


DEFAULT_BLENDER = "/home/atom/opt/blender-4.2/blender"
MODULAR_TIMEOUT_S = 60
ADVISORY_IOU = 0.6  # reference value printed and used for the advisory pass/fail note
DEFAULT_FEATURES = Path(__file__).with_name("chomp_features.json")
BBOX_TOL_MM = 0.05
VOLUME_TOL = 0.01
INTERFACE_MAX_BYTES = 16_384  # shared data only (sizes, axes, seats); a mesh in here would defeat independence
NO_BUILD = "no build/ folder: each part needs build/<part>.py (see docs/blender-route.md#modular-build)"
DYNAMIC_LOAD = re.compile(r"\b(importlib|runpy)\b|\bexec\s*\(\s*open\s*\(")


def static_problems(name: str, script: Path, part_names: list[str], stems: set[str]) -> list[str]:
    """Rule failures for one build script: sibling imports, dynamic loading, other parts' files."""
    text = script.read_text()
    found: list[str] = []
    try:
        tree = ast.parse(text)
    except SyntaxError as exc:
        return [f"build/{name}.py does not parse: {exc.msg} (line {exc.lineno})"]
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            mods = [a.name.split(".")[0] for a in node.names]
        elif isinstance(node, ast.ImportFrom):
            mods = [(node.module or "").split(".")[0]] if node.module else [a.name for a in node.names]
        else:
            continue
        found += [f"imports sibling script {m}" for m in mods if m in stems - {name}]
    if DYNAMIC_LOAD.search(text):
        found.append("uses importlib/runpy/exec(open( to load code")
    for other in part_names:
        if other == name:
            continue
        for ext in ("stl", "obj"):
            if re.search(rf"(?<!\w){re.escape(other)}\.{ext}\b", text):
                found.append(f"mentions another part's file {other}.{ext}")
    for folder in ("parts", "form"):
        if re.search(rf"(?<!\w){folder}/", text):
            found.append(f"mentions {folder}/ (only interface.json is shared)")
    return found


def build_one(blender: str, script: Path, interface: Path, name: str, expected: Path) -> list[dict[str, Any]]:
    """Run one script alone in a fresh temp dir and compare its STL with the part's STL."""
    rule = "isolated_build"
    with tempfile.TemporaryDirectory(prefix=f"r2p-{name}-") as tmp:
        work = Path(tmp)
        shutil.copy(script, work / script.name)
        shutil.copy(interface, work / "interface.json")
        out = work / "out"
        out.mkdir()
        cmd = [blender, "-b", "--factory-startup", "--python", str(work / script.name), "--",
               "--interface", str(work / "interface.json"), "--out", str(out)]
        try:
            proc = subprocess.run(cmd, cwd=work, capture_output=True, text=True, timeout=MODULAR_TIMEOUT_S)
        except subprocess.TimeoutExpired:
            return [result(name, rule, False, note=f"timed out after {MODULAR_TIMEOUT_S} s")]
        except OSError as exc:
            return [result(name, rule, False, note=f"could not run blender: {exc}")]
        produced = out / f"{name}.stl"
        if proc.returncode != 0 or not produced.is_file():
            tail = (proc.stderr.strip() or proc.stdout.strip()).splitlines()[-1:] or [""]
            why = "no output" if proc.returncode == 0 else f"blender exit {proc.returncode}"
            return [result(name, rule, False, note=f"{why}: expected {name}.stl in --out. {tail[0]}".strip())]
        return compare_stl(name, produced, expected)


def compare_stl(name: str, produced: Path, expected: Path) -> list[dict[str, Any]]:
    """Compare a built STL with parts/<part>.stl: bbox per axis and volume (shared by .py and .blend modes)."""
    rule = "isolated_build"
    try:
        got, want = trimesh.load(produced, force="mesh"), trimesh.load(expected, force="mesh")
    except Exception as exc:
        return [result(name, rule, False, note=f"cannot read STL: {exc}")]
    results = [result(name, rule, True, note="built ok")]
    for axis, g, w in zip("XYZ", got.extents, want.extents):
        results.append(result(name, f"isolated_bbox_{axis}", abs(g - w) <= BBOX_TOL_MM, abs(g - w), BBOX_TOL_MM, "mm",
                              f"isolated {g:.3f} vs parts/{name}.stl {w:.3f}"))
    if got.is_watertight and want.is_watertight:
        gv, wv = abs(float(got.volume)), abs(float(want.volume))
        rel = abs(gv - wv) / wv if wv else float("inf")
        results.append(result(name, "isolated_volume", rel <= VOLUME_TOL, rel, VOLUME_TOL, "",
                              f"isolated {gv:.1f} vs parts/{name}.stl {wv:.1f} mm3"))
    else:
        results.append(result(name, "isolated_volume", True,
                              note="volume not compared: a mesh is not watertight, bbox only"))
    return results


def scoped(cmd: list[str]) -> list[str]:
    """Cap memory with a systemd user scope when available (env R2P_NO_SCOPE turns it off)."""
    if shutil.which("systemd-run") and not os.environ.get("R2P_NO_SCOPE"):
        return ["systemd-run", "--user", "--scope", "--quiet", "-p", "MemoryMax=8G", *cmd]
    return cmd


def blender_run(cmd: list[str], cwd: Path) -> tuple[subprocess.CompletedProcess | None, str | None]:
    try:
        return subprocess.run(scoped(cmd), cwd=cwd, capture_output=True, text=True,
                              timeout=MODULAR_TIMEOUT_S), None
    except subprocess.TimeoutExpired:
        return None, f"timed out after {MODULAR_TIMEOUT_S} s"
    except OSError as exc:
        return None, f"could not run blender: {exc}"


def inspect_rules(name: str, info: dict[str, Any]) -> list[dict[str, Any]]:
    """The static rules for a part .blend, one result each, from the INSPECT line."""
    units = info.get("units", {})
    libs, visible = info.get("libraries", []), info.get("visible_meshes", [])
    flagged = [t["name"] for t in info.get("text_blocks", []) if t.get("flagged")]
    unit_ok = (abs(float(units.get("scale_length", 0)) - 0.001) <= 1e-6
               and units.get("length_unit") == "MILLIMETERS")
    return [
        result(name, "blend_libraries", not libs,
               note="no linked libraries" if not libs else f"linked libraries: {libs}"),
        result(name, "blend_visible_meshes", visible == [f"CHOMP_{name}"],
               note=f"visible meshes {visible}, want exactly ['CHOMP_{name}'] (helpers go in a hidden collection 'cutters')"),
        result(name, "blend_units", unit_ok,
               note=f"scale_length {units.get('scale_length')}, length_unit {units.get('length_unit')}; "
                    "want 0.001 and MILLIMETERS (1 BU = 1 mm)"),
        result(name, "blend_text_blocks", not flagged,
               note="no text block imports or execs" if not flagged else f"text blocks that import/exec: {flagged}"),
    ]


def build_blend(blender: str, blend: Path, interface: Path, name: str, expected: Path) -> list[dict[str, Any]]:
    """Inspect, then export one part .blend alone in a fresh temp dir and compare with parts/<part>.stl."""
    rule = "isolated_build"
    exporter = Path(__file__).with_name("blend_export.py")
    with tempfile.TemporaryDirectory(prefix=f"r2p-{name}-") as tmp:
        work = Path(tmp)
        shutil.copy(blend, work / blend.name)
        shutil.copy(interface, work / "interface.json")
        out = work / "out"
        out.mkdir()
        base = [blender, "-b", str(work / blend.name), "--factory-startup", "--python", str(exporter), "--"]
        proc, err = blender_run([*base, "--inspect", "--part", name], work)
        if err:
            return [result(name, rule, False, note=err)]
        line = next((l for l in proc.stdout.splitlines() if l.startswith("INSPECT ")), None)
        if proc.returncode != 0 or line is None:
            tail = (proc.stderr.strip() or proc.stdout.strip()).splitlines()[-1:] or [""]
            return [result(name, rule, False, note=f"inspect failed (blender exit {proc.returncode}). {tail[0]}".strip())]
        try:
            results = inspect_rules(name, json.loads(line[len("INSPECT "):]))
        except ValueError as exc:
            return [result(name, rule, False, note=f"unreadable INSPECT line: {exc}")]
        proc, err = blender_run([*base, "--part", name, "--out", str(out)], work)
        if err:
            return results + [result(name, rule, False, note=err)]
        produced = out / f"{name}.stl"
        if proc.returncode != 0 or not produced.is_file():
            tail = (proc.stdout.strip().splitlines() or proc.stderr.strip().splitlines() or [""])[-1]
            return results + [result(name, rule, False, note=f"export failed (blender exit {proc.returncode}): {tail}")]
        return results + compare_stl(name, produced, expected)


def modular_stage(job_dir: Path, blender: str, names: list[str]) -> dict[str, Any]:
    """G0.modular: static rules, then every build script alone in Blender against parts/<part>.stl."""
    build = job_dir / "build"
    if not build.is_dir():
        return {"passed": False, "exit_code": EXIT_FAIL,
                "results": [result("build", "build_folder", False, note=NO_BUILD)]}
    results: list[dict[str, Any]] = []
    interface = build / "interface.json"
    interface_ok = interface.is_file()
    if interface_ok and interface.stat().st_size > INTERFACE_MAX_BYTES:
        interface_ok = False
        results.append(result("interface", "interface_json", False, interface.stat().st_size, INTERFACE_MAX_BYTES, "bytes",
                              "build/interface.json is too big: it holds shared numbers only, not geometry"))
    if interface_ok:
        try:
            json.loads(interface.read_text())
        except ValueError as exc:
            interface_ok = False
            results.append(result("interface", "interface_json", False, note=f"build/interface.json is not JSON: {exc}"))
    else:
        results.append(result("interface", "interface_json", False, note="missing build/interface.json"))
    stems = {p.stem for p in build.glob("*.py")}
    runnable: list[str] = []
    for name in names:
        if (build / f"{name}.blend").is_file():
            runnable.append(name)  # .blend mode: judged by inspection and export, no script rules
            continue
        if not (build / f"{name}.py").is_file():
            results.append(result(name, "build_script", False, note=f"missing build/{name}.py or build/{name}.blend"))
            continue
        problems = static_problems(name, build / f"{name}.py", names, stems)
        results += [result(name, "independent", False, note=msg) for msg in problems]
        if not problems:
            results.append(result(name, "independent", True, note="no sibling import, no other part's file"))
            runnable.append(name)
    if interface_ok and runnable:
        if not (Path(blender).is_file() and os.access(blender, os.X_OK)):
            results.append(result("blender", "blender_found", False, note=f"blender not found at {blender}"))
        else:
            def one(name: str) -> list[dict[str, Any]]:
                want = job_dir / "parts" / f"{name}.stl"
                if not want.is_file():
                    return [result(name, "isolated_build", False, note=f"no parts/{name}.stl to compare with")]
                if (build / f"{name}.blend").is_file():
                    return build_blend(blender, build / f"{name}.blend", interface, name, want)
                return build_one(blender, build / f"{name}.py", interface, name, want)

            with ThreadPoolExecutor(max_workers=4) as pool:
                for rs in pool.map(one, runnable):
                    results += rs
    passed = all(r["passed"] for r in results)
    return {"passed": passed, "exit_code": EXIT_PASS if passed else EXIT_FAIL, "results": results}


def spec_stage(job_dir: Path, spec: dict[str, Any]) -> dict[str, Any]:
    """G0.spec: each spec part exists in parts.manifest.json and its STL lies near the spec's bbox and volume."""
    listed = {p["name"]: p for p in load_json(job_dir / "parts.manifest.json")["parts"]}
    tol, vtol = float(spec.get("bbox_tol_mm", 3.0)), float(spec.get("volume_tol", 0.25))
    max_tri = int(spec.get("max_triangles", 20000))
    results: list[dict[str, Any]] = []
    for name, want in spec["parts"].items():
        entry = listed.get(name)
        if entry is None:
            results.append(result(name, "listed", False, note="not in parts.manifest.json (the spec needs every part)"))
            continue
        stl = job_dir / entry.get("stl", f"parts/{name}.stl")
        if not stl.is_file():
            results.append(result(name, "listed", False, note=f"no {stl.relative_to(job_dir)}"))
            continue
        try:
            mesh = trimesh.load(stl, force="mesh")
        except Exception as exc:  # unreadable mesh: a failed rule, never bad usage
            results.append(result(name, "listed", False, note=f"cannot read {stl.name}: {exc}"))
            continue
        lo, hi = mesh.bounds
        worst = max(max(abs(lo[i] - want["bbox_mm"]["min"][i]), abs(hi[i] - want["bbox_mm"]["max"][i])) for i in range(3))
        results.append(result(name, "spec_bbox", worst <= tol, round(float(worst), 3), tol, "mm",
                              f"bbox {[round(float(v), 1) for v in lo]}..{[round(float(v), 1) for v in hi]}, spec "
                              f"{want['bbox_mm']['min']}..{want['bbox_mm']['max']}"))
        vol, ev = abs(float(mesh.volume)), float(want["volume_mm3"])
        results.append(result(name, "spec_volume", abs(vol - ev) <= vtol * ev, round(vol, 1), ev, "mm3",
                              f"within {vtol:.0%} of the spec"))
        results.append(result(name, "spec_triangles", len(mesh.faces) <= max_tri, len(mesh.faces), max_tri))
    extra = sorted(set(listed) - set(spec["parts"]))
    if extra:
        results.append(result("parts", "spec_only", False, note=f"not in the spec: {', '.join(extra)}"))
    passed = all(r["passed"] for r in results)
    return {"passed": passed, "exit_code": EXIT_PASS if passed else EXIT_FAIL, "results": results}


def run(args: argparse.Namespace) -> int:
    job_dir: Path = args.job_dir
    reports = job_dir / "reports"
    ref = job_dir / args.ref
    for path, what in ((job_dir / "form.manifest.json", "no form.manifest.json"),
                       (job_dir / "parts.manifest.json", "no parts.manifest.json"),
                       (ref, f"no reference image {args.ref}")):
        if not path.is_file():
            print(f"error: {what} in {job_dir}", file=sys.stderr)
            return EXIT_ERROR
    try:
        render.camera(args.view)
        job = load_json(job_dir / "parts.manifest.json")["job"]
    except (ValueError, KeyError, OSError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return EXIT_ERROR

    reports.mkdir(parents=True, exist_ok=True)
    d = str(job_dir)
    stages: dict[str, dict[str, Any]] = {}
    if args.require_modular or (job_dir / "build").is_dir():
        blender = args.blender or os.environ.get("R2P_BLENDER") or DEFAULT_BLENDER
        names = [p["name"] for p in load_json(job_dir / "parts.manifest.json")["parts"]]
        stages["G0.modular"] = modular_stage(job_dir, blender, names)
    if args.spec:
        stages["G0.spec"] = spec_stage(job_dir, load_json(args.spec))
    stages |= {
        "G1.mesh": run_stage("form", mesh_check.main, ["--job-dir", d, "--manifest", "form"],
                             reports / "trial.G1.mesh.json"),
        "G2.fit": run_stage("parts", fit_check.main, ["--job-dir", d], reports / "trial.G2.fit.json"),
        "G2.mate": run_stage("parts", mate_check.main, ["--job-dir", d], reports / "trial.G2.mate.json"),
    }

    parts_manifest = load_json(job_dir / "parts.manifest.json")
    if any("joint" in m for m in parts_manifest.get("mates", [])):
        stages["G2.joints"] = run_stage("joints", joint_check.main, ["--job-dir", d], reports / "trial.G2.joints.json")

    views = job_dir / "views" / "trial"
    iou: float | None = None
    rendered = run_stage("render", render.main,
                         ["--job-dir", d, "--views", args.view, "--out-dir", str(views)])
    advisory = args.min_iou is None
    limit = ADVISORY_IOU if advisory else args.min_iou
    if rendered["passed"]:
        stages["G2.iou"] = run_stage(
            "silhouette", compare.main,
            ["--render", str(views / f"silhouette_{args.view}.png"), "--ref", str(ref),
             "--min-iou", str(limit)],
            reports / "trial.G2.iou.json",
        )
        value = stages["G2.iou"]["results"][0].get("value")
        iou = None if value is None else float(value)
    else:
        stages["G2.iou"] = rendered
    if advisory:
        iou_stage = stages["G2.iou"]
        if iou_stage["exit_code"] == EXIT_FAIL:  # measured but below the reference: report, do not gate
            for r in iou_stage["results"]:
                if not r["passed"]:
                    r["passed"] = True
                    r["note"] = (r.get("note", "") + f" (advisory: below {ADVISORY_IOU:g}, not gating)").strip()
            iou_stage["passed"], iou_stage["exit_code"] = True, EXIT_PASS
        iou_stage["advisory"] = True

    features = None if args.no_features else args.features
    if features is not None and (job_dir / "parts.manifest.json").is_file():
        try:
            from checks import feature_check  # written by another lane; skip when absent
        except ImportError:
            feature_check = None
        if feature_check is not None:
            stages["G3.features"] = run_stage(
                "features", feature_check.main,
                ["--job-dir", d, "--features", str(features)], reports / "trial.G3.features.json")

    failures = [describe(name, r) for name, s in stages.items() for r in s["results"] if not r["passed"]]
    passed = all(s["passed"] for s in stages.values())
    doc = {
        "schema": "blender.trial/1",
        "job": job,
        "passed": passed,
        "iou": iou,
        "min_iou": limit,
        "iou_advisory": advisory,
        "view": args.view,
        "ref": args.ref,
        "stages": stages,
        "failures": failures,
        "report": make_report("gate", [r for s in stages.values() for r in s["results"]], job),
    }
    out = args.out or reports / "trial.json"
    Path(out).parent.mkdir(parents=True, exist_ok=True)
    Path(out).write_text(json.dumps(doc, indent=2) + "\n")

    print(f"blender_trial {job}: {'PASS' if passed else 'FAIL'}  (report {out})")
    for name, s in stages.items():
        bad = sum(not r["passed"] for r in s["results"])
        print(f"  {name:10} {'pass' if s['passed'] else 'FAIL'}  ({len(s['results'])} rules, {bad} failed)")
    shown = "not measured" if iou is None else f"{iou:.3f}"
    print(f"  silhouette IoU {shown} against {'reference' if advisory else 'min'} {limit:g} "
          f"(view {args.view}, ref {args.ref})")
    if advisory:
        print("  G2.iou advisory")
    for line in failures:
        print(f"FAILED {line}")
    return EXIT_PASS if passed else EXIT_FAIL


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="blender_trial",
                                     description="Judge a Blender-made job: G1, G2 and silhouette IoU.")
    parser.add_argument("--job-dir", required=True, type=Path)
    parser.add_argument("--min-iou", type=float, default=None,
                        help="fail below this silhouette IoU; without it G2.iou is advisory (reference 0.6)")
    parser.add_argument("--features", type=Path,
                        help="features JSON for stage G3.features, e.g. checks/chomp_features.json (off without it)")
    parser.add_argument("--no-features", action="store_true", help="skip stage G3.features")
    parser.add_argument("--ref", default="refs/ref-side.png", help="reference image, relative to the job folder")
    parser.add_argument("--view", default="side", help="renderer view compared with the reference")
    parser.add_argument("--require-modular", action="store_true",
                        help="run G0.modular and fail when DIR/build/ is missing (it also runs whenever build/ exists)")
    parser.add_argument("--blender", help="Blender executable (else env R2P_BLENDER, else " + DEFAULT_BLENDER + ")")
    parser.add_argument("--spec", type=Path, help="part spec JSON (bbox, volume per part); adds stage G0.spec")
    parser.add_argument("--out", type=Path, help="write trial.json here instead of DIR/reports/trial.json")
    try:
        args = parser.parse_args(argv)
    except SystemExit as exc:
        return exc.code if isinstance(exc.code, int) else EXIT_ERROR
    try:
        return run(args)
    except Exception as exc:  # anything unforeseen is bad input, never a silent pass
        print(f"error: {exc}", file=sys.stderr)
        return EXIT_ERROR


if __name__ == "__main__":
    sys.exit(main())
