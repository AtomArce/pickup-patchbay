"""One command rebuilds job bowsette-horns-hp from params.json.

    /Applications/Blender.app/Contents/MacOS/Blender -b --python jobs/bowsette-horns-hp/build/build_all.py -- \
        [--job-dir DIR] [--params FILE] [--set Band_Rise=95 ...] [--no-renders]

Steps (each a fresh `blender -b --factory-startup` child, so lanes share nothing but params.json and geom.py):
  1. build/sleeve.py and build/horn.py, in parallel  -> parts/, form/, build/*.blend, reports/lane_*.json
  2. parts.manifest.json and form.manifest.json      (contracts/*.schema.json)
  3. build/fit_report.py                              -> reports/fit.json
  4. checks/assembly_clash.py, seated pose only       -> reports/clash.json
  5. build/render.py (unless --no-renders)            -> views/*.png
--job-dir puts every output under DIR (default: this job); brief.json is copied there so the
gates read the same constraints. Exit 0 only if every step and check passed.
The gates that need trimesh (G1/G2) run outside Blender: `uv run python jobs/bowsette-horns-hp/build/gates.py`.
"""

from __future__ import annotations

import argparse
import json
import shutil
import subprocess
import sys
import time
from pathlib import Path

import bpy

HERE = Path(__file__).resolve().parent
JOB = HERE.parent
ROOT = JOB.parent.parent  # pipelines/ref-to-print
sys.path.insert(0, str(HERE))
import geom  # noqa: E402

COLOURS = {"sleeve_print": "black", "mount_r": "black", "mount_l": "black", "horn_r": "red", "horn_l": "red", "ref_frame": "grey", "ref_canopy": "lightgrey", "ref_canopy_worn": "lightblue"}


def child(script, words, cwd):
    cmd = [bpy.app.binary_path, "-b", "--factory-startup", "--python", str(script), "--", *words]
    return subprocess.Popen(cmd, cwd=str(cwd), stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)


def finish(name, proc, log):
    out, _ = proc.communicate()
    keep = [l for l in out.splitlines() if l.startswith(("LANE", "FIT", "  ", "CLASH", "RENDER", "SLEEVE WARNING", "Traceback", "Error"))
            or "Error" in l]
    log.append({"step": name, "exit": proc.returncode, "tail": keep[-30:]})
    print(f"== {name}: exit {proc.returncode}")
    for l in keep:
        print("   " + l)
    return proc.returncode


def mates_for(names, p):
    """Mates and clearances for whichever mount style was built."""
    mounts = [n for n in ("sleeve_print", "mount_r", "mount_l") if n in names]
    mates = []
    for m in mounts:
        tag = m.replace("sleeve_print", "sleeve")
        mates += [{"name": f"{tag}_on_frame", "type": "fixed", "a": "ref_frame", "b": m, "clearance_mm": 0.1},
                  {"name": f"{tag}_off_canopy", "type": "fixed", "a": "ref_canopy", "b": m, "clearance_mm": p["Canopy_Gap"]},
                  {"name": f"{tag}_off_canopy_worn", "type": "fixed", "a": "ref_canopy_worn", "b": m, "clearance_mm": p["Canopy_Gap"]}]
    for side in ("r", "l"):
        if "sleeve_print" in mounts:
            mates.append({"name": f"horn_{side}_rail", "type": "fixed", "a": "sleeve_print", "b": f"horn_{side}", "clearance_mm": 0})
        else:  # floats Plug_Clear in its socket when seated (friction fit)
            mates.append({"name": f"horn_{side}_socket", "type": "fixed", "a": f"mount_{side}", "b": f"horn_{side}",
                          "clearance_mm": round(p["Plug_Clear"] - 0.01, 4)})
    return mates


def clash_pairs(names):
    mounts = [n for n in ("sleeve_print", "mount_r", "mount_l") if n in names]
    pairs = []
    for m in mounts:
        pairs += [f"ref_frame~{m}", f"ref_canopy~{m}", f"ref_canopy_worn~{m}"]
        for side in ("r", "l"):
            if m in ("sleeve_print", f"mount_{side}"):
                pairs.append(f"{m}~horn_{side}")
    pairs += ["horn_l~horn_r", "horn_r~ref_frame", "horn_l~ref_frame", "horn_r~ref_canopy", "horn_l~ref_canopy"]
    if len(mounts) == 2:
        pairs.append("mount_l~mount_r")
    return pairs


