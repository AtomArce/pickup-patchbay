# Chain Chomp v2 — align blockout + camera-matched overlays (spec gate v3).
# Reads build/interface.json (design parameters) and cameras.json (one entry per
# ref, extra field "pose": "closed" | "open"), builds the blockout at the
# brief's scale (head Ø96), runs tools/refmatch.py for the closed and open
# poses, saves build/blockout.blend (assembled) and renders the exploded
# blockout to ~/dsh-work/design/chain-chomp-v2/spec-4.png.
# Prints the per-tooth table derived from the tooth_row parameters and writes
# it to build/tooth_table.json (T1.2.14: generated from the SAME interface.json
# tooth blocks every run — each entry carries az_deg, height_mm,
# height_frac_R, base_width_mm, tip_width_mm and best_view, where best_view
# comes from the row's own "best_view" key: teeth_upper heights were judged by
# eye on the f01-open artwork, teeth_lower was fitted on the tq-closed overlay;
# default tq-closed).
# Re-runnable from scratch; Blender may write only under /home/atom/dsh-work.
#
# Paths come from __file__, so any worktree of this repo runs as-is (the r6
# copy hardcoded a worktree root and broke the moment that tree went away).
#
# FAST LOOP (T1.2.7): camera nudging re-ran this script in full every time
# (all three overlays at ref resolution + the exploded Cycles frame), so each
# nudge took minutes and two camera-match tasks timed out at 2400 s. Args
# after the `--` separator now scope a run:
#
#   blender -b --factory-startup --python build/align_blockout.py -- \
#       --only s02-open[,f01-open] [--iter]
#
#   --only <name>[,<name>]  rerun refmatch for ONLY those cameras.json entries
#                           (by their "name"); writes overlay-<name>.png for
#                           them only and MERGES into the existing
#                           overlay/refmatch.json, keeping every other entry.
#   --iter                  iteration quality: composite each overlay at
#                           1/ITER_SCALE (≤1/3) of the ref resolution and skip
#                           the exploded Cycles render. The iteration overlay
#                           PNG and its refmatch.json entry are low-res;
#                           finish the match with a full run (no args).
#
# With no args the script reproduces the full output exactly: 3 overlays at
# full res, the exploded spec image, the merged 3-entry refmatch.json and
# blockout.blend saved.
#
# PROVEN (T1.2.10, 2026-11-21): the raw command above works as written when
# blender runs directly — but blender_run(kind=headless) DROPS `args` AND
# `env` (PPB-B05; probed: argv stops after --python <script>), so a scoped run
# through the queue must use the inline-script channel like blend_export
# (card chomp-blender-gui-v2 step 5), which is what this job proved with:
#   script="import sys, runpy\nsys.argv=[sys.argv[0],'--','--only',
#     'tq-closed','--iter']\nrunpy.run_path('<W>/.../align_blockout.py',
#     run_name='__main__')"
# Measured: --iter run 1.56 s total wall (job log), 387x391 overlay,
# iou 0.9581 vs 0.9623 at full res; a full no-arg run is 4.8 s (3 overlays,
# exploded frame, blend saved) — both far under the 3-minute loop budget, so
# no extra timing/quality knobs were added.
#
# FRAME: 1 Blender unit = 1 mm (scene scale_length 0.001, MILLIMETERS).
#   tools/tooth_row.py and tools/refmatch.py both speak mm and
#   checks/blender_part_check.py wants exactly this. The r6 script built the
#   ball/jaw/eyes at 0.001 BU while tooth_row handed back an mm-sized row, so
#   (a) the ball, jaw, eyes and pin projected to sub-pixel dots and every
#   overlay drew only the tooth zigzags (parts_px null, silhouette_iou ~0.05),
#   and (b) the exploded render, framed on the 0.001-scale ball, lost the
#   1000x-too-big tooth strips off-screen. Same units everywhere fixes both.
#   Two more silent faults the lead review smelled right, confirmed by probing:
#   the half-spheres were capped with triangle_fill, which left an OPEN shell
#   (1056 open edges) so the EXACT interlock cut returned the part untouched,
#   and the exploded camera was framed on stale bounding boxes, clipping the
#   stack. Now: holes_fill caps + a boolean no-op guard + view_layer.update()
#   before framing.
import argparse
import json
import math
import os
import runpy
import sys

