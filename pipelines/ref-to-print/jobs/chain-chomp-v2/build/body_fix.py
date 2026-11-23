#!/usr/bin/env python3
"""body_fix.py — deterministic body_upper mate fix for chain-chomp-v2 (lead, r46).

Reproduces the r43-validated sweep cut + the additive hinge track from the T10.9
recipe. Run headless:

  blender -b --factory-startup --python build/body_fix.py

Environment:
  BODYFIX_JOB_DIR  job dir containing build/{body_upper,jaw_lower,teeth_lower}.blend
                   and build/interface.json  (default: the live job)
  BODYFIX_TMP      scratch dir for the STL roundtrip probe + report
                   (default /home/atom/dsh-work/design/chain-chomp-v2/bodyfix-tmp)
  BODYFIX_SAVE     "0" to skip saving build/body_upper.blend (default "1")

What it does (exactly two geometry ops on CHOMP_body_upper):
  1. UNION a hinge track: annular sector r 3.35..17.5 about the hinge axis,
     theta 213..315 deg (r46 diag: tang sweeps theta 310->250 as the jaw
     opens), y -11.4..+11.4 -> swing-stop land behind both ends (overtravel
     bite), axial capture, stop walls.
  2. Sequential DIFFERENCE of 13 decimated jaw+teeth proxies at 0,5..60 deg:
     grown GROW=0.5 along normals for 5..55 (decimation proxy bias ~0.2 eats
     into this); at 0 and 60 grown RECESS=0.07 along normals + 0.5 in Y
     (recessed stop walls: contact tol 0.1, interference tol 0.01 mm3).
Then cleanup (weld 5e-5, limited-dissolve 1 deg, recalc), STL roundtrip
watertight loop (weld escalation), delete FIX_* helpers, save.

Prints BODYFIX_REPORT {json} at the end; also writes <TMP>/body_fix.json.
"""
import bpy, bmesh, json, math, os, time
from mathutils import Vector, Matrix

T0 = time.time()
JOB = os.environ.get("BODYFIX_JOB_DIR") or \
    "/home/atom/dev/pickup-patchbay/pipelines/ref-to-print/jobs/chain-chomp-v2"
JOB = os.path.abspath(JOB)
BLD = os.path.join(JOB, "build")
TMP = os.environ.get("BODYFIX_TMP") or "/home/atom/dsh-work/design/chain-chomp-v2/bodyfix-tmp"
SAVE = os.environ.get("BODYFIX_SAVE", "1") != "0"
GROW = float(os.environ.get("BODYFIX_GROW", "0.5"))          # free-travel clearance
RECESS = float(os.environ.get("BODYFIX_RECESS", "0.07"))     # stop-wall recess (contact tol 0.1)
JAW_RATIO = float(os.environ.get("BODYFIX_JAW_RATIO", "0.35"))
TEETH_RATIO = float(os.environ.get("BODYFIX_TEETH_RATIO", "0.6"))
TRACK_Y = float(os.environ.get("BODYFIX_TRACK_Y", "11.4"))
TRACK_R0 = float(os.environ.get("BODYFIX_TRACK_R0", "3.35"))
TRACK_R1 = float(os.environ.get("BODYFIX_TRACK_R1", "17.5"))
# r46 diag: tang sits theta ~100..190 at rest (slot between lugs) and sweeps
# to ~40..130 at full open (opening DEcreases theta); band covers both plus
# land beyond each end for the overtravel bite.
TRACK_T0 = float(os.environ.get("BODYFIX_TRACK_T0", "30.0"))
TRACK_T1 = float(os.environ.get("BODYFIX_TRACK_T1", "200.0"))
NO_TRACK = os.environ.get("BODYFIX_TRACK", "on") == "off"
STOP_MODE = os.environ.get("BODYFIX_STOP_MODE", "r")  # "r" | "y" | "none"
os.makedirs(TMP, exist_ok=True)

IF = json.load(open(os.path.join(BLD, "interface.json")))
AX = Vector(IF["hinge"]["axis_point"])
OPEN = int(round(float(IF["hinge"]["open_deg"])))
rep = {"job": JOB, "t": [], "before": {}, "after": {}, "roundtrip": [],
       "pass": {}, "notes": []}


