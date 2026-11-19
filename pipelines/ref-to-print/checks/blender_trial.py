"""One judge for a job whose parts were made in Blender (no bpy import, runs anywhere).

Usage:
    python -m checks.blender_trial --job-dir DIR [--min-iou 0.6] [--ref refs/ref-side.png]
                                   [--view side] [--out FILE]

Stages, all run even when an earlier one fails (so a loop sees every failure at once):
    G1.mesh  checks.mesh_check on form.manifest.json (watertight, winding, volume, brief limits)
    G2.fit   checks.fit_check on parts.manifest.json
    G2.mate  checks.mate_check on parts.manifest.json
    G2.iou   viz.render of --view into DIR/views/trial/, then viz.compare silhouette IoU against
             DIR/<ref> with --min-iou
The existing modules are called in-process through their main(argv); nothing is re-implemented.

Writes DIR/reports/trial.json (or --out) and the per-stage reports next to it as
DIR/reports/trial.<stage>.json. trial.json is plain JSON, NOT a check.report/1 document: the
check.report schema is closed to extra keys and has no place for per-stage verdicts or the IoU,
and the schema is left unchanged. The plain document is
    {"schema": "blender.trial/1", "job", "passed", "iou", "min_iou", "view", "ref",
     "stages": {name: {"passed", "exit_code", "results": [...]}}, "failures": [message, ...],
     "report": <every result as one valid check.report/1 with check "gate">}.
The last lines printed say why it failed: which part, which rule, the IoU against its threshold.

Exit codes: 0 every stage passed, 1 a stage failed, 2 bad input (a manifest or the reference is
missing, unknown view). A stage that cannot run on its own input (an unreadable mesh) counts as
a failed stage, not bad usage, so the loop still gets its message.
"""

from __future__ import annotations

import argparse
import contextlib
import io
import json
import sys
from pathlib import Path
from typing import Any, Callable

from checks import fit_check, mate_check, mesh_check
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
    stages: dict[str, dict[str, Any]] = {
        "G1.mesh": run_stage("form", mesh_check.main, ["--job-dir", d, "--manifest", "form"],
                             reports / "trial.G1.mesh.json"),
        "G2.fit": run_stage("parts", fit_check.main, ["--job-dir", d], reports / "trial.G2.fit.json"),
        "G2.mate": run_stage("parts", mate_check.main, ["--job-dir", d], reports / "trial.G2.mate.json"),
    }

    views = job_dir / "views" / "trial"
    iou: float | None = None
    rendered = run_stage("render", render.main,
                         ["--job-dir", d, "--views", args.view, "--out-dir", str(views)])
    if rendered["passed"]:
        stages["G2.iou"] = run_stage(
            "silhouette", compare.main,
            ["--render", str(views / f"silhouette_{args.view}.png"), "--ref", str(ref),
             "--min-iou", str(args.min_iou)],
            reports / "trial.G2.iou.json",
        )
        value = stages["G2.iou"]["results"][0].get("value")
        iou = None if value is None else float(value)
    else:
        stages["G2.iou"] = rendered

    failures = [describe(name, r) for name, s in stages.items() for r in s["results"] if not r["passed"]]
    passed = all(s["passed"] for s in stages.values())
    doc = {
        "schema": "blender.trial/1",
        "job": job,
        "passed": passed,
        "iou": iou,
        "min_iou": args.min_iou,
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
        print(f"  {name:8} {'pass' if s['passed'] else 'FAIL'}  ({len(s['results'])} rules, {bad} failed)")
    shown = "not measured" if iou is None else f"{iou:.3f}"
    print(f"  silhouette IoU {shown} against min {args.min_iou:g} (view {args.view}, ref {args.ref})")
    for line in failures:
        print(f"FAILED {line}")
    return EXIT_PASS if passed else EXIT_FAIL


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="blender_trial",
                                     description="Judge a Blender-made job: G1, G2 and silhouette IoU.")
    parser.add_argument("--job-dir", required=True, type=Path)
    parser.add_argument("--min-iou", type=float, default=0.6)
    parser.add_argument("--ref", default="refs/ref-side.png", help="reference image, relative to the job folder")
    parser.add_argument("--view", default="side", help="renderer view compared with the reference")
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
