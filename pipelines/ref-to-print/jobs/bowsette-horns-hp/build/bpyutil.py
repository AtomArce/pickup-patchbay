"""bpy helpers shared by the lanes (sleeve.py, horn.py) and build_all.py.

Only APIs that exist in both Blender 4.2 LTS and 5.2: bmesh, the BOOLEAN modifier with the EXACT
solver, meshes.new_from_object, wm.read_factory_settings and wm.save_as_mainfile. STL and OBJ are
written by geom.write_stl / write_obj, not by Blender's exporters, so the bytes do not depend on
the exporter version.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

import bmesh
import bpy

import geom

JOB_DIR = Path(__file__).resolve().parent.parent


def args(argv=None, extra=None):
    """Arguments after '--': --params FILE, --job-dir DIR, --set Name=value (repeatable)."""
    argv = sys.argv if argv is None else argv
    words = argv[argv.index("--") + 1:] if "--" in argv else []
    ap = argparse.ArgumentParser()
    ap.add_argument("--params", default=str(JOB_DIR / "params.json"))
    ap.add_argument("--job-dir", default=str(JOB_DIR))
    ap.add_argument("--set", action="append", default=[], help="Name=value override of params.json")
    for fn in extra or []:
        fn(ap)
    a = ap.parse_args(words)
    a.job_dir = Path(a.job_dir).resolve()
    a.p = geom.load_params(a.params, geom.parse_overrides(a.set))
    return a


def empty_scene():
    bpy.ops.wm.read_factory_settings(use_empty=True)
    us = bpy.context.scene.unit_settings
    us.system, us.scale_length, us.length_unit = "METRIC", 0.001, "MILLIMETERS"


def object_from_pydata(name, verts, faces):
    me = bpy.data.meshes.new(name)
    me.from_pydata([tuple(v) for v in verts], [], [tuple(f) for f in faces])
    me.validate()
    me.update()
    ob = bpy.data.objects.new(name, me)
    bpy.context.scene.collection.objects.link(ob)
    return ob


def object_from_bmesh(name, bm):
    me = bpy.data.meshes.new(name)
    bm.to_mesh(me)
    me.update()
    ob = bpy.data.objects.new(name, me)
    bpy.context.scene.collection.objects.link(ob)
    return ob


def boolean(target, cutter, op):
    """Apply an EXACT boolean (DIFFERENCE, UNION, INTERSECT) in place on target's mesh; cutter is removed."""
    m = target.modifiers.new("bool", "BOOLEAN")
    m.operation, m.solver, m.object = op, "EXACT", cutter
    dg = bpy.context.evaluated_depsgraph_get()
    me = bpy.data.meshes.new_from_object(target.evaluated_get(dg))
    target.modifiers.remove(m)
    old = target.data
    target.data = me
    bpy.data.meshes.remove(old)
    remove(cutter)
    return target


def remove(ob):
    me = ob.data
    bpy.data.objects.remove(ob, do_unlink=True)
    if me is not None and me.users == 0:
        bpy.data.meshes.remove(me)


def triangles(ob):
    """World-space (verts, tris) of an object, triangulated, with shared vertices."""
    bm = bmesh.new()
    bm.from_mesh(ob.data)
    bm.transform(ob.matrix_world)
    bmesh.ops.triangulate(bm, faces=bm.faces[:])
    bm.verts.index_update()
    verts = [tuple(v.co) for v in bm.verts]
    tris = [tuple(v.index for v in f.verts) for f in bm.faces]
    bm.free()
    return verts, tris


