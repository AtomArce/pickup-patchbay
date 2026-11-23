# Chain Chomp v2 — spec blockout v2 (align phase, spec-gate re-approval).
# Primitives at spec.md v2 sizes, coloured per part, pulled apart along the
# assembly direction. The tooth strips now show their true counts:
# 4 teeth on teeth_upper, 6 on teeth_lower (Atom ruling 2026-11-20).
# Renders to $RENDER_OUT (Cycles CPU). Re-runnable; builds from scratch.
import math
import os

import bpy
import bmesh
from mathutils import Matrix, Vector

MM = 0.001
OUT = os.environ.get(
    "RENDER_OUT", "/home/atom/dsh-work/design/chain-chomp-v2/spec-3.png"
)

scene = bpy.context.scene
scene.unit_settings.system = "METRIC"
scene.unit_settings.scale_length = 1.0

# fresh scene
for ob in list(bpy.data.objects):
    bpy.data.objects.remove(ob, do_unlink=True)
for coll_mesh in (bpy.data.meshes, bpy.data.materials):
    for block in list(coll_mesh):
        if block.users == 0:
            coll_mesh.remove(block)

# ---------- frame ----------
# +X forward, +Z up, +Y left. Origin at head centre.
A = Vector((-34.0, 0.0, 6.0)) * MM          # hinge axis point
N = Vector((-math.sin(math.radians(6.0)), 0.0, math.cos(math.radians(6.0))))
# N = unit normal of the closed mouth plane, pointing up into the dome


def material(name, colour, rough=0.45):
    mat = bpy.data.materials.new(name)
    mat.use_nodes = True
    bsdf = mat.node_tree.nodes.get("Principled BSDF")
    bsdf.inputs["Base Color"].default_value = (*colour, 1.0)
    bsdf.inputs["Roughness"].default_value = rough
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
    for p in me.polygons:
        p.use_smooth = len(me.polygons) > 30
    ob = bpy.data.objects.new(name, me)
    ob.data.materials.append(mat)
    return link(ob)


def signed_dist(co):
    return (co - A).dot(N)


def cut_sphere(name, keep_top, mat):
    """Ø96 head sphere split at the mouth plane. Self-correcting bisect."""
    for clear_inner, clear_outer in ((True, False), (False, True)):
        bm = bmesh.new()
        bmesh.ops.create_uvsphere(
            bm, u_segments=48, v_segments=24, radius=48.0 * MM
        )
        bmesh.ops.bisect_plane(
            bm,
            geom=bm.verts[:] + bm.edges[:] + bm.faces[:],
            plane_co=A,
            plane_no=N,
            clear_inner=clear_inner,
            clear_outer=clear_outer,
        )
        if len(bm.verts) == 0:
            bm.free()
            continue
        mean = sum(signed_dist(v.co) for v in bm.verts) / len(bm.verts)
        if (mean > 0) == keep_top:
            return from_bmesh(name, bm, mat)
        bm.free()
    raise RuntimeError("cut_sphere: bisect clear-side correction failed")


# ---------- parts (assembled positions; explode via object location) ----------
EXPLODE_Z_BODY = 55.0 * MM
EXPLODE_Z_JAW = 60.0 * MM

body_upper = cut_sphere("body_upper", True, MAT_BLACK)
body_upper.location = (0.0, 0.0, EXPLODE_Z_BODY)

jaw_lower = cut_sphere("jaw_lower", False, MAT_BLACK)
jaw_lower.location = (0.0, 0.0, -EXPLODE_Z_JAW)

# hinge pin: Ø6 x 30 shaft + Ø9 x 2 flange, axis local +Z -> world +Y
bm = bmesh.new()
bmesh.ops.create_cone(
    bm, cap_ends=True, segments=24, radius1=3.0 * MM, radius2=3.0 * MM,
    depth=30.0 * MM,
)
bmesh.ops.create_cone(
    bm, cap_ends=True, segments=24, radius1=4.5 * MM, radius2=4.5 * MM,
    depth=2.0 * MM, matrix=Matrix.Translation((0.0, 0.0, 16.0 * MM)),
)
hinge_pin = from_bmesh("hinge_pin", bm, MAT_BLACK)
hinge_pin.rotation_euler = (math.radians(-90.0), 0.0, 0.0)
hinge_pin.location = A + Vector((0.0, 72.0 * MM, EXPLODE_Z_BODY))