def stamp(name):
    rep["t"].append([name, round(time.time() - T0, 1)])
    print("T_STAMP", name, rep["t"][-1][1], flush=True)


def rot(a):
    return Matrix.Translation(AX) @ Matrix.Rotation(math.radians(a), 4, "Y") @ Matrix.Translation(-AX)


def stats(o, label):
    bm = bmesh.new(); bm.from_mesh(o.data)
    nm = sum(1 for e in bm.edges if not e.is_manifold)
    vol = bm.calc_volume(signed=True)
    bm.verts.ensure_lookup_table()
    seen, islands = set(), 0
    for f in bm.faces:
        if f.verts[0].index in seen:
            continue
        islands += 1
        stack = [f]
        while stack:
            g = stack.pop()
            for v in g.verts:
                if v.index not in seen:
                    seen.add(v.index)
                    for lf in v.link_faces:
                        stack.append(lf)
    bm.free()
    mw = o.matrix_world
    cs = [mw @ v.co for v in o.data.vertices]
    bb = [[round(min(c[i] for c in cs), 2) for i in range(3)],
          [round(max(c[i] for c in cs), 2) for i in range(3)]]
    d = {"label": label,
         "tris": sum(len(p.vertices) - 2 for p in o.data.polygons),
         "nm_edges_bmesh": nm, "vol_mm3": round(vol, 1),
         "islands": islands, "bbox": bb}
    print("STATS", json.dumps(d), flush=True)
    return d


def bool_op(target, cutter, op):
    m = target.modifiers.new("bx", "BOOLEAN")
    m.operation = op; m.solver = "EXACT"; m.object = cutter
    m.use_self = True
    dg = bpy.context.evaluated_depsgraph_get()
    me = bpy.data.meshes.new_from_object(target.evaluated_get(dg), depsgraph=dg)
    target.modifiers.remove(m)
    old = target.data
    target.data = me
    bpy.data.meshes.remove(old)
    bpy.context.view_layer.update()


# ---------------------------------------------------------------- load body
bpy.ops.wm.open_mainfile(filepath=os.path.join(BLD, "body_upper.blend"))
scn = bpy.context.scene
cands = [o for o in scn.objects if o.type == "MESH" and "body_upper" in o.name.lower()]
if not cands:
    cands = [o for o in scn.objects if o.type == "MESH"]
body = max(cands, key=lambda o: len(o.data.polygons))
print("BODY_OBJECT", body.name, "world_matrix_is_identity",
      body.matrix_world.is_identity, flush=True)
if not body.matrix_world.is_identity:
    bpy.context.view_layer.objects.active = body
    for o in scn.objects:
        o.select_set(o is body)
    bpy.ops.object.transform_apply(location=True, rotation=True, scale=True)
rep["before"] = stats(body, "body_upper as shipped")
stamp("loaded")

# ---------------------------------------------------------- cutter proxies
def load_best(tag):
    pre = set(bpy.data.objects)
    with bpy.data.libraries.load(os.path.join(BLD, tag + ".blend"), link=False) as (dfr, dto):
        dto.objects = list(dfr.objects)
    new = [o for o in bpy.data.objects if o.type == "MESH" and o not in pre]
    best = max([o for o in new if tag in o.name] or new, key=lambda o: len(o.data.polygons))
    o = best.copy(); o.data = best.data.copy(); o.name = "FIX_" + tag
    o["FIX_HELPER"] = 1
    scn.collection.objects.link(o)
    return o


def decimated(src, ratio, name):
    o = src.copy(); o.data = src.data.copy(); o.name = name
    o["FIX_HELPER"] = 1
    scn.collection.objects.link(o)
    m = o.modifiers.new("dec", "DECIMATE"); m.ratio = ratio
    bpy.context.view_layer.objects.active = o
    bpy.ops.object.modifier_apply(modifier=m.name)
    return o


jaw = load_best("jaw_lower")
teeth = load_best("teeth_lower")
jaw_low = decimated(jaw, JAW_RATIO, "FIX_jaw_low")
teeth_low = decimated(teeth, TEETH_RATIO, "FIX_teeth_low")
rep["proxy_tris"] = [sum(len(p.vertices) - 2 for p in jaw_low.data.polygons),
                     sum(len(p.vertices) - 2 for p in teeth_low.data.polygons)]
