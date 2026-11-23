#!/usr/bin/env python3
"""Mate probe for chain-chomp-v2 (lead tool, READ-ONLY on the parts).

Answers one question: do body_upper and jaw_lower (+teeth_lower) fit each other
through the whole hinge swing, and do the tang stop pads bear on the lug faces?

Run headless from anywhere:
  blender -b --factory-startup --python jobs/chain-chomp-v2/build/mate_probe.py -- \
      [--job-dir jobs/chain-chomp-v2] [--out /tmp/mate.json]

Numbers come from build/interface.json (hinge axis, sweep). Writes JSON with:
  sweep[angle]  interference volume jaw/teeth vs body (mm3) + world bbox + min gap (mm)
  stops         pad contact at 0 and 60 deg: contact area (mm2) and gap (mm) per side
  planes        lug inner |y|, pad |y|, tang flank |y| (vertex-cluster check)
Acceptance for the mate fix (spec.md Motion + interface.json hinge_stops/sweep):
  interference <= 0.01 mm3 at every angle 0..60;
  min gap >= 0.25 mm over the FREE travel (5..55 deg), measured with the designated
  stop faces excluded - a part that stops must touch flush at the stops, so a gap rule
  that includes the stop faces can never be satisfied (r43 finding);
  overtravel (-3 and 63 deg) DOES bite (> 2 mm3);
  swing-stop (rotation-resisting, tangent-normal) contact >= 4 mm2 at 0 and 60 deg;
  axial capture >= 8 mm2 per side at 0 and 60 deg: body material outboard of the tang
  flank (|y| ~ 10) within 1.4 mm, so the jaw cannot climb out of the clevis. Flush
  bearing is NOT required - the pin at both ends plus this capture is the retention.
"""
import bpy, bmesh, json, math, os, sys
from mathutils import Vector, Matrix
from mathutils.bvhtree import BVHTree

argv = sys.argv[1:]


def arg(name, default=None):
    for i, a in enumerate(argv):
        if a == name and i + 1 < len(argv):
            return argv[i + 1]
        if a.startswith(name + "="):
            return a.split("=", 1)[1]
    return default


def _job_default():
    for cand in ("jobs/chain-chomp-v2",
                 "pipelines/ref-to-print/jobs/chain-chomp-v2",
                 "/home/atom/dev/pickup-patchbay/pipelines/ref-to-print/jobs/chain-chomp-v2"):
        if os.path.exists(os.path.join(cand, "build", "interface.json")):
            return cand
    return "jobs/chain-chomp-v2"


_ARGS_FILE = "/home/atom/dsh-work/design/chain-chomp-v2/mate-probe-args.json"
_ov = {}
if os.path.exists(_ARGS_FILE):
    try:
        _ov = json.load(open(_ARGS_FILE))
    except Exception as _e:
        print("MATE_PROBE_ARGFILE_BAD " + repr(_e))


def _opt(name, default=None):
    return arg("--" + name) or os.environ.get("MATE_" + name.upper()) or _ov.get(name) or default


JOB = os.path.abspath(_opt("job-dir", _job_default()))
OUT = _opt("out", "/tmp/mate-probe.json")
print("MATE_PROBE argv", argv, "JOB", JOB, "OUT", OUT)
IFACE = json.load(open(os.path.join(JOB, "build", "interface.json")))
AX_O = Vector(IFACE["hinge"]["axis_point"])
OPEN_DEG = float(IFACE["hinge"]["open_deg"])
GAP = float(IFACE.get("sweep_gap_mm", 0.3))
PAD_TOL = 0.1

rep = {"job": IFACE.get("job"), "axis": list(AX_O), "open_deg": OPEN_DEG,
       "parts": {}, "planes": {}, "sweep": [], "stops": {}, "pass": {}}


def rot(a_deg):
    return Matrix.Translation(AX_O) @ Matrix.Rotation(math.radians(a_deg), 4, 'Y') @ Matrix.Translation(-AX_O)


bpy.ops.wm.read_factory_settings(use_empty=True)
scn = bpy.context.scene
objs = {}
for tag in ("body_upper", "jaw_lower", "teeth_lower"):
    blend = os.path.join(JOB, "build", tag + ".blend")
    if not os.path.exists(blend):
        rep["parts"][tag] = "MISSING " + blend
        continue
    pre = set(bpy.data.objects)
    with bpy.data.libraries.load(blend, link=False) as (df, dt):
        dt.objects = list(df.objects)
    new = [o for o in bpy.data.objects if o.type == 'MESH' and o not in pre]
    named = [o for o in new if tag in o.name]
    best = max(named or new, key=lambda o: len(o.data.polygons))
    scn.collection.objects.link(best)
    best["P_M0"] = [list(r) for r in best.matrix_world]
    objs[tag] = best
