"""Assembly clash check (Blender-side): do the parts of a modular build fit together, closed and through the hinge swing?

Each part passes blender_part_check on its own; this checks pairs. It loads the CHOMP_<part> mesh from each
jobs/<job>/build/<part>.blend (world frame, mm), measures the exact boolean INTERSECT volume of each pair, and
for the swing rotates the moving parts about the hinge in build/interface.json (`hinge.axis_point`,
`axis_dir`, `open_deg`), the front (+X) going down.

    blender -b --factory-startup --python checks/assembly_clash.py -- --job-dir jobs/<job> \
        [--pair body_upper~jaw_lower ...] [--swing] [--max-mm3 0.5] [--out reports/clash.json]

Without --pair it checks every pair. --swing adds the angles 10..open_deg (step 10) for pairs that have one
moving part (jaw_lower, teeth_lower) and one fixed part. Exit 1 when any pair is over --max-mm3.
A press fit is meant to overlap: list such pairs with --allow a~b (reported, not failed).
Came from the chain-chomp-v2 pilot (2026-11-22): every part passed alone, and the head could not open.
"""

from __future__ import annotations

import argparse
import itertools
import json
import math
import os
import shlex
import sys
from pathlib import Path

MOVING = {"jaw_lower", "teeth_lower"}


def _argv(argv: list[str]) -> list[str]:
    if os.environ.get("R2P_PART_ARGS", "").strip():
        return shlex.split(os.environ["R2P_PART_ARGS"])
    return argv[argv.index("--") + 1:] if "--" in argv else []


def main(argv: list[str]) -> int:
    ap = argparse.ArgumentParser(prog="assembly_clash")
    ap.add_argument("--job-dir", required=True)
    ap.add_argument("--pair", action="append", default=[], help="a~b (repeatable); default every pair")
    ap.add_argument("--allow", action="append", default=[], help="a~b pairs that may overlap (press fits)")
    ap.add_argument("--swing", action="store_true")
    ap.add_argument("--max-mm3", type=float, default=0.5)
    ap.add_argument("--out", help="JSON report (default <job-dir>/reports/clash.json)")
    a = ap.parse_args(_argv(argv))

    import bmesh
    import bpy
    from mathutils import Matrix, Vector

    job = Path(a.job_dir).resolve()
    build = job / "build"
    bpy.ops.wm.read_factory_settings(use_empty=True)
    obs = {}
    for f in sorted(build.glob("*.blend")):
        name = f.stem
        with bpy.data.libraries.load(str(f), link=False) as (src, dst):
            dst.objects = [n for n in src.objects if n == f"CHOMP_{name}"]
        if dst.objects and dst.objects[0] is not None:
            o = dst.objects[0]
            bpy.context.scene.collection.objects.link(o)
            obs[name] = o

    def inter(x, y) -> dict:
        c = x.copy()
        c.data = x.data.copy()
        bpy.context.scene.collection.objects.link(c)
        m = c.modifiers.new("i", "BOOLEAN")
        m.operation, m.solver, m.object = "INTERSECT", "EXACT", y
        dg = bpy.context.evaluated_depsgraph_get()
        bm = bmesh.new()
        bm.from_object(c, dg)
        bm.transform(c.matrix_world)
        vol = bm.calc_volume(signed=False)
        pts = [v.co.copy() for v in bm.verts]
        bm.free()
        bpy.data.objects.remove(c, do_unlink=True)
        r = {"mm3": round(vol, 2)}
        if pts and vol > 0:
            r["where_min"] = [round(min(p[i] for p in pts), 1) for i in range(3)]
            r["where_max"] = [round(max(p[i] for p in pts), 1) for i in range(3)]
        return r

    pairs = [tuple(p.split("~")) for p in a.pair] or list(itertools.combinations(sorted(obs), 2))
    missing = sorted({n for p in pairs for n in p} - set(obs))
    allow = {frozenset(p.split("~")) for p in a.allow}
    report = {"job": job.name, "max_mm3": a.max_mm3, "missing_parts": missing, "closed": {}, "swing": {}, "fails": []}
    for x, y in pairs:
        if x in obs and y in obs:
            report["closed"][f"{x}~{y}"] = inter(obs[x], obs[y])

    if a.swing:
        hinge = json.loads((build / "interface.json").read_text()).get("hinge") or {}
        A = Vector(hinge.get("axis_point", (0, 0, 0)))
        axis = Vector(hinge.get("axis_dir", (0, 1, 0))).normalized()
        base = {n: obs[n].matrix_world.copy() for n in MOVING if n in obs}
        for ang in range(10, int(hinge.get("open_deg", 60)) + 1, 10):
            for sgn in (1, -1):  # keep the direction that drops the front (+X)
                R = Matrix.Translation(A) @ Matrix.Rotation(math.radians(ang * sgn), 4, axis) @ Matrix.Translation(-A)
                if (R @ Vector((48, 0, 0))).z < 0:
                    break
            for n in base:
                obs[n].matrix_world = R @ base[n]
            bpy.context.view_layer.update()
            row = {}
            for x, y in pairs:
                if x in obs and y in obs and ((x in MOVING) != (y in MOVING)):
                    row[f"{x}~{y}"] = inter(obs[x], obs[y])
            report["swing"][str(ang)] = row
        for n in base:
            obs[n].matrix_world = base[n]

    for pose, rows in [("0", report["closed"])] + list(report["swing"].items()):
        for k, r in rows.items():
            if r["mm3"] > a.max_mm3 and frozenset(k.split("~")) not in allow:
                report["fails"].append(f"{k} at {pose} deg: {r['mm3']} mm3")
    if missing:
        report["fails"].append(f"missing parts: {', '.join(missing)}")
    out = Path(a.out) if a.out else job / "reports" / "clash.json"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(report, indent=1))
    print(("CLASH PASS" if not report["fails"] else "CLASH FAIL") + f" {job.name}: " + "; ".join(report["fails"][:12]))
    return 1 if report["fails"] else 0


if __name__ == "__main__":
    rc = main(sys.argv)
    sys.stdout.flush()
    os._exit(rc)