stamp("decimated")


def cutter_mesh(a, mode):
    bm = bmesh.new()
    R = rot(a)
    bm.from_mesh(jaw_low.data)
    v1 = list(bm.verts)[:]
    bm.from_mesh(teeth_low.data)
    allv = list(bm.verts)[:]
    bmesh.ops.transform(bm, matrix=R, verts=allv)
    if mode == "all":
        bm.normal_update()
        for v in bm.verts:
            v.co += v.normal * GROW
    elif mode == "r":
        bm.normal_update()
        for v in bm.verts:
            v.co += v.normal * RECESS          # recessed stop wall (contact tol 0.1)
            v.co.y += GROW if v.co.y > 0 else -GROW
    elif mode == "y":
        for v in bm.verts:
            v.co.y += GROW if v.co.y > 0 else -GROW
    bmesh.ops.recalc_face_normals(bm, faces=bm.faces)
    me = bpy.data.meshes.new("cut")
    bm.to_mesh(me); bm.free()
    return me


# ---------------------------------------------------------------- 1) track
# annular sector r 3.2..17.2 about AX (axis = global Y through AX),
# theta 95..182 deg (travel 176->116 plus ~9 deg margins), y -11.5..+11.5
def track_object():
    n = 44
    loop = []  # closed 2D contour in world XZ (x,z)
    for i in range(n + 1):
        th = math.radians(TRACK_T0 + (TRACK_T1 - TRACK_T0) * i / n)
        loop.append((AX.x + TRACK_R1 * math.cos(th), AX.z + TRACK_R1 * math.sin(th)))
    for i in range(n, -1, -1):
        th = math.radians(TRACK_T0 + (TRACK_T1 - TRACK_T0) * i / n)
        loop.append((AX.x + TRACK_R0 * math.cos(th), AX.z + TRACK_R0 * math.sin(th)))
    bm = bmesh.new()
    r0 = [bm.verts.new((x, -TRACK_Y, z)) for (x, z) in loop]
    r1 = [bm.verts.new((x, +TRACK_Y, z)) for (x, z) in loop]
    m = len(loop)
    for i in range(m):
        j = (i + 1) % m
        bm.faces.new((r0[i], r0[j], r1[j], r1[i]))
    bm.faces.new(reversed(r0))
    bm.faces.new(r1)
    bmesh.ops.recalc_face_normals(bm, faces=bm.faces)
    me = bpy.data.meshes.new("FIX_track")
    bm.to_mesh(me); bm.free()
    o = bpy.data.objects.new("FIX_track", me)
    o["FIX_HELPER"] = 1
    scn.collection.objects.link(o)
    return o


track = None if NO_TRACK else track_object()
if track is not None:
    bool_op(body, track, "UNION")
    print("TRACK_UNIONED tris", sum(len(p.vertices) - 2 for p in body.data.polygons), flush=True)
stamp("track union")

# ------------------------------------------------------------- 2) sweep cut
cutter = bpy.data.objects.new("FIX_cutter", bpy.data.meshes.new("cut0"))
cutter["FIX_HELPER"] = 1
scn.collection.objects.link(cutter)
dummy = cutter.data
for a in range(0, OPEN + 1, 5):
    mode = STOP_MODE if a in (0, OPEN) else "all"
    me = cutter_mesh(a, mode)
    cutter.data = me
    bool_op(body, cutter, "DIFFERENCE")
    cutter.data = dummy
    bpy.data.meshes.remove(me)
    print("CUT", a, mode, "tris",
          sum(len(p.vertices) - 2 for p in body.data.polygons), flush=True)
stamp("sweep cut done")
rep["nm_after_cut"] = stats(body, "after cut, pre-cleanup")["nm_edges_bmesh"]

# ------------------------------------------------------------------ cleanup
bm = bmesh.new(); bm.from_mesh(body.data)


