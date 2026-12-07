"""Lane B: the two stand-in Bowsette horns with their nominal male dovetail keys.

Builds parts/horn_r.stl and parts/horn_l.stl (plus form/*.obj, build/*.blend and
reports/lane_horn.json), in the seated, assembled position on the sleeve's pads.

Command (cwd = the job dir):
    /Applications/Blender.app/Contents/MacOS/Blender -b --factory-startup --python build/horn.py -- \
        [--params FILE] [--job-dir DIR] [--set Band_Rise=95 ...]

How it is built (pad-local frame of geom.py: x = arc tangent, y = world Y, z = outward normal):
1. Key: one prism, section = male dovetail (geom.male_profile) + the plate box on top of it
   (x +-plate_half_x, z plate_z0..plate_z1), run in y from key_front to key_back. Nominal size;
   the clearance lives only in the female slot. The dimple sphere (bmesh UV sphere 32x16, a pole
   exactly at +z) is subtracted with an EXACT boolean. Nothing below the plate is remeshed.
2. Horn body: a swept, tapered superellipse tube along a spine that starts at the plate top centre
   going +z, turns back towards +y by Horn_Curl_Deg (turn grows as u^1.6 so the base stays upright
   and the curl tightens towards the tip) and leans out towards +x by Horn_Splay_Deg (blended in,
   so the root ring stays level). Root ring = plate footprint (+0.25 mm), with one extra ring 1 mm
   down inside the plate, inset 0.8 mm, so the horn wall crosses the plate's side faces at an angle
   instead of lying on them. Section shrinks as (1-u)^Horn_Taper to a Horn_Tip_D circle, squares
   off to a circle (superellipse n 4 -> 2), carries faint growth ridges, and ends in a hemisphere.
   Voxel remesh (Horn_Voxel), then EXACT union with the key.
3. horn_r = local mesh mapped by geom.pad_frame(p, "R"); horn_l = bpyutil.mirror_x of it.
   print_up = pad normal (x negated for L): key bottom on the bed.

Problems hit and fixes: none blocking. The root ring is deliberately not the exact plate outline:
if the horn's root wall coincided with the plate's side faces, the voxel-remeshed surface would
weave in and out of them and the EXACT union would leave slivers, so the wall is flared from 0.8 mm
inside to 0.25 mm outside the plate across its top 1 mm.
"""

import math
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import bmesh  # noqa: E402
import bpy  # noqa: E402
from mathutils import Matrix  # noqa: E402

import bpyutil  # noqa: E402
import geom  # noqa: E402

RING_N = 72          # points per ring
ROOT_OUTSET = 0.25   # root ring grows this far past the plate outline (mm)
ROOT_INSET = 0.8     # ring 1 mm down, inside the plate, is inset this far (mm)
ROOT_SINK = 1.0      # how far the horn reaches down into the plate (mm)
CURL_POW = 1.6       # turn angle = curl * u^CURL_POW
RIDGES = 7           # faint growth ridges along the horn
RIDGE_AMP = 0.035    # ridge depth as a fraction of the local section size


def rot(theta, phi):
    """Section frame: first turn back (z towards +y) by theta, then lean out (z towards +x) by phi."""
    ct, st, cp, sp = math.cos(theta), math.sin(theta), math.cos(phi), math.sin(phi)
    rx = [[1, 0, 0], [0, ct, st], [0, -st, ct]]   # maps z to (0, st, ct)
    ry = [[cp, 0, sp], [0, 1, 0], [-sp, 0, cp]]   # maps z to (sp, 0, cp)
    return [[sum(ry[i][k] * rx[k][j] for k in range(3)) for j in range(3)] for i in range(3)]


def col(m, j):
    return (m[0][j], m[1][j], m[2][j])


def superellipse(a, b, n, k, N):
    ang = 2 * math.pi * k / N
    c, s = math.cos(ang), math.sin(ang)
    e = 2.0 / n
    return (a * math.copysign(abs(c) ** e, c), b * math.copysign(abs(s) ** e, s))