import bpy
import bmesh
import numpy as np
from mathutils import Matrix, Vector

MM = 1.0                     # geometry numbers are mm; 1 BU = 1 mm
BU_IS_MM = 0.001             # scene scale_length: display mm, keep mm coordinates

HERE = os.path.dirname(os.path.abspath(__file__))     # .../jobs/<job>/build
JOB = os.path.dirname(HERE)                            # .../jobs/<job>
PIPE = os.path.dirname(os.path.dirname(JOB))           # .../pipelines/ref-to-print
W = os.path.dirname(os.path.dirname(PIPE))             # worktree root
TOOLS = os.path.join(PIPE, "tools")
LIVE = "/home/atom/dev/pickup-patchbay/pipelines/ref-to-print/jobs/chain-chomp-v2"
OVER = "/home/atom/dsh-work/design/chain-chomp-v2/overlay"
GATE_IMG = "/home/atom/dsh-work/design/chain-chomp-v2/spec-4.png"
PART_KEYS = ("body_upper", "jaw_lower", "teeth_upper", "teeth_lower")
ITER_SCALE = 3               # --iter renders overlays at 1/ITER_SCALE of the ref

# Open-pose swing sign about the hinge axis (axis_dir (0,1,0), hinge at x=-30).
# T1.2.7 rendered the s02-open overlay at --iter with both signs and picked the
# one whose jaw wedge sits at the LOWER LEFT of the ball, over the photo's open
# jaw (lead review 2026-11-21). CC_OPEN_SIGN=±1 overrides for A/B checks only.
OPEN_SIGN = float(os.environ.get("CC_OPEN_SIGN", "1"))
OPEN_REASON = ""  # replaced below once the sign is verified


def src(*rel):
    """Read shared job state: this worktree's copy first, else the live (read-only) one."""
    for root in (JOB, LIVE):
        p = os.path.join(root, *rel)
        if os.path.isfile(p):
            return p
    raise SystemExit("align_blockout: missing input " + "/".join(rel))


# ---------- CLI (args after the `--` separator, blender-style) ----------
def parse_args():
    """Parse OUR args after the `--` separator (blender -b --python this.py --
    --only x --iter). Without a `--` separator there are no args of ours —
    sys.argv then still holds Blender's own flags (--factory-startup, --python),
    which must never reach our parser, and a full run is the default."""
    argv = sys.argv[1:]
    argv = argv[argv.index("--") + 1:] if "--" in argv else []
    p = argparse.ArgumentParser(prog="align_blockout", add_help=False)
    p.add_argument("--only", default=None,
                   help="comma-separated cameras.json entry names to rerun")
    p.add_argument("--iter", action="store_true",
                   help="iteration quality: overlays at <=1/3 ref res, no exploded render")
    a = p.parse_args(argv)
    names = [s.strip() for s in (a.only or "").split(",") if s.strip()]
    return names, bool(a.iter)


ONLY, ITERATE = parse_args()

IF_PATH = src("build", "interface.json")
IF = json.loads(open(IF_PATH).read())
CAMAS = json.loads(open(src("cameras.json")).read())
BLEND = os.path.join(JOB, "build", "blockout.blend")
os.makedirs(os.path.dirname(BLEND), exist_ok=True)
os.makedirs(OVER, exist_ok=True)

ALL_NAMES = [c.get("name") or os.path.splitext(os.path.basename(c["ref"]))[0] for c in CAMAS]
if ONLY:
    unknown = [n for n in ONLY if n not in ALL_NAMES]
    if unknown:
        raise SystemExit(f"align_blockout: --only name(s) {unknown} not in cameras.json "
                         f"(known: {', '.join(ALL_NAMES)})")