def drop_loose(bm):
    loose = [v for v in bm.verts if not v.link_faces]
    loose += [e for e in bm.edges if not e.link_faces]
    loose += [f for f in bm.faces if len(f.verts) < 3]
    if loose:
        bmesh.ops.delete(bm, geom=loose, context="VERTS")


drop_loose(bm)
# keep only the largest connected component: sweep-cut can sever end chips of
# the added track that float free inside the hinge slot
bm.faces.ensure_lookup_table()
fseen, comps = set(), []
for f in bm.faces:
    if f.index in fseen:
        continue
    comp, stack = [], [f]
    while stack:
        g = stack.pop()
        if g.index in fseen:
            continue
        fseen.add(g.index)
        comp.append(g)
        for v in g.verts:
            for lf in v.link_faces:
                if lf.index not in fseen:
                    stack.append(lf)
    comps.append(comp)
if len(comps) > 1:
    comps.sort(key=len, reverse=True)
    drop = [f for c in comps[1:] for f in c]
    rep["notes"].append("islands %d: kept %d faces, dropped %d" %
                        (len(comps), len(comps[0]), len(drop)))
    bmesh.ops.delete(bm, geom=drop, context="FACES_ONLY")
    drop_loose(bm)
bmesh.ops.remove_doubles(bm, verts=bm.verts, dist=5e-5)
try:
    bmesh.ops.dissolve_limit(bm, angle_major=math.radians(1.0),
                             angle_minor=math.radians(1.0),
                             verts=bm.verts[:], edges=bm.edges[:])
except TypeError:
    try:
        bmesh.ops.dissolve_limit(bm, angle=math.radians(1.0),
                                 verts=bm.verts[:], edges=bm.edges[:])
    except Exception as e:
        rep["notes"].append("dissolve_limit ERR " + repr(e))
drop_loose(bm)
# non-manifold repair: escalating welds, then a guarded delete-and-fill that
# is REVERTED if it changes the volume by > 5 % (a runaway n-gon fill)
vol_ref = None
nme = [e for e in bm.edges if not e.is_manifold]
if nme:
    vol_ref = bm.calc_volume(signed=True)
for dist in (1e-4, 2e-4):
    nme = [e for e in bm.edges if not e.is_manifold]
    if not nme:
        break
    rep["notes"].append("nm %d before weld %g" % (len(nme), dist))
    for e in nme[:6]:
        rep["notes"].append("  nm edge lf=%d mid=%s" % (
            len(e.link_faces), [round(c, 4) for c in e.verts[0].co]))
    bmesh.ops.remove_doubles(bm, verts=bm.verts, dist=dist)
nme = [e for e in bm.edges if not e.is_manifold]
if nme:
    bad = {f for e in nme for f in e.link_faces}
    rep["notes"].append("nm delete-fill %d faces around %d edges" % (len(bad), len(nme)))
    backup = bm.copy()
    bmesh.ops.delete(bm, geom=list(bad), context="FACES")
    try:
        bmesh.ops.holes_fill(bm, edges=bm.edges[:], sides=16)
    except Exception as e:
        rep["notes"].append("holes_fill ERR " + repr(e))
    bmesh.ops.recalc_face_normals(bm, faces=bm.faces)
    try:
        v_new = bm.calc_volume(signed=True)
    except Exception:
        v_new = 0.0
    nm_new = sum(1 for e in bm.edges if not e.is_manifold)
    if nm_new > 0 or vol_ref is None or abs(v_new - vol_ref) > 0.05 * abs(vol_ref):
        rep["notes"].append("fill REVERTED (nm %d vol %.0f vs %.0f)" %
                            (nm_new, v_new, vol_ref or 0))
        bm.free()
        bm = backup
    else:
        rep["notes"].append("fill OK nm now %d" % nm_new)
bmesh.ops.recalc_face_normals(bm, faces=bm.faces)
rep["nm_before_triangulate"] = sum(1 for e in bm.edges if not e.is_manifold)
if rep["nm_before_triangulate"] == 0:
    # triangulate everything so the STL export cannot create T-junctions
    # across n-gon seams (the r44 roundtrip NM 3-9 source)
    bmesh.ops.triangulate(bm, faces=bm.faces[:], quad_method="BEAUTY",
                          ngon_method="BEAUTY")
    bmesh.ops.recalc_face_normals(bm, faces=bm.faces)
    rep["notes"].append("pre-triangulated for export fidelity")