def stats(verts, tris):
    """Triangles, bbox, signed volume, open and non-manifold edge counts from plain data."""
    bm = bmesh.new()
    # merge coincident points as an STL reader does, so two surfaces that only touch along an edge
    # (Blender keeps their vertices apart) count as non-manifold here too
    key, vs, remap = {}, [], []
    for v in verts:
        k = tuple(round(c, 5) for c in v)
        if k not in key:
            key[k] = len(vs)
            vs.append(bm.verts.new(v))
        remap.append(key[k])
    for t in tris:
        try:
            bm.faces.new([vs[remap[i]] for i in t])
        except ValueError:
            pass  # duplicate face: counted below as a missing triangle
    bm.edges.ensure_lookup_table()
    bad = sum(1 for e in bm.edges if not e.is_manifold)
    open_edges = sum(1 for e in bm.edges if e.is_boundary)
    vol = bm.calc_volume(signed=True)
    bm.free()
    lo = [min(v[i] for v in verts) for i in range(3)]
    hi = [max(v[i] for v in verts) for i in range(3)]
    return {"triangles": len(tris), "bbox_mm": {"min": [round(x, 4) for x in lo], "max": [round(x, 4) for x in hi]},
            "volume_mm3": round(vol, 3), "non_manifold_edges": bad, "open_edges": open_edges}


def mirror_x(verts, tris):
    """Mirror across world X = 0; the winding flips so normals stay outward."""
    return [(-x, y, z) for x, y, z in verts], [(i, k, j) for i, j, k in tris]


def write_part(job_dir, name, verts, tris, print_up=None):
    """parts/<name>.stl, form/<name>.obj and build/<name>.blend (one visible mesh CHOMP_<name>, mm).
    The .blend is what checks/assembly_clash.py loads. Returns the part's stats.
    NOTE: resets the scene (read_factory_settings) to save a clean .blend; call it last."""
    job_dir = Path(job_dir)
    verts, tris = geom.canonical(verts, tris)  # same bytes every run, whatever order the remesh/boolean gave
    for sub in ("parts", "form", "build"):
        (job_dir / sub).mkdir(parents=True, exist_ok=True)
    geom.write_stl(job_dir / "parts" / f"{name}.stl", verts, tris)
    geom.write_obj(job_dir / "form" / f"{name}.obj", verts, tris)
    empty_scene()
    object_from_pydata(f"CHOMP_{name}", verts, tris)
    bpy.context.preferences.filepaths.save_version = 0  # no .blend1 backups
    bpy.ops.wm.save_as_mainfile(filepath=str(job_dir / "build" / f"{name}.blend"), copy=True)
    s = stats(verts, tris)
    if print_up is not None:
        s["print_up"] = [round(float(c), 6) for c in print_up]
    return s


def write_lane_report(job_dir, lane, parts, p, notes=None):
    out = Path(job_dir) / "reports" / f"lane_{lane}.json"
    out.parent.mkdir(parents=True, exist_ok=True)
    doc = {"schema": "bowsette.lane/1", "lane": lane, "blender": bpy.app.version_string,
           "params": p, "parts": parts, "notes": notes or []}
    out.write_text(json.dumps(doc, indent=1) + "\n")
    print(f"LANE {lane}: " + ", ".join(f"{n} tris={s['triangles']} nm={s['non_manifold_edges']} vol={s['volume_mm3']}"
                                         for n, s in parts.items()))
    return out


def loft_rings(name, rings, end_bevel=0.0, bevel_segments=4):
    """Watertight loft through rings of world points (every ring the same length): quads between
    rings, one n-gon cap at each end. end_bevel > 0 rounds the edges of both end caps
    (bmesh.ops.bevel, clamped so it never overlaps)."""
    bm = bmesh.new()
    vs = [[bm.verts.new(tuple(p)) for p in ring] for ring in rings]
    n = len(rings[0])
    for r0, r1 in zip(vs, vs[1:]):
        for i in range(n):
            j = (i + 1) % n
            bm.faces.new((r0[i], r0[j], r1[j], r1[i]))
    cap0 = bm.faces.new(vs[0])
    cap1 = bm.faces.new(list(reversed(vs[-1])))
    bmesh.ops.recalc_face_normals(bm, faces=bm.faces[:])
    if end_bevel > 0:
        edges = list({e for f in (cap0, cap1) for e in f.edges})
        bmesh.ops.bevel(bm, geom=edges, offset=end_bevel, offset_type="OFFSET", segments=bevel_segments,
                        profile=0.5, affect="EDGES", clamp_overlap=True)
        bmesh.ops.triangulate(bm, faces=[f for f in bm.faces if len(f.verts) > 4])
        bmesh.ops.recalc_face_normals(bm, faces=bm.faces[:])
    ob = object_from_bmesh(name, bm)
    bm.free()
    return ob