scene = bpy.context.scene
scene.unit_settings.system = "METRIC"
scene.unit_settings.scale_length = BU_IS_MM
scene.unit_settings.length_unit = "MILLIMETERS"
for ob in list(bpy.data.objects):
    bpy.data.objects.remove(ob, do_unlink=True)

ns = runpy.run_path(TOOLS + "/tooth_row.py")  # build(), layout()


def material(name, colour, rough=0.45):
    mat = bpy.data.materials.new(name)
    mat.use_nodes = True
    b = mat.node_tree.nodes.get("Principled BSDF")
    b.inputs["Base Color"].default_value = (*colour, 1.0)
    b.inputs["Roughness"].default_value = rough
    return mat


MAT_BLACK = material("black", (0.025, 0.025, 0.028), 0.4)
MAT_WHITE = material("white", (0.85, 0.85, 0.83), 0.35)


def link(ob):
    scene.collection.objects.link(ob)
    return ob


def from_bmesh(name, bm, mat):
    me = bpy.data.meshes.new(name)
    bm.to_mesh(me)
    bm.free()
    for p in me.polygons:      # smooth the dome, keep the flat mouth face crisp
        p.use_smooth = len(me.polygons) > 30 and abs(p.normal.z) < 0.99
    ob = bpy.data.objects.new(name, me)
    ob.data.materials.append(mat)
    return link(ob)


def sphere_part(name, keep_above, z_cut, mat):
    """Half the head sphere, **sealed** flat at z_cut.

    The cap must close the solid: an open shell makes an EXACT boolean quietly
    return the target untouched (measured: triangle_fill left 1056 open edges and
    the interlock cut did nothing), holes_fill(sides=…) gives the n-gon cap.
    """
    for clear_in, clear_out in ((True, False), (False, True)):
        bm = bmesh.new()
        bmesh.ops.create_uvsphere(bm, u_segments=48, v_segments=24,
                                  radius=IF["head"]["radius_mm"] * MM)
        bmesh.ops.bisect_plane(bm, geom=bm.verts[:] + bm.edges[:] + bm.faces[:],
                               plane_co=(0, 0, z_cut * MM), plane_no=(0, 0, 1),
                               clear_inner=clear_in, clear_outer=clear_out)
        if len(bm.verts) == 0:
            bm.free()
            continue
        bmesh.ops.holes_fill(bm, edges=bm.edges[:], sides=96)
        bmesh.ops.recalc_face_normals(bm, faces=bm.faces[:])
        mean = sum(v.co.z for v in bm.verts) / len(bm.verts)
        if (mean > z_cut * MM) == keep_above:
            open_edges = len([e for e in bm.edges if len(e.link_faces) != 2])
            if open_edges:
                bm.free()
                raise RuntimeError(f"sphere_part({name}): cap left {open_edges} open edges")
            return from_bmesh(name, bm, mat)
        bm.free()
    raise RuntimeError("sphere_part failed")


def bool_diff(target, cutter, label=""):
    """EXACT difference with two guards: never empty, never silently a no-op."""
    before = (len(target.data.vertices), len(target.data.polygons))
    mod = target.modifiers.new("d", "BOOLEAN")
    mod.operation, mod.solver, mod.object = "DIFFERENCE", "EXACT", cutter
    dg = bpy.context.evaluated_depsgraph_get()
    dg.update()                       # the modifier is only in the depsgraph after an update
    me = bpy.data.meshes.new_from_object(target.evaluated_get(dg))
    target.modifiers.remove(mod)
    if len(me.vertices) < 4:
        try:
            me.user_clear()
            bpy.data.meshes.remove(me)
        except ReferenceError:
            pass
        print(f"WARN bool_diff({label}): empty result, kept the uncut {target.name} "
              f"({before[0]} verts)")
        return
    if (len(me.vertices), len(me.polygons)) == before:
        print(f"WARN bool_diff({label}): no change ({before[0]} verts) — cutter misses the "
              f"part or the part is not a sealed solid")
    old, target.data = target.data, me
    bpy.data.meshes.remove(old)
    print(f"bool_diff({label}): {target.name} {before[0]}v/{before[1]}f -> "
          f"{len(me.vertices)}v/{len(me.polygons)}f")