def manifests(job_dir, p):
    lanes = {}
    for lane in ("sleeve", "horn"):
        lanes.update(json.loads((job_dir / "reports" / f"lane_{lane}.json").read_text())["parts"])
    brief = json.loads((JOB / "brief.json").read_text())
    order = [n for n in ("sleeve_print", "mount_r", "mount_l", "horn_r", "horn_l", "ref_frame", "ref_canopy", "ref_canopy_worn")
             if n in lanes]
    parts = []
    for n in order:
        s = lanes[n]
        e = {"name": n, "stl": f"parts/{n}.stl", "source": "mesh", "colour": COLOURS[n],
             "bbox_mm": s["bbox_mm"], "volume_mm3": s["volume_mm3"]}
        if "print_up" in s:
            e["print_up"] = s["print_up"]
        parts.append(e)
    pm = {
        "schema": "parts.manifest/1", "job": "bowsette-horns-hp", "units": "mm", "up_axis": "Z",
        "clearance_mm": brief["constraints"]["clearance_mm"], "min_wall_mm": brief["constraints"]["min_wall_mm"],
        "parts": parts,
        "mates": mates_for(order, p),
    }
    (job_dir / "parts.manifest.json").write_text(json.dumps(pm, indent=1) + "\n")
    locators = []
    for side in ("R", "L"):
        m = geom.pad_frame(p, side)
        D = geom.derived(p)
        o = geom.apply(m, (0.0, D["slot_y0"] + geom.CUT_EXT, D["pad_top"]))
        locators.append({"name": f"rail_{side}", "kind": "anchor", "origin": [round(c, 4) for c in o],
                         "direction": [0.0, 1.0, 0.0],
                         "parts": [("sleeve_print" if "sleeve_print" in order else f"mount_{side.lower()}"), f"horn_{side.lower()}"]})
    printed = [pt["name"] for pt in brief["parts"] if pt.get("material") != "none"]
    fm = {"schema": "form.manifest/1", "job": "bowsette-horns-hp", "units": "mm", "up_axis": "Z",
          "parts": [{"name": n, "file": f"form/{n}.obj", "bbox_mm": lanes[n]["bbox_mm"], "triangles": lanes[n]["triangles"]}
                    for n in order if n in printed],
          "locators": locators}
    (job_dir / "form.manifest.json").write_text(json.dumps(fm, indent=1) + "\n")
    # G0.modular's shared-data file: plain numbers only (the parts are built from these and nothing else)
    D = geom.derived(p)
    iface = {"schema": "bowsette.interface/1", "params": p,
             "derived": {k: v for k, v in D.items()},
             "pad_frame": {s: geom.pad_frame(p, s) for s in ("R", "L")},
             "female_profile_xz": geom.female_profile(p), "male_profile_xz": geom.male_profile(p)}
    (job_dir / "build").mkdir(exist_ok=True)
    (job_dir / "build" / "interface.json").write_text(json.dumps(iface, indent=1) + "\n")


def main():
    argv = sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else []
    ap = argparse.ArgumentParser(prog="build_all")
    ap.add_argument("--job-dir", default=str(JOB))
    ap.add_argument("--params", default=str(JOB / "params.json"))
    ap.add_argument("--set", action="append", default=[])
    ap.add_argument("--no-renders", action="store_true")
    a = ap.parse_args(argv)
    job_dir = Path(a.job_dir).resolve()
    job_dir.mkdir(parents=True, exist_ok=True)
    if job_dir != JOB:
        shutil.copy(JOB / "brief.json", job_dir / "brief.json")
    p = geom.load_params(a.params, geom.parse_overrides(a.set))
    words = ["--params", str(Path(a.params).resolve()), "--job-dir", str(job_dir)] + [w for s in a.set for w in ("--set", s)]
    t0 = time.time()
    log = []
    print(f"build_all: Blender {bpy.app.version_string}, job dir {job_dir}, overrides {a.set or 'none'}")

    # generated geometry only (gitignored): stale parts from another mount style must not linger
    for pattern in ("parts/*.stl", "form/*.obj", "build/*.blend"):
        for f in job_dir.glob(pattern):
            f.unlink()
    lanes = {"sleeve": child(HERE / "sleeve.py", words, job_dir), "horn": child(HERE / "horn.py", words, job_dir)}
    codes = {n: finish(f"lane {n}", pr, log) for n, pr in lanes.items()}
    if any(codes.values()):
        print("build_all: a lane failed; stopping")
        return 1
    # every part must be closed: the lanes count open and non-manifold edges after merging coincident
    # points as an STL reader does (a build once passed here with 3 that the G1 gate caught later)
    for ln in lanes:
        for name, st in json.loads((job_dir / "reports" / f"lane_{ln}.json").read_text())["parts"].items():
            if st.get("non_manifold_edges") or st.get("open_edges"):
                print(f"   FAIL {name}: {st.get('non_manifold_edges')} non-manifold, {st.get('open_edges')} open edges")
                codes[f"closed_{name}"] = 1
                log.append({"step": f"closed {name}", "exit": 1})
    manifests(job_dir, p)
    print("== manifests: parts.manifest.json, form.manifest.json")
    codes["fit"] = finish("fit_report", child(HERE / "fit_report.py", words, job_dir), log)
    built = json.loads((job_dir / "parts.manifest.json").read_text())["parts"]
    clash = ["--job-dir", str(job_dir)] + [w for pr in clash_pairs([q["name"] for q in built]) for w in ("--pair", pr)] + \
            ["--out", str(job_dir / "reports" / "clash.json")]
    codes["clash"] = finish("assembly_clash (seated)", child(ROOT / "checks" / "assembly_clash.py", clash, job_dir), log)
    if not a.no_renders:
        codes["render"] = finish("render", child(HERE / "render.py", words, job_dir), log)
    ok = not any(codes.values())
    summary = {"schema": "bowsette.build/1", "blender": bpy.app.version_string, "overrides": a.set,
               "seconds": round(time.time() - t0, 1), "passed": ok, "steps": log}
    (job_dir / "reports" / "build_all.json").write_text(json.dumps(summary, indent=1) + "\n")
    print(f"build_all: {'PASS' if ok else 'FAIL'} in {summary['seconds']} s")
    return 0 if ok else 1


if __name__ == "__main__":
    rc = main()
    sys.stdout.flush()
    import os
    os._exit(rc)
