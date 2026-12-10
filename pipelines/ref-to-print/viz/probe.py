"""Look-dev probe: what the STLs are made of, in the same mm frame the region rules use.

    /Applications/Blender.app/Contents/MacOS/Blender -b --factory-startup --python viz/probe.py -- \
        --job-dir jobs/<job> [--out <dir>] [--up-axis +Y] [--orientation as_is] [--crease 30] [--fine 15] [--top 20]

Reads the parts from <job>/params.json when it exists (stl, role, orientation, up_axis), else every
<job>/source/*.stl (the largest is the body), with `up_axis:` and `orientation:` lines from <job>/brief.md. It orients them exactly as viz/turntable.py does (front = -Y,
mm, on the ground at z = 0), then writes to <out> (default <job>/views):

    probe.json         per part: triangles, bbox, loose pieces, and the largest smooth islands at the coarse and
                       fine crease (area mm^2, faces, centre x/y/z mm, az, mean normal). `rank`/`frank` in a
                       region rule are these positions in the list (0 = largest).
    probe-islands.jpg  6 ortho views (front, right, back / left, top, three-quarter), the 10 largest coarse
                       islands coloured in this order: red, green, blue, yellow, magenta, cyan, orange, violet,
                       grey, brown; everything else black.

Replaces the one-off inspect/islands/ortho scripts used for the super-crown (Dec 2026).
"""

from __future__ import annotations

import json
import math
import sys
from pathlib import Path

import bpy

sys.path.insert(0, str(Path(__file__).resolve().parent))
import turntable as tt  # noqa: E402

PALETTE = [(1, 0, 0), (0, 0.7, 0), (0, 0.3, 1), (1, 0.8, 0), (1, 0, 1), (0, 1, 1), (1, 0.5, 0), (0.5, 0, 1),
           (0.5, 0.5, 0.5), (0.3, 0.15, 0)]


def parse_args():
    argv = sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else []
    a = {"job_dir": Path.cwd(), "out": None, "up_axis": None, "orientation": None, "crease": 30.0, "fine": 15.0,
         "top": 20}
    it = iter(argv)
    for k in it:
        key = k.lstrip("-").replace("-", "_")
        if key not in a:
            raise SystemExit(f"unknown option {k}")
        v = next(it)
        a[key] = Path(v) if key in ("job_dir", "out") else float(v) if key in ("crease", "fine") else \
            int(v) if key == "top" else v
    a["job_dir"] = a["job_dir"].resolve()
    a["out"] = (a["out"] or a["job_dir"] / "views").resolve()
    return a


def part_specs(job_dir: Path, a: dict):
    pj = job_dir / "params.json"
    P = json.loads(pj.read_text()) if pj.exists() else {}
    if P.get("parts"):
        specs = [{"name": s["name"], "stl": job_dir / s["stl"], "role": s.get("role")} for s in P["parts"]]
    else:
        stls = sorted((job_dir / "source").glob("*.stl"), key=lambda p: -p.stat().st_size)
        if not stls:
            raise SystemExit(f"no STLs in {job_dir / 'source'}")
        specs = [{"name": p.stem.upper()[:24], "stl": p, "role": "body" if i == 0 else "attached"}
                 for i, p in enumerate(stls)]
    brief = {}  # `up_axis: +Y` / `orientation: as_is` lines in brief.md, when there are no params yet
    if (job_dir / "brief.md").exists():
        for line in (job_dir / "brief.md").read_text().splitlines():
            k, _, v = line.strip().lstrip("-* ").partition(":")
            if k.strip() in ("up_axis", "orientation") and v.strip():
                brief[k.strip()] = v.strip().strip("`")
    orientation = a["orientation"] or P.get("orientation") or brief.get("orientation", "as_is")
    up_axis = a["up_axis"] or P.get("up_axis") or brief.get("up_axis", "+Z")
    return specs, orientation, up_axis