def diag(tag):
    lines = []
    for ob in sorted(bpy.context.scene.objects, key=lambda o: o.name):
        if ob.type != "MESH":
            continue
        bb = [ob.matrix_world @ Vector(c) for c in ob.bound_box]
        lo = [min(p[i] for p in bb) for i in range(3)]
        hi = [max(p[i] for p in bb) for i in range(3)]
        lines.append(f"{ob.name}: verts={len(ob.data.vertices)} "
                     f"bbox=[{lo[0]:.1f},{lo[1]:.1f},{lo[2]:.1f}].."
                     f"[{hi[0]:.1f},{hi[1]:.1f},{hi[2]:.1f}] mm")
    print(f"DIAG {tag}\n  " + "\n  ".join(lines))


# ---------- assembled scene ----------
slot_lo, slot_hi = IF["head"]["mouth_slot_z_mm"]
body_upper = sphere_part("body_upper", True, slot_hi, MAT_BLACK)
jaw_lower = sphere_part("jaw_lower", False, slot_lo, MAT_BLACK)

row_up = ns["build"](IF["teeth_upper"])
row_lo = ns["build"](IF["teeth_lower"])
for ob in (row_up, row_lo):
    ob.data.materials.append(MAT_WHITE)

bool_diff(jaw_lower, row_up, "jaw vs teeth_upper")   # interlock grooves (closed pose)
bool_diff(body_upper, row_lo, "body vs teeth_lower")

eye_objs = []
el, az = math.radians(IF["eye"]["elevation_deg"]), math.radians(IF["eye"]["azimuth_deg"])
for side in (+1.0, -1.0):
    d = Vector((math.cos(el) * math.cos(az),
                side * math.cos(el) * math.sin(az), math.sin(el))).normalized()
    bm = bmesh.new()
    bmesh.ops.create_uvsphere(bm, u_segments=24, v_segments=12, radius=1.0)
    for v in bm.verts:
        v.co.x *= IF["eye"]["oval_mm"][0] / 2.0 * MM
        v.co.y *= IF["eye"]["oval_mm"][1] / 2.0 * MM
        v.co.z *= IF["eye"]["dome_mm"] * MM
    ob = from_bmesh(f"eye_{'L' if side > 0 else 'R'}", bm, MAT_WHITE)
    ob.rotation_mode = "QUATERNION"
    ob.rotation_quaternion = d.to_track_quat("Z", "Y")
    ob.location = d * ((IF["head"]["radius_mm"] - 0.5) * MM)
    eye_objs.append(ob)

# hinge_pin (not visible in refs; present so the blend is complete)
bm = bmesh.new()
bmesh.ops.create_cone(bm, cap_ends=True, segments=24, radius1=3.0 * MM,
                      radius2=3.0 * MM, depth=30.0 * MM)
pin = from_bmesh("hinge_pin", bm, MAT_BLACK)
pin.rotation_euler = (math.radians(-90.0), 0, 0)
Ah = Vector(IF["hinge"]["axis_point"]) * MM
pin.location = Ah + Vector((0, 26.0 * MM, 0))

scene.render.engine = "CYCLES"
scene.cycles.device = "CPU"
diag("assembled")


# ---------- iteration-quality refs (--iter) ----------
_ITER_REFS = {}