bpy.context.view_layer.update()
body = objs.get("body_upper")
moving = [t for t in ("jaw_lower", "teeth_lower") if t in objs]
for t in moving:
    objs[t]["P_M0"] = [list(r) for r in objs[t].matrix_world]


def wbb(o):
    cs = [o.matrix_world @ Vector(c) for c in o.bound_box]
    return [[round(min(c[i] for c in cs), 2) for i in range(3)],
            [round(max(c[i] for c in cs), 2) for i in range(3)]]


def yplanes(o, xr, zr, label):
    buckets = {}
    for v in o.data.vertices:
        p = o.matrix_world @ v.co
        if xr[0] <= p.x <= xr[1] and zr[0] <= p.z <= zr[1]:
            if abs(p.y) < 9.0 or abs(p.y) > 20.0:
                continue
            k = round(p.y * 20.0) / 20.0
            buckets[k] = buckets.get(k, 0) + 1
    rep["planes"][label] = sorted([[k, n] for k, n in buckets.items() if n >= 3])


if body:
    yplanes(body, (-48, -14), (-14, 12), "body_lug_zone_y")
if "jaw_lower" in objs:
    yplanes(objs["jaw_lower"], (-48, -14), (-14, 6), "jaw_tang_zone_y")


def tree(o):
    dg = bpy.context.evaluated_depsgraph_get()
    return BVHTree.FromObject(o, dg), o.matrix_world.inverted()


def inter_mm3(o, other):
    m = o.modifiers.new("bx", 'BOOLEAN')
    m.operation = 'INTERSECT'
    m.solver = 'EXACT'
    m.object = other
    dg = bpy.context.evaluated_depsgraph_get()
    ev = o.evaluated_get(dg)
    me = bpy.data.meshes.new_from_object(ev, depsgraph=dg)
    o.modifiers.remove(m)
    bpy.context.view_layer.update()
    vol, bb = 0.0, None
    if len(me.polygons):
        bm = bmesh.new(); bm.from_mesh(me)
        vol = abs(bm.calc_volume(signed=True))
        cos = [o.matrix_world @ v.co for v in bm.verts]
        bm.free()
        bb = [[round(min(c[i] for c in cos), 1) for i in range(3)],
              [round(max(c[i] for c in cos), 1) for i in range(3)]]
    bpy.data.meshes.remove(me)
    return round(vol, 3), bb


def min_gap(o, other, stride=7):
    """world distance from o's surface to other's surface (0 if inside/overlapping)"""
    bt, inv = tree(other)
    mw = o.matrix_world
    best = 1e9
    worst = None
    for i, v in enumerate(o.data.vertices):
        if i % stride or i in STOP_VERTS:
            continue
        p = mw @ v.co
        hit = bt.find_nearest(inv @ p)
        if hit[0] is None:
            continue
        d = (p - (other.matrix_world @ hit[0])).length
        if d < best:
            best, worst = d, [round(c, 1) for c in p]
    return round(best, 3), worst


# The designated stop faces (jaw faces near the hinge whose normal is along the rotation
# tangent) are ALLOWED to run flush against their abutment walls, so they must not count
# in the sliding-gap rule. Rotation about the hinge axis (global Y through AX_O) preserves
# r, |y| and normal-vs-tangent, so this set is computed once in local space.
STOP_VERTS = set()
if "jaw_lower" in objs:
    _j = objs["jaw_lower"]
    if _j.matrix_world.to_quaternion().angle < 1e-6:
        _bm = bmesh.new(); _bm.from_mesh(_j.data)
        for _f in _bm.faces:
            _c = _f.calc_center_median()
            _rad = _c - Vector((AX_O.x, 0.0, AX_O.z))
            _rr = math.hypot(_rad.x, _rad.z)
            if not (4.0 <= _rr <= 24.0) or abs(_c.y) > 11.2 or _f.calc_area() < 0.5:
                continue
            _t = Vector((-_rad.z, 0.0, _rad.x)); _t.normalize()
            if abs(_f.normal.dot(_t)) > 0.7:
                STOP_VERTS.update(v.index for v in _f.verts)
        _bm.free()
        rep["stop_face_vertices_excluded_from_gap"] = len(STOP_VERTS)