def islands_table(bm, ob, crease: float, top: int):
    isl = tt.face_islands(bm, crease)
    rows = []
    for k, members in enumerate(isl):
        area = sum(f.calc_area() for f in members)
        if area <= 0:
            continue
        c = sum((f.calc_center_median() * f.calc_area() for f in members), members[0].normal * 0) / area
        n = sum((f.normal * f.calc_area() for f in members), members[0].normal * 0)
        c, n = ob.matrix_world @ c, (ob.matrix_world.to_3x3() @ n)
        n = n.normalized() if n.length else n
        rows.append((area, k, c, n, len(members)))
    rows.sort(key=lambda r: -r[0])
    table = [{"rank": i, "area_mm2": round(A * 1e6, 1), "faces": cnt,
              "centre_mm": [round(v * 1000, 2) for v in c],
              "az_deg": round(math.degrees(math.atan2(c.y, c.x)), 1),
              "normal": [round(v, 3) for v in n]} for i, (A, k, c, n, cnt) in enumerate(rows[:top])]
    return table, [isl[r[1]] for r in rows], len(isl)


def main():
    import bmesh
    a = parse_args()
    specs, orientation, up_axis = part_specs(a["job_dir"], a)
    sc = tt.empty_scene()
    parts, body = [], None
    for s in specs:
        ob = tt.import_stl(s["stl"], s["name"], 0.001)
        parts.append(ob)
        if s["role"] == "body":
            body = ob
    body = body or parts[0]
    lo, hi = tt.orient(parts, body, orientation, 0.15, (), up_axis)
    out = {"schema": "lookdev.probe/1", "job_dir": str(a["job_dir"]), "orientation": orientation,
           "up_axis": up_axis, "crease_deg": a["crease"], "fine_crease_deg": a["fine"],
           "assembly_bbox_mm": {"lo": [round(v * 1000, 2) for v in lo], "hi": [round(v * 1000, 2) for v in hi]},
           "parts": []}
    for ob in parts:
        bm = bmesh.new()
        bm.from_mesh(ob.data)
        bm.faces.ensure_lookup_table()
        plo, phi = tt.world_bbox([ob])
        coarse, coarse_isl, n_coarse = islands_table(bm, ob, a["crease"], a["top"])
        fine, _, n_fine = islands_table(bm, ob, a["fine"], a["top"])
        pieces = len(tt.face_islands(bm, 181))  # every shared edge joins: connected pieces
        out["parts"].append({
            "name": ob.name, "triangles": len(bm.faces), "loose_pieces": pieces,
            "bbox_mm": {"lo": [round(v * 1000, 2) for v in plo], "hi": [round(v * 1000, 2) for v in phi],
                        "size": [round((h - l) * 1000, 2) for l, h in zip(plo, phi)]},
            "islands": {"count": n_coarse, "largest": coarse},
            "fine_islands": {"count": n_fine, "largest": fine}})
        tt.log(f"probe {ob.name}: {len(bm.faces)} tris, {pieces} pieces, {n_coarse} islands at {a['crease']} deg, "
               f"{n_fine} at {a['fine']} deg")
        mats = [bpy.data.materials.new(f"isl{i}") for i in range(len(PALETTE))] + [bpy.data.materials.new("rest")]
        for m, col in zip(mats, PALETTE + [(0.03, 0.03, 0.03)]):
            m.diffuse_color = (*col, 1)
            ob.data.materials.append(m)
        rest = len(mats) - 1
        for f in bm.faces:
            f.material_index = rest
        for i, members in enumerate(coarse_isl[:len(PALETTE)]):
            for f in members:
                f.material_index = i
        bm.to_mesh(ob.data)
        bm.free()
    a["out"].mkdir(parents=True, exist_ok=True)
    (a["out"] / "probe.json").write_text(json.dumps(out, indent=1))
    tt.log(f"probe.json -> {a['out'] / 'probe.json'}")
    sc.render.engine = "BLENDER_WORKBENCH"
    sc.display.shading.light = "STUDIO"
    sc.display.shading.color_type = "MATERIAL"
    sc.view_settings.view_transform = "Standard"
    sc.world = bpy.data.worlds.new("white")
    sc.world.color = (1, 1, 1)
    tt.ortho_sheet(sc, a["out"] / "probe-islands.jpg", tile=400)


if __name__ == "__main__":
    main()