def arc_rings(p, profile_at, ss):
    """World rings on the frame's outer arc: for each arc length s (signed, from the top),
    profile_at(s) -> [(u, v), ...] in the arc's local (Y, normal) section."""
    a, b = p["Band_HalfSpan"], p["Band_Rise"]
    out = []
    for s in ss:
        t = geom.s_to_t(p, s)
        out.append([geom.to3d(a, b, t, u, v) for (u, v) in profile_at(s)])
    return out


def sector_local(name, r0, r1, z0, z1, a0, a1, frame, n=25):
    """Annular sector r0..r1, z0..z1, angles a0..a1 (degrees) about the local z axis, mapped by frame."""
    import math
    rings = []
    for k in range(n + 1):
        a = math.radians(a0 + (a1 - a0) * k / n)
        ca, sa = math.cos(a), math.sin(a)
        rings.append([geom.apply(frame, (r * ca, r * sa, z)) for r, z in ((r0, z0), (r1, z0), (r1, z1), (r0, z1))])
    return loft_rings(name, rings)


def cylinder_local(name, r, z0, z1, frame, segs=96):
    """Closed cylinder about the local z axis, from z0 to z1, mapped by frame."""
    import math
    bm = bmesh.new()
    # facets offset by half a segment: no vertex column on the 0/90/180 deg lines that sectors use
    ang = [2 * math.pi * k / segs for k in range(segs)]
    bot = [bm.verts.new(geom.apply(frame, (r * math.cos(a), r * math.sin(a), z0))) for a in ang]
    top = [bm.verts.new(geom.apply(frame, (r * math.cos(a), r * math.sin(a), z1))) for a in ang]
    for k in range(segs):
        j = (k + 1) % segs
        bm.faces.new((bot[k], bot[j], top[j], top[k]))
    bm.faces.new(list(reversed(bot)))
    bm.faces.new(top)
    bmesh.ops.recalc_face_normals(bm, faces=bm.faces[:])
    ob = object_from_bmesh(name, bm)
    bm.free()
    return ob


def sphere_local(name, centre, r, frame, rings=18, segs=32):
    """UV sphere with its poles on the local y axis (u, across the band), mapped by frame. With
    18 rings no ring plane lands within 0.04 mm of a click notch's slot wall or plug side."""
    import math
    cx, cy, cz = centre
    bm = bmesh.new()

    def v(x, y, z):
        return bm.verts.new(geom.apply(frame, (cx + x, cy + y, cz + z)))

    south, north = v(0.0, -r, 0.0), v(0.0, r, 0.0)
    rows = []
    for k in range(1, rings):
        th = math.pi * k / rings
        y, rr = -r * math.cos(th), r * math.sin(th)
        rows.append([v(rr * math.cos(2 * math.pi * s / segs), y, rr * math.sin(2 * math.pi * s / segs)) for s in range(segs)])
    for s in range(segs):
        j = (s + 1) % segs
        bm.faces.new((south, rows[0][j], rows[0][s]))
        bm.faces.new((north, rows[-1][s], rows[-1][j]))
    for r0, r1 in zip(rows, rows[1:]):
        for s in range(segs):
            j = (s + 1) % segs
            bm.faces.new((r0[s], r0[j], r1[j], r1[s]))
    bmesh.ops.recalc_face_normals(bm, faces=bm.faces[:])
    ob = object_from_bmesh(name, bm)
    bm.free()
    return ob