def yawed(R, gamma):
    """Rz(gamma) . R . Rz(-gamma): the same bend, turned about the plug axis (identity stays identity)."""
    c, s = math.cos(gamma), math.sin(gamma)
    rz = [[c, -s, 0], [s, c, 0], [0, 0, 1]]
    rzi = [[c, s, 0], [-s, c, 0], [0, 0, 1]]
    m = [[sum(rz[i][k] * R[k][j] for k in range(3)) for j in range(3)] for i in range(3)]
    return [[sum(m[i][k] * rzi[k][j] for k in range(3)) for j in range(3)] for i in range(3)]


def horn_body(p, D, root=None):
    """Closed bmesh tube, local frame. Returns the bmesh. `root` (style 2) overrides the root ring:
    {"ax", "ay", "yc", "z", "n", "outset", "inset"}; the bend is then turned by Horn_Yaw_Deg."""
    L = p["Horn_Height"]
    curl = math.radians(p["Horn_Curl_Deg"])
    splay = math.radians(p["Horn_Splay_Deg"])
    tip_r = p["Horn_Tip_D"] / 2.0
    nseg = max(8, int(p["Horn_Segments"]))
    if root is None:
        ax0 = D["plate_half_x"] + ROOT_OUTSET
        ay0 = D["key_len"] / 2.0 + ROOT_OUTSET
        yc = (D["key_front"] + D["key_back"]) / 2.0
        z1 = D["plate_z1"]
        n_root, outset, inset, gamma = 4.0, ROOT_OUTSET, ROOT_INSET, 0.0
    else:
        ax0, ay0, yc, z1 = root["ax"], root["ay"], root["yc"], root["z"]
        n_root, outset, inset = root["n"], root["outset"], root["inset"]
        gamma = math.radians(p.get("Horn_Yaw_Deg", 0.0))

    def angles(u):
        return curl * u ** CURL_POW, splay * (1 - (1 - u) ** 2)

    def frame(u):
        return yawed(rot(*angles(u)), gamma)

    # integrate the spine (midpoint rule on a fine grid)
    fine = 2000
    pos = [(0.0, yc, z1)]
    for i in range(fine):
        t = col(frame((i + 0.5) / fine), 2)
        ds = L / fine
        q = pos[-1]
        pos.append((q[0] + t[0] * ds, q[1] + t[1] * ds, q[2] + t[2] * ds))

    def spine(u):
        f = u * fine
        i = min(int(f), fine - 1)
        w = f - i
        return tuple(pos[i][c] * (1 - w) + pos[i + 1][c] * w for c in range(3))

    bm = bmesh.new()
    rings = []

    def add_ring(centre, R, a, b, n, ridge=0.0):
        ex, ey = col(R, 0), col(R, 1)
        ring = []
        for k in range(RING_N):
            x, y = superellipse(a, b, n, k, RING_N)
            x, y = x * (1 + ridge), y * (1 + ridge)
            ring.append(bm.verts.new(tuple(centre[c] + ex[c] * x + ey[c] * y for c in range(3))))
        rings.append(ring)

    ident = rot(0.0, 0.0)
    add_ring((0.0, yc, z1 - ROOT_SINK), ident, ax0 - outset - inset, ay0 - outset - inset, n_root)
    for i in range(nseg + 1):
        u = i / nseg
        f = (1 - u) ** p["Horn_Taper"]
        a = tip_r + (ax0 - tip_r) * f
        b = tip_r + (ay0 - tip_r) * f
        n = 2.0 + (n_root - 2.0) * max(0.0, 1 - u / 0.45) ** 2
        ridge = RIDGE_AMP * math.sin(math.pi * u) ** 2 * math.sin(2 * math.pi * RIDGES * u)
        add_ring(spine(u), frame(u), a, b, n, ridge)

    # hemispherical tip cap
    tip = spine(1.0)
    Rt = frame(1.0)
    t = col(Rt, 2)
    for j in range(1, 8):
        beta = math.pi / 2 * j / 8
        c = tuple(tip[q] + t[q] * tip_r * math.sin(beta) for q in range(3))
        r = tip_r * math.cos(beta)
        add_ring(c, Rt, r, r, 2.0)
    pole = bm.verts.new(tuple(tip[q] + t[q] * tip_r for q in range(3)))

    for r0, r1 in zip(rings, rings[1:]):
        for k in range(RING_N):
            k1 = (k + 1) % RING_N
            bm.faces.new((r0[k], r0[k1], r1[k1], r1[k]))
    last = rings[-1]
    for k in range(RING_N):
        bm.faces.new((last[k], last[(k + 1) % RING_N], pole))
    bm.faces.new(list(reversed(rings[0])))
    bmesh.ops.recalc_face_normals(bm, faces=bm.faces[:])
    return bm