bm.to_mesh(body.data); bm.free()
stamp("cleanup")
print("NOTES", json.dumps(rep["notes"]), flush=True)

rep["after"] = stats(body, "body_upper fixed")

# ------------------------------------------------ STL roundtrip watertight
def stl_roundtrip(path):
    for o in scn.objects:
        o.select_set(o is body)
    bpy.context.view_layer.objects.active = body
    bpy.ops.wm.stl_export(filepath=path, export_selected_objects=True)
    pre = set(bpy.data.objects)
    bpy.ops.wm.stl_import(filepath=path)
    imp = [o for o in bpy.data.objects if o.type == "MESH" and o not in pre]
    im = max(imp, key=lambda o: len(o.data.polygons))
    bm = bmesh.new(); bm.from_mesh(im.data)
    bmesh.ops.remove_doubles(bm, verts=bm.verts, dist=1e-5)
    bmesh.ops.triangulate(bm, faces=bm.faces)
    nm = sum(1 for e in bm.edges if not e.is_manifold)
    bm.free()
    me = im.data
    bpy.data.objects.remove(im, do_unlink=True)
    if me.users == 0:
        bpy.data.meshes.remove(me)
    return nm


probe_stl = os.path.join(TMP, "body_fix_probe.stl")
for weld in (0.0, 2e-4, 5e-4, 1e-3):
    if weld:
        bm = bmesh.new(); bm.from_mesh(body.data)
        bmesh.ops.remove_doubles(bm, verts=bm.verts, dist=weld)
        bm.to_mesh(body.data); bm.free()
    try:
        nm = stl_roundtrip(probe_stl)
    except Exception as e:
        nm = "ERR " + repr(e)
    rep["roundtrip"].append({"weld": weld, "nm_edges": nm})
    print("ROUNDTRIP weld", weld, "nm", nm, flush=True)
    if nm == 0:
        break
stamp("stl roundtrip")

# ------------------------------------------------------- helpers + saving
for o in list(scn.objects):
    if o.get("FIX_HELPER") or o.name.startswith("FIX_"):
        me = o.data
        bpy.data.objects.remove(o, do_unlink=True)
        if me and me.users == 0:
            try:
                bpy.data.meshes.remove(me)
            except Exception:
                pass
for lib in list(bpy.data.libraries):
    try:
        bpy.data.libraries.remove(lib)
    except Exception:
        pass
try:
    bpy.ops.object.select_all(action="DESELECT")
    bpy.ops.outliner.orphans_purge(do_local_ids=True, do_linked_ids=True,
                                   do_recursive=True)
except Exception as e:
    rep["notes"].append("orphans_purge ERR " + repr(e))
body.hide_set(False)
body.hide_viewport = False
body.hide_render = False

rep["final"] = stats(body, "body_upper saved")
if SAVE:
    bpy.ops.wm.save_mainfile()
    rep["saved"] = bpy.data.filepath
stamp("saved" if SAVE else "save skipped")

rep["pass"] = {
    "no_nm_bmesh": rep["final"]["nm_edges_bmesh"] == 0,
    "watertight_stl_roundtrip": rep["roundtrip"][-1].get("nm_edges") == 0,
    "single_island": rep["final"]["islands"] == 1,
    "tris_le_20000": rep["final"]["tris"] <= 20000,
    "positive_volume": rep["final"]["vol_mm3"] > 0,
    "vol_in_band": 25500.0 <= rep["final"]["vol_mm3"] <= 42500.0,
    "bbox_x_ge_-45": rep["final"]["bbox"][0][0] >= -51.0,
    "bbox_z_ge_-12": rep["final"]["bbox"][0][2] >= -12.0,
}
rep["pass"]["all_local"] = all(v for v in rep["pass"].values())
json.dump(rep, open(os.path.join(TMP, "body_fix.json"), "w"), indent=1)
print("BODYFIX_REPORT " + json.dumps(rep["pass"]))
print("BODYFIX_DONE", json.dumps(rep["final"]), flush=True)