def tooth_strip(name, sx, sy, sz, cx, cz, rot_y_deg, tip_up, explode_z_mm,
                n_teeth, tip_h):
    """Base slab + n square-based pyramid teeth pointing local +Z."""
    bm = bmesh.new()
    # base slab: sx long (X), sy wide (Y), sz-thick, top at z=0
    bmesh.ops.create_cube(bm, size=1.0)
    for v in bm.verts:
        v.co.x *= sx * MM
        v.co.y *= sy * MM
        v.co.z *= sz * MM
        v.co.z -= 0.5 * sz * MM
    # teeth along X, tips up (local +Z), sitting on the slab top (z = 0)
    pitch = sx / n_teeth
    for i in range(n_teeth):
        xc = (-sx / 2.0 + pitch * (i + 0.5)) * MM
        h = tip_h * MM * (1.0 if i not in (0, n_teeth - 1) else 0.8)
        ret = bmesh.ops.create_cone(
            bm, cap_ends=True, segments=4,
            radius1=pitch * 0.42 * MM, radius2=0.001 * MM, depth=h,
        )
        for el in ret["verts"]:
            el.co.z += 0.5 * h
            el.co.x += xc
            el.co.y += 0.0
    ob = from_bmesh(name, bm, MAT_WHITE)
    rot = -rot_y_deg + (180.0 if not tip_up else 0.0)
    ob.rotation_euler = (0.0, math.radians(rot), 0.0)
    ob.location = (cx * MM, 0.0, (cz + explode_z_mm) * MM)
    return ob


# assembled centres from spec: upper strip sits on the mouth roof (tips down
# across P), lower strip in the jaw face (tips up across P). Exploded apart
# along the +-plane normal (~ +-Z). Spec v2: 4 teeth upper, 6 teeth lower.
# plane_z(x) = 6 + (x+34)*tan(6deg) mm
teeth_upper = tooth_strip("teeth_upper", 70.0, 30.0, 16.0,
                          25.0, 12.2 + 8.0, 6.0, False, 125.0,
                          n_teeth=4, tip_h=14.0)
teeth_lower = tooth_strip("teeth_lower", 66.0, 28.0, 14.0,
                          22.0, 11.9 - 7.0, 6.0, True, -140.0,
                          n_teeth=6, tip_h=12.0)


def eye(name, side):
    d = Vector((0.35, side * 0.72, 0.60)).normalized()
    bm = bmesh.new()
    bmesh.ops.create_uvsphere(bm, u_segments=24, v_segments=12, radius=1.0)
    for v in bm.verts:
        v.co.x *= 8.0 * MM   # 16 mm wide
        v.co.y *= 6.0 * MM   # 12 mm tall
        v.co.z *= 1.5 * MM   # 3 mm deep (dome)
    ob = from_bmesh(name, bm, MAT_WHITE)
    ob.rotation_mode = "QUATERNION"
    # face the exploded domes toward the camera so both read as eyes
    ob.rotation_quaternion = Vector((0.55, 0.50, 0.66)).normalized().to_track_quat("Z", "Y")
    ob.location = d * (49.4 * MM) + d * (80.0 * MM)  # exploded outward
    return ob


eye("eye_L", +1.0)
eye("eye_R", -1.0)

bpy.context.view_layer.update()

# ---------- camera / lights ----------
cam_data = bpy.data.cameras.new("Camera")
cam_data.lens = 50.0
cam = link(bpy.data.objects.new("Camera", cam_data))
dirv = Vector((0.80, 0.42, 0.34)).normalized()
cam.location = dirv * 0.78 + Vector((0.0, 0.0, 0.005))
cam.rotation_mode = "QUATERNION"
cam.rotation_quaternion = (-dirv).to_track_quat("-Z", "Y")
scene.camera = cam

sun_data = bpy.data.lights.new("Sun", "SUN")
sun_data.energy = 4.5
sun_data.angle = math.radians(1.0)
sun = link(bpy.data.objects.new("Sun", sun_data))
# light comes from front-right-above (same side as the camera) for hard relief
sun.rotation_mode = "QUATERNION"
sun.rotation_quaternion = Vector((0.55, 0.45, 0.70)).normalized().to_track_quat("Z", "Y")

world = scene.world or bpy.data.worlds.new("World")
scene.world = world
world.use_nodes = True
bg = world.node_tree.nodes.get("Background")
bg.inputs[0].default_value = (0.50, 0.52, 0.56, 1.0)
bg.inputs[1].default_value = 0.55

# ---------- render ----------
scene.render.engine = "CYCLES"
scene.cycles.device = "CPU"
scene.cycles.samples = 48
scene.render.resolution_x = 960
scene.render.resolution_y = 720
scene.render.resolution_percentage = 100
scene.render.image_settings.file_format = "PNG"
scene.render.filepath = OUT
os.makedirs(os.path.dirname(OUT), exist_ok=True)
bpy.ops.render.render(write_still=True)

# evidence printout
zs = []
for ob in scene.objects:
    if ob.type == "MESH":
        bb = [ob.matrix_world @ Vector(c) for c in ob.bound_box]
        zs.append((ob.name, tuple(round(c / MM, 1) for c in ob.matrix_world.translation)))
print("BLOCKOUT objects (name, loc mm):", zs)
print("BLOCKOUT render:", OUT, "exists:", os.path.exists(OUT))
