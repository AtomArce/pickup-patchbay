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
    vs = [bm.verts.new(v) for v in verts]
    for t in tris:
        try:
            bm.faces.new([vs[i] for i in t])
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