def key_solid(p, D):
    """Dovetail + plate as one prism along y (local frame)."""
    (bx0, bz0), (bx1, _), (tx1, tz), (tx0, _) = geom.male_profile(p)
    hx, z0, z1 = D["plate_half_x"], D["plate_z0"], D["plate_z1"]
    assert abs(tz - z0) < 1e-9
    sec = [(bx0, bz0), (bx1, bz0), (tx1, tz), (hx, z0), (hx, z1), (-hx, z1), (-hx, z0), (tx0, tz)]  # CCW in (x, z)
    y0, y1 = D["key_front"], D["key_back"]
    bm = bmesh.new()
    front = [bm.verts.new((x, y0, z)) for x, z in sec]
    back = [bm.verts.new((x, y1, z)) for x, z in sec]
    n = len(sec)
    bm.faces.new(front)
    bm.faces.new(list(reversed(back)))
    for i in range(n):
        j = (i + 1) % n
        bm.faces.new((front[i], back[i], back[j], front[j]))
    bmesh.ops.recalc_face_normals(bm, faces=bm.faces[:])
    return bm


def dimple_sphere(D):
    bm = bmesh.new()
    bmesh.ops.create_uvsphere(bm, u_segments=32, v_segments=16, radius=D["dimple_r"])
    # make sure a pole sits exactly at +z (create_uvsphere puts its poles on the z axis)
    top = max(bm.verts, key=lambda v: v.co.z)
    top.co.x, top.co.y, top.co.z = 0.0, 0.0, D["dimple_r"]
    cx, cy, cz = D["dimple_centre"]
    bmesh.ops.translate(bm, verts=bm.verts[:], vec=(cx, cy, cz))
    return bm


def build_horn_local(p):
    D = geom.derived(p)
    key = bpyutil.object_from_bmesh("key", key_solid(p, D))
    bpyutil.boolean(key, bpyutil.object_from_bmesh("dimple", dimple_sphere(D)), "DIFFERENCE")

    body = bpyutil.object_from_bmesh("horn_body", horn_body(p, D))
    m = body.modifiers.new("remesh", "REMESH")
    m.mode, m.voxel_size, m.adaptivity = "VOXEL", p["Horn_Voxel"], 0.0
    dg = bpy.context.evaluated_depsgraph_get()
    me = bpy.data.meshes.new_from_object(body.evaluated_get(dg))
    body.modifiers.remove(m)
    old = body.data
    body.data = me
    bpy.data.meshes.remove(old)
    body_zmin = min(v.co.z for v in body.data.vertices)

    bpyutil.boolean(key, body, "UNION")
    return key, D, body_zmin


def remeshed(ob, voxel):
    m = ob.modifiers.new("remesh", "REMESH")
    m.mode, m.voxel_size, m.adaptivity = "VOXEL", voxel, 0.0
    dg = bpy.context.evaluated_depsgraph_get()
    me = bpy.data.meshes.new_from_object(ob.evaluated_get(dg))
    ob.modifiers.remove(m)
    old = ob.data
    ob.data = me
    bpy.data.meshes.remove(old)
    return ob


