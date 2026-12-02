"""G0/G1/G2 gates for bowsette-horns-hp, outside Blender (needs trimesh, so run with uv).

    cd pipelines/ref-to-print && uv run python jobs/bowsette-horns-hp/build/gates.py [--job-dir DIR] [--blender PATH]

checks.blender_trial exits 2 for this job: there is no reference image (refs/ref-side.png), so the
plan's fallback applies and the same stage functions are called directly, in-process:
  G0.modular  blender_trial.modular_stage: each part's build/<part>.blend is inspected (one visible
              mesh CHOMP_<part>, mm units, no linked library, no code in text blocks), exported
              alone and compared with parts/<part>.stl
  G1.mesh     checks.mesh_check on form.manifest.json (watertight, winding, volume, triangle cap and
              min_wall from brief.json constraints). The form manifest lists only printed parts
  G1.parts    checks.mesh_check --mesh on the printed STLs (the same rules and limits)
  G1.refs     checks.mesh_check --mesh on the stand-ins (brief material "none": ref_frame, ref_canopy):
              watertight, winding, volume and triangle cap, NO min_wall: they are never printed and
              the 1 mm canopy stand-in is thinner than a print wall on purpose
  G2.fit      checks.fit_check (fits the bed; print_up from parts.manifest.json)
  G2.mate     checks.mate_check (no overlap; sleeve to ref_frame keeps 0.1 mm)
Writes reports/gates.json (+ reports/gates.<stage>.json). Exit 0 only if every stage passed.
"""

from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
sys.path.insert(0, str(ROOT))

from checks import blender_trial, fit_check, mate_check, mesh_check  # noqa: E402
from checks.report import EXIT_ERROR  # noqa: E402

MAC_BLENDER = "/Applications/Blender.app/Contents/MacOS/Blender"


def main(argv=None):
    ap = argparse.ArgumentParser(prog="gates")
    ap.add_argument("--job-dir", type=Path, default=HERE.parent)
    ap.add_argument("--blender", default=os.environ.get("R2P_BLENDER") or
                    (MAC_BLENDER if Path(MAC_BLENDER).exists() else blender_trial.DEFAULT_BLENDER))
    a = ap.parse_args(argv)
    job = a.job_dir.resolve()
    reports = job / "reports"
    reports.mkdir(exist_ok=True)
    d = str(job)

    trial_code = blender_trial.main(["--job-dir", d, "--out", str(reports / "trial.json")])
    names = [p["name"] for p in json.loads((job / "parts.manifest.json").read_text())["parts"]]
    brief = json.loads((job / "brief.json").read_text())
    cons, job_name = brief["constraints"], brief["job"]
    printed = [p["name"] for p in brief["parts"] if p.get("material") != "none"]
    refs = [p["name"] for p in brief["parts"] if p.get("material") == "none"]
    stages = {
        "G0.modular": blender_trial.modular_stage(job, a.blender, names),
        "G1.mesh": blender_trial.run_stage("form", mesh_check.main, ["--job-dir", d, "--manifest", "form"],
                                           reports / "gates.G1.mesh.json"),
        "G1.parts": blender_trial.run_stage("parts", mesh_check.main,
                                            ["--mesh", *[str(job / "parts" / f"{n}.stl") for n in printed],
                                             "--min-wall", str(cons["min_wall_mm"]),
                                             "--max-triangles", str(cons["max_triangles_per_part"]), "--job", job_name],
                                            reports / "gates.G1.parts.json"),
        "G1.refs": blender_trial.run_stage("refs", mesh_check.main,
                                           ["--mesh", *[str(job / "parts" / f"{n}.stl") for n in refs],
                                            "--max-triangles", str(cons["max_triangles_per_part"]), "--job", job_name],
                                           reports / "gates.G1.refs.json"),
        "G2.fit": blender_trial.run_stage("parts", fit_check.main, ["--job-dir", d], reports / "gates.G2.fit.json"),
        "G2.mate": blender_trial.run_stage("parts", mate_check.main, ["--job-dir", d], reports / "gates.G2.mate.json"),
    }
    failures = [blender_trial.describe(n, r) for n, s in stages.items() for r in s["results"] if not r["passed"]]
    passed = all(s["passed"] for s in stages.values())
    doc = {"schema": "bowsette.gates/1", "job": "bowsette-horns-hp", "passed": passed, "blender": a.blender,
           "blender_trial_exit": trial_code,
           "blender_trial_note": "exit 2 expected: no refs/ref-side.png for this job; stages run directly instead"
           if trial_code == EXIT_ERROR else "", "stages": stages, "failures": failures}
    (reports / "gates.json").write_text(json.dumps(doc, indent=1) + "\n")
    print(f"gates: {'PASS' if passed else 'FAIL'} (blender_trial exit {trial_code})")
    for n, s in stages.items():
        bad = [r for r in s["results"] if not r["passed"]]
        print(f"  {n:10} {'pass' if s['passed'] else 'FAIL'} ({len(s['results'])} rules, {len(bad)} failed)")
    for f in failures:
        print("FAILED", f)
    return 0 if passed else 1


if __name__ == "__main__":
    sys.exit(main())