def iter_ref(path, s=ITER_SCALE):
    """Downsampled copy of a ref image so refmatch composites at <=1/3 res.

    Returns (png_path, sx, sy) — sx/sy scale full-res pixel coords (head
    center_px / radius_px) into the small image. Cached under OVER/.iter/.
    """
    if path in _ITER_REFS:
        return _ITER_REFS[path]
    stem = os.path.splitext(os.path.basename(path))[0]
    out = os.path.join(OVER, ".iter", f"ref-{stem}-{s}x.png")
    img = bpy.data.images.load(path)
    w, h = img.size
    w2, h2 = max(1, w // s), max(1, h // s)
    if os.path.isfile(out):
        it = bpy.data.images.load(out)
        ok = (it.size == (w2, h2))
        bpy.data.images.remove(it)
        if ok:
            bpy.data.images.remove(img)
            _ITER_REFS[path] = (out, w2 / w, h2 / h)
            return _ITER_REFS[path]
    px = np.empty(w * h * 4, dtype=np.float32)
    img.pixels.foreach_get(px)
    arr = px.reshape(h, w, 4)[::-1]                  # row 0 = top
    small = arr[:h2 * s, :w2 * s, :].reshape(h2, s, w2, s, 4).mean(axis=(1, 3))
    bpy.data.images.remove(img)
    os.makedirs(os.path.dirname(out), exist_ok=True)
    out_img = bpy.data.images.new(f"iter_ref_{stem}_{s}x", w2, h2, alpha=True)
    out_img.pixels.foreach_set(small[::-1].astype(np.float32).ravel())
    out_img.filepath_raw = out
    out_img.file_format = "PNG"
    out_img.save()
    bpy.data.images.remove(out_img)
    _ITER_REFS[path] = (out, w2 / w, h2 / h)
    return _ITER_REFS[path]


def run_refmatch(pose, cams_pose, iterate):
    """Overlay the given cameras.json entries of this pose; return report entries.

    iterate=True routes refmatch at <=1/3-ref-resolution copies of the refs
    (cams-<pose>-iter.json, head px scaled the same way, 1-px outlines).
    """
    if not cams_pose:
        return []
    if iterate:
        cams_use = []
        for c in cams_pose:
            c = dict(c)
            p, sx, sy = iter_ref(c["ref"])
            c["ref"] = p
            head = c.get("head", "auto")
            if head != "auto":
                cx, cy = head["center_px"]
                c["head"] = {"center_px": [cx * sx, cy * sy],
                             "radius_px": head["radius_px"] * sx}
            cams_use.append(c)
        path = os.path.join(OVER, f"cams-{pose}-iter.json")
        extra = ["--line", "1"]
    else:
        cams_use, path, extra = cams_pose, os.path.join(OVER, f"cams-{pose}.json"), []
    open(path, "w").write(json.dumps(cams_use, indent=1))
    saved = sys.argv
    sys.argv = [sys.argv[0], "--", "--cameras", path, "--out", OVER] + extra
    try:
        runpy.run_path(TOOLS + "/refmatch.py", run_name="__main__")
    finally:
        sys.argv = saved
    report = json.loads(open(os.path.join(OVER, "refmatch.json")).read())
    for e in report:
        e["pose"] = pose
        if iterate:
            e["iter"] = True
    return report


def name_of(entry):
    stem = os.path.splitext(os.path.basename(entry["overlay"]))[0]
    return stem.replace("overlay-", "", 1)


def load_existing_report():
    p = os.path.join(OVER, "refmatch.json")
    try:
        prev = json.loads(open(p).read())
        return prev if isinstance(prev, list) else []
    except (OSError, ValueError):
        return []


# save first: refmatch only keeps the scene meshes when a .blend is loaded
bpy.ops.wm.save_as_mainfile(filepath=BLEND)

# 1) overlay each pose **while the model is in that pose**. Full run: every
#    ref of every pose, then merge the per-pose reports into ONE refmatch.json
#    (refmatch overwrites it on every run, so the old code kept only the last
#    pose). --only: just the selected entries, MERGED into the existing
#    refmatch.json (other entries kept, replaced entries keep their place).
#    The PNGs never clash: every ref has its own "name" in cameras.json.
sel = CAMAS if not ONLY else [c for c in CAMAS
                              if (c.get("name") or
                                  os.path.splitext(os.path.basename(c["ref"]))[0]) in ONLY]
prev_report = load_existing_report() if ONLY else []
cams_closed = [c for c in sel if c.get("pose", "closed") == "closed"]
cams_open = [c for c in sel if c.get("pose", "closed") == "open"]

entries = run_refmatch("closed", cams_closed, ITERATE)

# 1b) open pose: swing the jaw and the lower row round the hinge axis
OPEN = IF["hinge"]["open_deg"]
rot_open = (Matrix.Translation(Ah)
            @ Matrix.Rotation(math.radians(OPEN_SIGN * OPEN), 4, "Y")
            @ Matrix.Translation(-Ah))
base_mw = {ob.name: ob.matrix_world.copy() for ob in (jaw_lower, row_lo)}
if cams_open:
    for ob in (jaw_lower, row_lo):
        ob.matrix_world = rot_open @ ob.matrix_world
    diag("open pose")
    entries += run_refmatch("open", cams_open, ITERATE)
    for ob in (jaw_lower, row_lo):
        ob.matrix_world = base_mw[ob.name]
    bpy.context.view_layer.update()

by_name = {}
for e in entries:
    by_name[name_of(e)] = e
if ONLY:
    merged = list(prev_report)                       # keep other entries, in place
    pos = {name_of(e): i for i, e in enumerate(merged)}
    for e in entries:
        k = name_of(e)
        if k in pos:
            merged[pos[k]] = e
        else:
            merged.append(e)
            pos[k] = len(merged) - 1
else:
    merged = [by_name[c["name"]] for c in CAMAS if c.get("name") in by_name]
    merged += [e for k, e in by_name.items() if k not in {c.get("name") for c in CAMAS}]
open(os.path.join(OVER, "refmatch.json"), "w").write(json.dumps(merged, indent=1))

print(f"OPEN_SIGN {OPEN_SIGN:+.0f}: {OPEN_REASON}")
missing = [f"{name_of(e)}/{k}" for e in entries for k in PART_KEYS
           if not (e.get("parts_px") or {}).get(k)]
missing_names = [n for n in ([c.get("name") for c in sel] if ONLY else ALL_NAMES)
                 if n not in {name_of(e) for e in merged}]
print("REFMATCH_MERGED " + json.dumps(
    [{"name": os.path.basename(e["overlay"]), "pose": e.get("pose"),
      "iter": bool(e.get("iter")),
      "iou": e.get("silhouette_iou"),
      "parts": {k: bool((e.get("parts_px") or {}).get(k)) for k in PART_KEYS}}
     for e in merged]))
if missing_names or (missing and not ITERATE):
    raise SystemExit("align_blockout: overlay check failed (missing "
                     + ", ".join(missing_names + missing) + ")")
if missing and ITERATE:
    print("WARN --iter: part bbox empty at low res for " + ", ".join(missing)
          + " (rerun without --iter to confirm)")

# 2) save assembled blockout (workers and later runs continue from this);
#    drop the overlay/iter-ref images refmatch created so they are not
#    referenced by the blend
for img in list(bpy.data.images):
    if img.name.startswith("overlay-") or img.name.startswith("iter_ref_"):
        bpy.data.images.remove(img)
bpy.ops.wm.save_as_mainfile(filepath=BLEND)

if ITERATE:
    print("ALIGN_BLOCKOUT done (--iter): overlays at <=1/3 ref res in", OVER,
          "| exploded render skipped | blend:", os.path.exists(BLEND),
          "| rerun without --iter to finish")
else:
    # 3) exploded render for the spec gate
    EXP = {"body_upper": (0, 0, 45), "teeth_upper": (0, 0, 95),
           "jaw_lower": (0, 0, -55), "teeth_lower": (0, 0, -105)}
    for name, (ex, ey, ez) in EXP.items():
        bpy.data.objects[name].location += Vector((ex, ey, ez)) * MM
    pin.location += Vector((0, 65, 0)) * MM
    for ob in eye_objs:
        ob.location += ob.location.normalized() * 45 * MM
    diag("exploded")

    cam_data = bpy.data.cameras.new("Camera")
    cam_data.lens = 50
    cam = link(bpy.data.objects.new("Camera", cam_data))
    dirv = Vector((0.80, 0.45, 0.30)).normalized()
    cam.rotation_mode = "QUATERNION"
    sun_data = bpy.data.lights.new("Sun", "SUN")
    sun_data.energy = 4.5
    sun = link(bpy.data.objects.new("Sun", sun_data))
    sun.rotation_mode = "QUATERNION"
    sun.rotation_quaternion = Vector((0.55, 0.45, 0.70)).normalized().to_track_quat("Z", "Y")
    world = scene.world or bpy.data.worlds.new("World")
    scene.world = world
    world.use_nodes = True
    bg = world.node_tree.nodes.get("Background")
    bg.inputs[0].default_value = (0.50, 0.52, 0.56, 1.0)
    bg.inputs[1].default_value = 0.55

    scene.cycles.samples = 48
    scene.render.resolution_x = 960
    scene.render.resolution_y = 720
    scene.render.image_settings.file_format = "PNG"
    scene.render.filepath = GATE_IMG

    def fit_cam(pad=1.12):
        """Frame the whole exploded stack (bounding sphere of the visible meshes)."""
        bpy.context.view_layer.update()   # bound_box/matrix_world are stale right after moving objects
        cd = cam.data
        r = scene.render
        tan_h = (cd.sensor_width / 2.0) / cd.lens
        tan_v = tan_h * (r.resolution_y / r.resolution_x)   # sensor fit AUTO, landscape
        tan_min = min(tan_h, tan_v)
        sin_min = tan_min / math.sqrt(1.0 + tan_min * tan_min)
        pts = [ob.matrix_world @ Vector(c) for ob in scene.objects
               if ob.type == "MESH" and not ob.hide_get() for c in ob.bound_box]
        centre = sum(pts, Vector()) / max(1, len(pts))
        rad = max((p - centre).length for p in pts)
        dist = rad / sin_min * pad
        cam.location = centre + dirv * dist
        cam.rotation_quaternion = (centre - cam.location).to_track_quat("-Z", "Y")
        cd.clip_start = max(1.0, dist / 100.0)
        cd.clip_end = dist * 20.0
        scene.camera = cam
        print(f"FIT centre=({centre.x:.1f},{centre.y:.1f},{centre.z:.1f}) "
              f"radius={rad:.1f} dist={dist:.1f} mm")

    fit_cam()
    bpy.ops.render.render(write_still=True)

# 4) per-tooth table from the same parameters the blockout used — written to
#    build/tooth_table.json next to the interface.json it was derived from (and
#    next to this script), so the table can never drift from the approved
#    numbers. best_view: which witness the row's numbers were fitted on.
R = IF["head"]["radius_mm"]
table = []
for key in ("teeth_upper", "teeth_lower"):
    p = IF[key]
    for i, t in enumerate(ns["layout"](p)):
        table.append({"row": key, "tooth": i + 1, "az_deg": round(t["az"], 1),
                      "height_mm": round(t["height"], 1),
                      "height_frac_R": round(t["height"] / R, 3),
                      "base_width_mm": round(t["base"], 1),
                      "tip_width_mm": round(t["tip"], 1),
                      "best_view": p.get("best_view", "tq-closed")})
print("TOOTH_TABLE " + json.dumps(table))
for _p in dict.fromkeys((os.path.join(HERE, "tooth_table.json"),
                         os.path.join(os.path.dirname(IF_PATH), "tooth_table.json"))):
    try:
        open(_p, "w").write(json.dumps(table, indent=1))
        print("TOOTH_TABLE written:", _p)
    except OSError as _e:
        print("WARN tooth_table write failed:", _p, _e)
if not ITERATE:
    print("ALIGN_BLOCKOUT done: overlays in", OVER, "| gate img:",
          os.path.exists(GATE_IMG), "| blend:", os.path.exists(BLEND))
