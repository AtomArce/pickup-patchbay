"""Parametric tooth row: one tooth, arrayed round a mouth rim, joined to a base strip (Blender-side).

How a modeller does stylised teeth: model one tooth, array it along the rim, and tune a handful of numbers
(count, span, size ratios) while comparing with the references through matched cameras
(tools/refmatch.py). A lead agent should tune these parameters, not sculpt teeth one by one.

In a live session (blender_py):   import runpy; ns = runpy.run_path(".../tools/tooth_row.py")
                                  ob = ns["build"]({...params...})            # Blender mesh booleans
                                  ob, seat = ns["build_cad"]({...}, workdir)  # build123d: exact, + glue-seat cutter
Headless:   blender -b --factory-startup --python tools/tooth_row.py -- --params p.json --out teeth.stl

Frame: mm, Z up, the mouth faces +X; azimuth is measured round +Z from +X (left is +Y).
Params (JSON object):
  name            object name, e.g. "CHOMP_teeth_upper"
  n               number of teeth
  arc_deg         [a0, a1] azimuths of the first and last tooth centres
  rim_radius      distance from the Z axis to the outer face of the teeth (mm)
  thickness       radial depth of teeth and strip (mm)
  z_base          height of the tooth bases (the strip top) (mm)
  direction       "down" (upper row: tips point -Z) or "up" (lower row)
  heights         one number, or a list of n (tooth height from base to tip, mm)
  base_frac       tooth base width as a fraction of the pitch (0..1, default 0.9)
  tip_width       flat tip width (mm, >= 0.8 so it prints; default 1.0)
  strip_height    height of the base strip behind the teeth (mm, default 3)
  strip_pad_deg   strip extends at least this far past the first and last tooth's full base (default 4)
  stagger         shift every tooth by this fraction of the pitch (lower row vs upper: 0.5)
  segments        strip segments per tooth pitch (default 6)
The result is one watertight mesh (teeth unioned to the strip one at a time, EXACT solver, no use_self).
"""

from __future__ import annotations

import argparse
import json
import math
import os
import shlex
import sys


def _argv(argv: list[str]) -> list[str]:
    if os.environ.get("R2P_PART_ARGS", "").strip():
        return shlex.split(os.environ["R2P_PART_ARGS"])
    return argv[argv.index("--") + 1:] if "--" in argv else []


def layout(p: dict) -> list[dict]:
    """Tooth centres and sizes (pure Python; tested without Blender)."""
    n = int(p["n"])
    a0, a1 = (float(x) for x in p["arc_deg"])
    pitch = (a1 - a0) / (n - 1) if n > 1 else 0.0
    shift = float(p.get("stagger", 0.0)) * pitch
    heights = p["heights"] if isinstance(p["heights"], list) else [p["heights"]] * n
    if len(heights) != n:
        raise ValueError(f"heights has {len(heights)} values for n={n}")
    r = float(p["rim_radius"])
    pitch_mm = abs(math.radians(pitch)) * r if n > 1 else float(p.get("base_mm", 10.0))
    base = float(p.get("base_frac", 0.9)) * pitch_mm
    tip = max(float(p.get("tip_width", 1.0)), 0.8)
    if tip >= base:
        raise ValueError(f"tip_width {tip} must be smaller than the base {base:.2f} mm")
    return [{"az": a0 + i * pitch + shift, "height": float(heights[i]), "base": base, "tip": tip} for i in range(n)]


def strip_span(p: dict, teeth: list[dict]) -> tuple[float, float]:
    """Azimuth range of the base strip: it covers every tooth's full base plus the pad (end teeth never overhang)."""
    r_in = float(p["rim_radius"]) - float(p["thickness"])
    half = max(math.degrees(t["base"] / 2.0 / r_in) for t in teeth)
    pad = max(float(p.get("strip_pad_deg", 4.0)), half + 1.0)
    azs = [t["az"] for t in teeth]
    return min(azs) - pad, max(azs) + pad