def build_horn_pod(p):
    """Style 2, world space, right side: the foot and keyed plug (nominal; the socket carries the
    clearance), lofted along the arc like the socket so the foot's top is flush with the pod top,
    plus the horn body growing out of the foot (oval root, bend turned by Horn_Yaw_Deg)."""
    D = geom.derived(p)
    c = p["Clear"] + p["Liner"]
    top = c + p["Wall"]
    fr = geom.pad_frame(p, "R")
    if int(p.get("Lock_Style", 0)) == 2:
        d = geom.twist_dims(p)
        top = d["top"]
        base = bpyutil.cylinder_local("foot", d["rf"], d["foot_bot"], d["top"], fr)
        parts = [bpyutil.cylinder_local("plug", d["rp"], d["plug_bot"], d["foot_bot"] + 0.3, fr)]
        half = math.degrees(math.asin((p["Tab_W"] / 2.0) / d["rp"]))
        for a in (p["Twist_Deg"], 180.0 + p["Twist_Deg"]):  # seated = turned to locked
            parts.append(bpyutil.sector_local(f"tab{a:.0f}", d["rp"] - 0.5, d["rp"] + p["Tab_L"], d["tab_z0"],
                                              d["tab_z0"] + p["Tab_H"], a - half, a + half, fr))
        root = {"ax": d["rf"] - 0.5, "ay": d["rf"] - 0.5, "yc": 0.0, "z": top, "n": 2.0, "outset": 0.0, "inset": 0.8}
    else:
        parts = []
        for k, block in enumerate(geom.lock_blocks(p, female=False)):
            secs = dict(block)
            parts.append(bpyutil.loft_rings(f"base{k}", bpyutil.arc_rings(p, lambda s, secs=secs: secs[s], [s for s, _ in block])))
        base = parts.pop(0)
        root = {"ax": p["Foot_L"] / 2.0 - 0.5, "ay": p["Foot_W"] / 2.0 - 0.5, "yc": 0.0, "z": top,
                "n": 2.0, "outset": 0.0, "inset": 0.8}
    for part in parts:
        bpyutil.boolean(base, part, "UNION")
    body = remeshed(bpyutil.object_from_bmesh("horn_body", horn_body(p, D, root)), p["Horn_Voxel"])
    body.data.transform(Matrix(geom.pad_frame(p, "R")))
    bpyutil.boolean(base, body, "UNION")
    if int(p.get("Lock_Style", 0)) == 3:  # dimples in the plug's sides for the pod's click bumps
        for k, (sn, u, v, r, _) in enumerate(geom.click_notches(p)):
            dimple = bpyutil.sphere_local(f"dimple{k}", (0.0, u, v), r + p["Notch_Extra"], geom.arc_frame(p, geom.s_to_t(p, sn)))
            bpyutil.boolean(base, dimple, "DIFFERENCE")
    return base


def main():
    a = bpyutil.args()
    p = a.p
    bpyutil.empty_scene()
    fr = geom.pad_frame(p, "R")
    if int(p.get("Mount_Style", 0)) == 2:
        ob = build_horn_pod(p)
        notes = ["Style 2: foot + keyed plug (nominal), lofted along the arc; foot top flush with the pod top.",
                 "Horn body voxel-remeshed (%.2f mm), oval root inside the foot, bend turned %.0f deg." % (p["Horn_Voxel"], p["Horn_Yaw_Deg"])]
    else:
        ob, D, body_zmin = build_horn_local(p)
        ob.matrix_world = Matrix(fr)
        notes = [
            "Key (dovetail, plate, dimple) is exact and nominal; only the horn body is voxel-remeshed (%.2f mm)." % p["Horn_Voxel"],
            "Horn body lowest local z = %.3f (plate_z0 = %.3f)." % (body_zmin, D["plate_z0"]),
            "Root ring = plate outline + %.2f mm at the plate top, inset %.2f mm at %.1f mm down." % (ROOT_OUTSET, ROOT_INSET, ROOT_SINK),
        ]
    vR, tR = bpyutil.triangles(ob)
    vL, tL = bpyutil.mirror_x(vR, tR)
    up_R = [fr[0][2], fr[1][2], fr[2][2]]
    up_L = [-fr[0][2], fr[1][2], fr[2][2]]
    notes.append("Exported seated (assembled) in world coordinates; horn_l = mirror_x(horn_r).")
    sR = bpyutil.write_part(a.job_dir, "horn_r", vR, tR, up_R)
    sL = bpyutil.write_part(a.job_dir, "horn_l", vL, tL, up_L)
    bpyutil.write_lane_report(a.job_dir, "horn", {"horn_r": sR, "horn_l": sL}, p, notes)


main()