angles = [-3] + list(range(0, int(OPEN_DEG) + 1, 5)) + [int(OPEN_DEG) + 3]
if body:
    for t in moving:
        objs[t].matrix_world = Matrix(objs[t]["P_M0"])
    for a in angles:
        R = rot(a)
        for t in moving:
            objs[t].matrix_world = R @ Matrix(objs[t]["P_M0"])
        row = {"angle_deg": a}
        tot = 0.0
        for t in moving:
            v, bb = inter_mm3(objs[t], body)
            g, gp = (min_gap(objs[t], body)
                     if (t == "jaw_lower" and 5 <= a <= int(OPEN_DEG) - 5)
                     else (None, None))
            row[t] = {"inter_mm3": v, "bbox_world": bb, "min_gap_mm": g, "gap_at": gp}
            tot += v
        row["total_inter_mm3"] = round(tot, 3)
        rep["sweep"].append(row)
    for t in moving:
        objs[t].matrix_world = Matrix(objs[t]["P_M0"])

# ---- stop pad contact: jaw faces flush at |y| ~ 11 vs body material beyond ----
def in_poly_xz(loop, x, z):
    inside = False
    n = len(loop)
    for i in range(n):
        x1, z1 = loop[i].x, loop[i].z
        x2, z2 = loop[(i + 1) % n].x, loop[(i + 1) % n].z
        if (z1 > z) != (z2 > z):
            xin = x1 + (z - z1) * (x2 - x1) / (z2 - z1)
            if x < xin:
                inside = not inside
    return inside


def pad_contact(a_deg):
    if not body or "jaw_lower" not in objs:
        return None
    jaw = objs["jaw_lower"]
    jaw.matrix_world = rot(a_deg) @ Matrix(jaw["P_M0"])
    bpy.context.view_layer.update()
    bt, inv = tree(body)
    mw = jaw.matrix_world
    out = {}
    for sign in (1, -1):
        pts = []
        bm = bmesh.new(); bm.from_mesh(jaw.data)
        for f in bm.faces:
            c = f.calc_center_median()
            n = f.normal
            if abs(n.y) < 0.95 or not (9.9 <= abs(c.y) <= 10.1) or (c.y * sign) < 0:
                continue
            loop = [v.co for v in f.verts]
            xs = [v.co.x for v in f.verts]
            zs = [v.co.z for v in f.verts]
            nx = max(1, int((max(xs) - min(xs)) / 0.5) + 1)
            nz = max(1, int((max(zs) - min(zs)) / 0.5) + 1)
            for i in range(nx + 1):
                for j in range(nz + 1):
                    x = min(xs) + (max(xs) - min(xs)) * i / nx
                    z = min(zs) + (max(zs) - min(zs)) * j / nz
                    if not in_poly_xz(loop, x, z):
                        continue
                    pts.append(mw @ Vector((x, c.y, z)))
        bm.free()
        step = 0.5
        cell_area = step * step
        touch = 0
        gaps = []
        for p in pts:
            hit = bt.find_nearest(inv @ p)
            if hit[0] is None:
                continue
            q = body.matrix_world @ hit[0]
            dist = (q - p).length
            # capture: body material OUTBOARD of the tang flank within 1.4 mm -> the jaw
            # cannot leave the clevis axially. Flush contact is not required (and must not
            # be, or the 0.3 sliding gap rule could never hold).
            if dist <= 1.4 and (q.y - p.y) * sign >= -0.05:
                touch += 1
                gaps.append(round(dist, 3))
        out["sign_%+d" % sign] = {
            "flank_samples": len(pts),
            "capture_area_mm2": round(touch * cell_area, 2),
            "capture_max_gap_mm": max(gaps) if gaps else None}
    jaw.matrix_world = Matrix(jaw["P_M0"])
    bpy.context.view_layer.update()
    return out