def build(p: dict):
    """Build the row in the current scene; returns the object (named p['name'])."""
    import bmesh
    import bpy
    from mathutils import Matrix, Vector

    name = p.get("name", "CHOMP_teeth")
    sign = -1.0 if p.get("direction", "down") == "down" else 1.0
    r_out = float(p["rim_radius"])
    t = float(p["thickness"])
    zb = float(p["z_base"])
    sh = float(p.get("strip_height", 3.0))
    teeth = layout(p)

    def new_obj(nm, bm):
        me = bpy.data.meshes.new(nm)
        bm.to_mesh(me)
        bm.free()
        ob = bpy.data.objects.new(nm, me)
        bpy.context.scene.collection.objects.link(ob)
        return ob

    # strip: an annular sector from first-pad to last+pad, radial r_out-t..r_out, z from zb (base) away from the tips
    s0, s1 = strip_span(p, teeth)
    seg = max(2, int(p.get("segments", 6)) * max(1, len(teeth)))
    z0, z1 = (zb, zb - sign * sh)  # the strip lies on the side opposite the tips
    zlo, zhi = min(z0, z1), max(z0, z1)
    bm = bmesh.new()
    rings = []
    for k in range(seg + 1):
        a = math.radians(s0 + (s1 - s0) * k / seg)
        ca, sa = math.cos(a), math.sin(a)
        rings.append([bm.verts.new((r * ca, r * sa, z)) for r in (r_out - t, r_out) for z in (zlo, zhi)])
    for k in range(seg):
        a, b = rings[k], rings[k + 1]
        # quads: inner (0,1), outer (2,3), bottom (0,2), top (1,3)
        for i, j in ((0, 1), (3, 2), (2, 0), (1, 3)):
            bm.faces.new((a[i], a[j], b[j], b[i]))
    bm.faces.new((rings[0][0], rings[0][2], rings[0][3], rings[0][1]))
    bm.faces.new((rings[-1][1], rings[-1][3], rings[-1][2], rings[-1][0]))
    bmesh.ops.recalc_face_normals(bm, faces=bm.faces)
    strip = new_obj(name, bm)

    # each tooth: a trapezoid (base -> flat tip) extruded radially by t, sunk 0.5 mm into the strip
    for i, tt in enumerate(teeth):
        bm = bmesh.new()
        hb, ht, h = tt["base"] / 2.0, tt["tip"] / 2.0, tt["height"]
        prof = [(-hb, -0.5), (hb, -0.5), (ht, h), (-ht, h)]  # (tangent, along the tip direction)
        vs = []
        for rr in (r_out - t, r_out + 0.0):
            vs.append([bm.verts.new((rr, u, sign * v)) for u, v in prof])
        inner, outer = vs
        bm.faces.new(list(reversed(inner)))
        bm.faces.new(outer)
        for k in range(4):
            bm.faces.new((inner[k], inner[(k + 1) % 4], outer[(k + 1) % 4], outer[k]))
        bmesh.ops.recalc_face_normals(bm, faces=bm.faces)
        m = Matrix.Translation(Vector((0, 0, zb))) @ Matrix.Rotation(math.radians(tt["az"]), 4, "Z")
        bmesh.ops.transform(bm, matrix=m, verts=bm.verts)
        tooth = new_obj(f"{name}_tooth{i}", bm)
        mod = strip.modifiers.new("u", "BOOLEAN")
        mod.operation, mod.solver, mod.object = "UNION", "EXACT", tooth
        dg = bpy.context.evaluated_depsgraph_get()
        me = bpy.data.meshes.new_from_object(strip.evaluated_get(dg))
        strip.modifiers.remove(mod)
        old, strip.data = strip.data, me
        bpy.data.meshes.remove(old)
        bpy.data.objects.remove(tooth, do_unlink=True)
    strip.data.name = name
    strip["tooth_row_params"] = json.dumps(p)
    return strip


CAD_PYTHON = os.environ.get("R2P_B123D_PYTHON", "/home/atom/opt/b123d-venv/bin/python")
CAD_TOOL = os.path.join(os.path.dirname(os.path.abspath(__file__)), "tooth_row_b123d.py")


def build_cad(p: dict, workdir: str, seat: bool = True):
    """The same row from build123d (exact CAD), imported into the scene; also the glue-seat cutter if `seat`.

    build123d lives in its own venv (numpy 2) and runs as a child process, so Blender's numpy is never touched;
    the child inherits Blender's Landlock sandbox. `workdir` must be writable (under ~/dsh-work).
    Returns (row object, seat cutter object or None)."""
    import subprocess

    import bpy

    name = p.get("name", "CHOMP_teeth")
    os.makedirs(workdir, exist_ok=True)
    row_stl, seat_stl = os.path.join(workdir, f"{name}.stl"), os.path.join(workdir, f"{name}_seat.stl")
    cmd = [CAD_PYTHON, CAD_TOOL, "--params", json.dumps(p), "--out", row_stl] + (["--seat", seat_stl] if seat else [])
    r = subprocess.run(cmd, capture_output=True, text=True, timeout=300)
    if r.returncode != 0:
        raise RuntimeError(f"tooth_row_b123d failed: {(r.stderr or r.stdout)[-600:]}")

    def imp(path, nm):
        before = set(bpy.data.objects)
        bpy.ops.wm.stl_import(filepath=path)
        ob = next(o for o in bpy.data.objects if o not in before)
        ob.name = ob.data.name = nm
        return ob

    row = imp(row_stl, name)
    row["tooth_row_params"] = json.dumps(p)
    cutter = imp(seat_stl, f"{name}_seat_cutter") if seat else None
    return row, cutter


def main(argv: list[str]) -> None:
    ap = argparse.ArgumentParser(prog="tooth_row")
    ap.add_argument("--params", required=True, help="JSON file or inline JSON")
    ap.add_argument("--out", help="write an STL here (mm)")
    a = ap.parse_args(_argv(argv))
    raw = a.params
    p = json.loads(raw) if raw.strip().startswith("{") else json.loads(open(raw).read())
    import bpy

    bpy.ops.wm.read_factory_settings(use_empty=True)
    ob = build(p)
    if a.out:
        for o in bpy.context.scene.objects:
            o.select_set(o is ob)
        bpy.context.view_layer.objects.active = ob
        bpy.ops.wm.stl_export(filepath=a.out, export_selected_objects=True)
        print(f"TOOTH_ROW {ob.name} teeth={p['n']} -> {a.out}")


if __name__ == "__main__":
    main(sys.argv)