def tangential_contact(a_deg):
    """Rotation-resisting contact: jaw faces near the hinge whose normal is mostly
    along the rotation tangent, and body material within 0.1 mm ahead of them.
    These are what actually stop the swing at 0 and 60 deg."""
    if not body or "jaw_lower" not in objs:
        return None
    jaw = objs["jaw_lower"]
    jaw.matrix_world = rot(a_deg) @ Matrix(jaw["P_M0"])
    bpy.context.view_layer.update()
    bt, inv = tree(body)
    mw, R = jaw.matrix_world, jaw.matrix_world.to_3x3()
    out = {}
    tot_area, gaps, faces = 0.0, [], 0
    bm = bmesh.new(); bm.from_mesh(jaw.data)
    for f in bm.faces:
        c = f.calc_center_median()
        p = mw @ c
        rad = p - AX_O
        rr = math.hypot(rad.x, rad.z)
        if not (4.0 <= rr <= 24.0) or abs(p.y) > 11.2:
            continue
        t = Vector((-rad.z, 0.0, rad.x))
        t.normalize()
        n = (R @ f.normal)
        if abs(n.dot(t)) < 0.7:
            continue
        hit = bt.find_nearest(inv @ p)
        if hit[0] is None:
            continue
        dist = ((body.matrix_world @ hit[0]) - p).length
        if dist <= PAD_TOL:
            tot_area += f.calc_area()
            gaps.append(round(dist, 3))
            faces += 1
    bm.free()
    out["resisting_faces"] = faces
    out["contact_area_mm2"] = round(tot_area, 2)
    out["max_gap_mm"] = max(gaps) if gaps else None
    jaw.matrix_world = Matrix(jaw["P_M0"])
    bpy.context.view_layer.update()
    return out


for a in (0, int(OPEN_DEG)):
    c = pad_contact(a)
    if c:
        rep["stops"]["%d_deg_axial_capture" % a] = c
        rep["stops"]["%d_deg_swing_stop" % a] = tangential_contact(a)

sweeps_ok = all(r["total_inter_mm3"] <= 0.01 for r in rep["sweep"] if 0 <= r["angle_deg"] <= OPEN_DEG)
bite_ok = all(r["total_inter_mm3"] > 2.0 for r in rep["sweep"] if r["angle_deg"] < 0 or r["angle_deg"] > OPEN_DEG)
gaps = [r["jaw_lower"]["min_gap_mm"] for r in rep["sweep"] if r["angle_deg"] >= 0 and r["jaw_lower"]["min_gap_mm"] is not None]
pads = [v for k, d in rep["stops"].items() if "axial_capture" in k for v in d.values()]
swst = [d for k, d in rep["stops"].items() if "swing_stop" in k]
pads_ok = bool(pads) and all(v["capture_area_mm2"] >= 8.0 for v in pads)
swst_ok = bool(swst) and all(v["contact_area_mm2"] >= 4.0 for v in swst)
rep["pass"] = {"no_interference_through_swing": sweeps_ok,
               "overtravel_bites_at_stops": bite_ok,
               "min_gap_mm_over_free_travel": (min(gaps) if gaps else None),
               "gap_rule_ge_0.25": (min(gaps) >= 0.25) if gaps else None,
               "axial_capture_ge_8mm2_per_side_at_stops": pads_ok,
               "swing_stop_contact_ge_4mm2_at_stops": swst_ok,
               "all": bool(sweeps_ok and bite_ok and pads_ok and swst_ok
                           and gaps and min(gaps) >= 0.25)}
if body:
    rep["parts"]["body_upper"] = {"tris": sum(len(p.vertices) - 2 for p in body.data.polygons), "bbox_world": wbb(body)}
if "jaw_lower" in objs:
    rep["parts"]["jaw_lower"] = {"tris": sum(len(p.vertices) - 2 for p in objs["jaw_lower"].data.polygons), "bbox_world": wbb(objs["jaw_lower"])}

with open(OUT, "w") as f:
    json.dump(rep, f, indent=1)
for _cand in ("/home/atom/dsh-work/design/chain-chomp-v2/mate-probe.json",):
    try:
        os.makedirs(os.path.dirname(_cand), exist_ok=True)
        with open(_cand, "w") as f:
            json.dump(rep, f, indent=1)
        print("MATE_PROBE_JSON " + _cand)
        break
    except Exception as _e:
        print("MATE_PROBE_JSON_SKIP " + _cand + " " + repr(_e))
print("MATE_PROBE " + json.dumps(rep["pass"]))
print("MATE_PROBE_SWEEP " + json.dumps([[r["angle_deg"], r["total_inter_mm3"], r["jaw_lower"]["min_gap_mm"]] for r in rep["sweep"]]))
print("MATE_PROBE_STOPS " + json.dumps(rep["stops"]))
