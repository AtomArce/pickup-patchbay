"""Build the Super Crown's parts from params (mm) and write one STL per part.

Headless, from the job folder:
  /Applications/Blender.app/Contents/MacOS/Blender -b --python build.py -- --params params.json --out source/

Live (Blender MCP), to look at it while tuning:
  import runpy, sys; sys.argv = ["build.py", "--", "--params", P, "--out", O, "--no-export"]
  runpy.run_path(".../build.py", run_name="__main__")

Every shape comes from params.json; nothing is read from the downloaded STL. The build is Z-up with the
front at -Y (Blender's frame); STLs are written in the original's frame: +Y up, front +Z.

Parts (one colour each, interiors disjoint, seated against each other):
  band        gold   rolled base lip + flared wall with a four-point rim; pockets for the eyes and balls
  cushion     pink   quilted pillow (four lobes, centre dome, hollow underside), minus the band, balls, sides
  sides       white  the outer bulge of the two side lobes (+-X), down to the band
  balls       gold   four on the points, one on top
  eyes        black  raised capsules seated 1.2 mm into the band, minus the highlights
  highlights  white  an oval seated in the top of each eye

Deterministic: fixed sample counts, no randomness, booleans with Blender's Manifold solver.
"""

from __future__ import annotations

import argparse
import json
import math
import sys
from pathlib import Path

import bmesh
import bpy
from mathutils import Matrix

COLLECTION = "CROWN_BUILD"


# ---------- args, scene ----------

def parse_args() -> argparse.Namespace:
    argv = sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else []
    ap = argparse.ArgumentParser(prog="build.py")
    ap.add_argument("--params", default="params.json")
    ap.add_argument("--out", default="source/")
    ap.add_argument("--no-export", action="store_true", help="build in the scene only (live tuning)")
    return ap.parse_args(argv)


def fresh_collection() -> bpy.types.Collection:
    if bpy.app.background:
        for ob in list(bpy.data.objects):
            bpy.data.objects.remove(ob, do_unlink=True)
    col = bpy.data.collections.get(COLLECTION)
    if col:
        for ob in list(col.objects):
            bpy.data.objects.remove(ob, do_unlink=True)
    else:
        col = bpy.data.collections.new(COLLECTION)
        bpy.context.scene.collection.children.link(col)
    for me in [m for m in bpy.data.meshes if m.users == 0]:
        bpy.data.meshes.remove(me)
    return col


def make_object(col, name: str, verts, faces) -> bpy.types.Object:
    me = bpy.data.meshes.new(name)
    me.from_pydata([tuple(v) for v in verts], [], [tuple(f) for f in faces])
    bm = bmesh.new()
    bm.from_mesh(me)
    bmesh.ops.remove_doubles(bm, verts=bm.verts, dist=1e-6)
    bmesh.ops.recalc_face_normals(bm, faces=bm.faces)
    bm.to_mesh(me)
    bm.free()
    me.update()
    ob = bpy.data.objects.new(name, me)
    col.objects.link(ob)
    return ob


def boolean(target, cutter, op: str) -> None:
    """Apply target = target (op) cutter with the Manifold solver (deterministic, exact on manifold input)."""
    mod = target.modifiers.new("bool", "BOOLEAN")
    mod.operation = op
    mod.object = cutter
    mod.solver = "MANIFOLD"
    dg = bpy.context.evaluated_depsgraph_get()
    ev = target.evaluated_get(dg)
    me = bpy.data.meshes.new_from_object(ev)
    target.modifiers.remove(mod)
    old = target.data
    target.data = me
    bpy.data.meshes.remove(old)
    clean(target)


def clean(ob, dist: float = 1e-4, min_volume: float = 1e-3) -> None:
    """Remove boolean slivers: collapse degenerate faces, drop closed shells with ~zero volume."""
    bm = bmesh.new()
    bm.from_mesh(ob.data)
    bmesh.ops.dissolve_degenerate(bm, dist=dist, edges=bm.edges)
    bm.faces.ensure_lookup_table()
    seen, shells = set(), []
    for f in bm.faces:
        if f.index in seen:
            continue
        stack, shell = [f], []
        seen.add(f.index)
        while stack:
            g = stack.pop()
            shell.append(g)
            for e in g.edges:
                for h in e.link_faces:
                    if h.index not in seen:
                        seen.add(h.index)
                        stack.append(h)
        shells.append(shell)
    for shell in shells:
        vol = abs(sum(f.verts[0].co.dot(f.verts[i].co.cross(f.verts[i + 1].co)) / 6.0
                      for f in shell for i in range(1, len(f.verts) - 1)))
        if len(shells) > 1 and vol < min_volume:
            bmesh.ops.delete(bm, geom=shell, context="FACES")
    bmesh.ops.delete(bm, geom=[v for v in bm.verts if not v.link_faces], context="VERTS")
    bm.to_mesh(ob.data)
    bm.free()


def join_copies(col, name: str, objs) -> bpy.types.Object:
    bm = bmesh.new()
    for ob in objs:
        bm.from_mesh(ob.data)
    me = bpy.data.meshes.new(name)
    bm.to_mesh(me)
    bm.free()
    ob = bpy.data.objects.new(name, me)
    col.objects.link(ob)
    return ob


def remove(*objs) -> None:
    for ob in objs:
        me = ob.data
        bpy.data.objects.remove(ob, do_unlink=True)
        if me.users == 0:
            bpy.data.meshes.remove(me)


# ---------- curves ----------

def catmull_rom(points, samples_per_span: int = 24):
    """Centripetal Catmull-Rom through points (open chain, ends duplicated). Returns a dense polyline."""
    p = [points[0]] + list(points) + [points[-1]]
    out = []
    for i in range(1, len(p) - 2):
        p0, p1, p2, p3 = p[i - 1], p[i], p[i + 1], p[i + 2]

        def tj(ti, a, b):
            return ti + max(math.dist(a, b), 1e-9) ** 0.5

        t0 = 0.0
        t1 = tj(t0, p0, p1)
        t2 = tj(t1, p1, p2)
        t3 = tj(t2, p2, p3)
        for k in range(samples_per_span):
            t = t1 + (t2 - t1) * k / samples_per_span

            def lerp(a, b, ta, tb):
                if tb - ta < 1e-12:
                    return a
                return tuple(((tb - t) * a[j] + (t - ta) * b[j]) / (tb - ta) for j in range(2))

            a1, a2, a3 = lerp(p0, p1, t0, t1), lerp(p1, p2, t1, t2), lerp(p2, p3, t2, t3)
            b1, b2 = lerp(a1, a2, t0, t2), lerp(a2, a3, t1, t3)
            out.append(lerp(b1, b2, t1, t2))
    out.append(tuple(points[-1]))
    return out


def resample(poly, n: int):
    """n points evenly spaced by arc length along a polyline (ends kept)."""
    seg = [math.dist(poly[i], poly[i + 1]) for i in range(len(poly) - 1)]
    total = sum(seg)
    out, i, acc = [], 0, 0.0
    for k in range(n):
        s = total * k / (n - 1)
        while i < len(seg) - 1 and acc + seg[i] < s:
            acc += seg[i]
            i += 1
        f = 0.0 if seg[i] == 0 else min(1.0, (s - acc) / seg[i])
        a, b = poly[i], poly[i + 1]
        out.append((a[0] + (b[0] - a[0]) * f, a[1] + (b[1] - a[1]) * f))
    return out


def arc(cx, cy, r, a0, a1, n):
    """n points on an arc from angle a0 to a1 (degrees), both ends included."""
    return [(cx + r * math.cos(math.radians(a0 + (a1 - a0) * k / (n - 1))),
             cy + r * math.sin(math.radians(a0 + (a1 - a0) * k / (n - 1)))) for k in range(n)]


# ---------- lathe ----------

def lathe(n_az: int, profile_at, closed: bool):
    """Revolve a per-azimuth (r, z) profile. profile_at(az_deg) -> list of (r, z), same length for every az.

    closed=True: the profile is a closed loop off the axis (torus topology).
    closed=False: an open chain whose first and last points lie on the axis (sphere topology, two poles).
    """
    verts, faces = [], []
    rings = [profile_at(360.0 * i / n_az) for i in range(n_az)]
    m = len(rings[0])
    if closed:
        for i, ring in enumerate(rings):
            a = 2 * math.pi * i / n_az
            for r, z in ring:
                verts.append((r * math.cos(a), r * math.sin(a), z))
        for i in range(n_az):
            i2 = (i + 1) % n_az
            for j in range(m):
                j2 = (j + 1) % m
                faces.append((i * m + j, i2 * m + j, i2 * m + j2, i * m + j2))
        return verts, faces
    top = (0.0, 0.0, rings[0][0][1])
    bot = (0.0, 0.0, rings[0][-1][1])
    verts = [top, bot]
    inner = m - 2
    for i, ring in enumerate(rings):
        a = 2 * math.pi * i / n_az
        for r, z in ring[1:-1]:
            verts.append((r * math.cos(a), r * math.sin(a), z))

    def vid(i, j):  # j in 0..inner-1
        return 2 + (i % n_az) * inner + j

    for i in range(n_az):
        faces.append((0, vid(i + 1, 0), vid(i, 0)))
        for j in range(inner - 1):
            faces.append((vid(i, j), vid(i + 1, j), vid(i + 1, j + 1), vid(i, j + 1)))
        faces.append((vid(i, inner - 1), vid(i + 1, inner - 1), 1))
    return verts, faces


def nearest_point_deg(az: float, points: int) -> float:
    """Angular distance (deg) from az to the nearest rim point (points at 0, 360/points, ...)."""
    step = 360.0 / points
    d = az % step
    return min(d, step - d)


# ---------- parts ----------

def band_profile_fns(P):
    b = P["band"]

    def r_out(z):
        return b["outer_r_at_ref"] + b["outer_slope"] * (z - b["ref_z"])

    def r_in(z):
        return b["inner_r_at_ref"] + b["inner_slope"] * (z - b["ref_z"])

    return r_out, r_in


def build_lip(col, P):
    L = P["lip"]
    n = L["n_profile"]
    pts = []
    for k in range(n):
        t = 2 * math.pi * k / n
        c, s = math.cos(t), math.sin(t)
        e = L["exp_top"] if s >= 0 else L["exp_bottom"]
        bh = L["half_h_top"] if s >= 0 else L["half_h_bottom"]
        r = L["centre_r"] + L["half_w"] * math.copysign(abs(c) ** (2 / e), c)
        z = L["centre_z"] + bh * math.copysign(abs(s) ** (2 / e), s)
        pts.append((r, z))
    v, f = lathe(P["n_az"], lambda az: pts, closed=True)
    return make_object(col, "lip", v, f)


def build_wall(col, P):
    b = P["band"]
    r_out0, r_in0 = band_profile_fns(P)
    rf = b["top_fillet"]
    curl = b["tip_curl"]

    def profile(az):
        d = nearest_point_deg(az, b["points"])
        # the tip curls in under each point ball, so the wall meets the ball square-ish (no feather edge)
        wa = max(0.0, math.cos(math.pi / 2 * min(1.0, d / curl["half_width_deg"]))) ** 2

        def pull(z):
            t = min(1.0, max(0.0, (z - curl["z_start"]) / (curl["z_full"] - curl["z_start"])))
            return curl["depth"] * wa * t * t * (3 - 2 * t)

        def r_out(z):
            return r_out0(z) - pull(z)

        def r_in(z):
            return r_in0(z) - pull(z)

        frac = d / (180.0 / b["points"])  # 0 at a point, 1 at a valley
        soft = b["valley_soft_deg"] / (180.0 / b["points"])
        frac = 1 - math.sqrt((1 - frac) ** 2 + soft ** 2) + soft  # rounds the valley V a little
        u = (1.0 - min(1.0, frac)) * (180.0 / b["points"])  # degrees up from the valley towards the point
        top = b["valley_z"] + b["rim_lin"] * u + b["rim_quad"] * u * u
        z0 = b["base_z"]
        ns = b["n_side"]
        out = [(r_out(z0 + (top - rf - z0) * k / (ns - 1)), z0 + (top - rf - z0) * k / (ns - 1)) for k in range(ns)]
        ro, ri = r_out(top - rf), r_in(top - rf)
        nf = b["n_fillet"]
        out += arc(ro - rf, top - rf, rf, 0, 90, nf + 1)[1:]
        out += arc(ri + rf, top - rf, rf, 90, 180, nf + 1)
        out += [(r_in(top - rf - (top - rf - z0) * k / (ns - 1)), top - rf - (top - rf - z0) * k / (ns - 1))
                for k in range(1, ns)]
        return out

    v, f = lathe(P["n_az"], profile, closed=True)
    return make_object(col, "wall", v, f)


def build_balls(col, P):
    B = P["balls"]
    pos = [(0.0, 0.0, B["top_z"])]
    for k in range(P["band"]["points"]):
        a = 2 * math.pi * k / P["band"]["points"]
        pos.append((B["rim_r"] * math.cos(a), B["rim_r"] * math.sin(a), B["rim_z"]))
    bm = bmesh.new()
    for p in pos:
        bmesh.ops.create_uvsphere(bm, u_segments=B["u_segments"], v_segments=B["v_segments"],
                                  radius=B["radius"], matrix=Matrix.Translation(p))
    me = bpy.data.meshes.new("balls")
    bm.to_mesh(me)
    bm.free()
    ob = bpy.data.objects.new("balls", me)
    col.objects.link(ob)
    seats = ob.copy()  # ungrooved spheres: what the band and cushion are cut by
    seats.data = me.copy()
    seats.name = "ball_seats"
    col.objects.link(seats)
    G = B.get("groove")
    if G and G.get("enabled", True):
        # a ring groove round each ball (as in the photo): a thin slab through the centre, minus a sphere
        # depth below the surface. The slab holds the vertical axis and the ball's radial direction, so the
        # groove on the front ball reads as a vertical line from the front.
        slabs = bmesh.new()
        cores = bmesh.new()
        size = 2 * B["radius"] + 4
        for p in pos:
            az = math.atan2(p[1], p[0]) if math.hypot(p[0], p[1]) > 1e-6 else 0.0
            rot = Matrix.Rotation(az, 4, "Z")  # slab normal = tangential direction (local Y)
            m = Matrix.Translation(p) @ rot @ Matrix.Diagonal((size, G["width"], size, 1.0))
            bmesh.ops.create_cube(slabs, size=1.0, matrix=m)
            bmesh.ops.create_uvsphere(cores, u_segments=B["u_segments"], v_segments=B["v_segments"],
                                      radius=B["radius"] - G["depth"], matrix=Matrix.Translation(p))
        objs = []
        for name, b in (("groove_slabs", slabs), ("groove_cores", cores)):
            m2 = bpy.data.meshes.new(name)
            b.to_mesh(m2)
            b.free()
            o2 = bpy.data.objects.new(name, m2)
            col.objects.link(o2)
            objs.append(o2)
        boolean(objs[0], objs[1], "DIFFERENCE")
        boolean(ob, objs[0], "DIFFERENCE")
        remove(*objs)
    return ob, seats


def build_cushion(col, P):
    C = P["cushion"]
    top = [tuple(p) for p in C["top_points"]]
    # hollow underside: a cone from the band inside up to the apex
    cav = C["cavity"]
    n_cav = cav["n"]
    cone = []
    for k in range(n_cav + 1):
        r = cav["r_start"] * (1 - k / n_cav)
        cone.append((r, cav["apex_z"] - cav["slope"] * r - cav["curve"] * r * r))
    base = resample(catmull_rom(top, 16), C["n_top"]) + cone
    s = C["seams"]
    points = P["band"]["points"]

    def profile(az):
        # seams halfway between the points (the lobes sit under the balls)
        d = abs(nearest_point_deg(az, points) - 180.0 / points)
        g = math.exp(-(d / s["width_deg"]) ** 2)
        out = []
        for idx, (r, z) in enumerate(base):
            if idx == 0 or idx == len(base) - 1:
                out.append((r, z))
                continue
            w = min(1.0, max(0.0, (r - s["r_start"]) / (s["r_full"] - s["r_start"])))
            w = w * w * (3 - 2 * w)
            on_top = idx < C["n_top"]
            out.append((r - s["dr"] * g * w if on_top else r, z - s["dz"] * g * w if on_top else z))
        return out

    v, f = lathe(P["n_az"], profile, closed=False)
    return make_object(col, "cushion_raw", v, f)


def build_side_cutter(col, P):
    """The white patches' region: two sectors around +-X, outside r_inner, revolved from one (r, z) profile.

    Below bend_z the inner boundary turns to run along the cavity cone's normal, so the pink/white boundary
    meets the cushion's hollow underside square on (a vertical cut there leaves a knife edge on the pink side).
    """
    S = P["sides"]
    cav = P["cushion"]["cavity"]
    slope = cav["slope"]
    nr, nz = slope / math.hypot(slope, 1.0), 1.0 / math.hypot(slope, 1.0)  # cone normal, into the cushion
    r_in, z_b = S["r_inner"], S["bend_z"]
    t_meet = (z_b - (cav["apex_z"] - slope * r_in)) / (nz + slope * nr)
    t_end = t_meet + S["overshoot"]
    r_out = S["r_outer"]
    prof = [(r_in, S["z_max"]), (r_in, z_b), (r_in - nr * t_end, z_b - nz * t_end),
            (r_out, cav["apex_z"] - slope * r_out - S["overshoot"]), (r_out, S["z_max"])]
    n = S["n_arc"]
    m = len(prof)
    verts, faces = [], []
    for side in (0.0, 180.0):
        base = len(verts)
        for k in range(n):
            a = math.radians(side - S["half_angle_deg"] + 2 * S["half_angle_deg"] * k / (n - 1))
            verts += [(r * math.cos(a), r * math.sin(a), z) for r, z in prof]
        for k in range(n - 1):
            for j in range(m):
                j2 = (j + 1) % m
                faces.append((base + k * m + j, base + (k + 1) * m + j, base + (k + 1) * m + j2, base + k * m + j2))
        faces.append(tuple(base + j for j in range(m)))
        faces.append(tuple(base + (n - 1) * m + j for j in range(m - 1, -1, -1)))
    return make_object(col, "side_cutter", verts, faces)


def stadium(half_len, radius, n):
    """Upright stadium outline centred on 0, n points (n divisible by 2), counter-clockwise from the right."""
    half = n // 2
    pts = []
    for k in range(half):  # top semicircle, right -> left
        a = math.pi * k / (half - 1)
        pts.append((radius * math.cos(a), half_len + radius * math.sin(a)))
    for k in range(half):  # bottom semicircle, left -> right
        a = math.pi + math.pi * k / (half - 1)
        pts.append((radius * math.cos(a), -half_len + radius * math.sin(a)))
    return pts


def ellipse(a, b, n):
    return [(a * math.cos(2 * math.pi * k / n), b * math.sin(2 * math.pi * k / n)) for k in range(n)]


def boss(col, name, P, centre_x, centre_z, outline_at, depth, proud, edge_r, n_edge, surface_r):
    """A raised, round-edged boss on the band's outer cone at the front (-Y).

    outline_at(inset) -> list of (u, v) points around (0, 0); u along X, v along Z.
    Offsets are radial from the cone surface_r(z); X stays fixed, so the front view is exact.
    """
    rings = [(0.0, -depth), (0.0, proud - edge_r)]
    for k in range(1, n_edge + 1):
        t = math.pi / 2 * k / n_edge
        rings.append((edge_r * (1 - math.cos(t)), proud - edge_r + edge_r * math.sin(t)))
    verts, faces = [], []

    def place(u, v, off):
        x, z = centre_x + u, centre_z + v
        rr = surface_r(z) + off
        return (x, -math.sqrt(max(rr * rr - x * x, 0.0)), z)

    loops = []
    for inset, off in rings:
        loops.append([place(u, v, off) for u, v in outline_at(inset)])
    # cap: shrink the last outline towards the centre
    last = outline_at(edge_r)
    for s in (0.66, 0.33):
        loops.append([place(u * s, v * s, proud) for u, v in last])
    m = len(loops[0])
    for lp in loops:
        verts += lp
    for i in range(len(loops) - 1):
        for j in range(m):
            j2 = (j + 1) % m
            faces.append((i * m + j, i * m + j2, (i + 1) * m + j2, (i + 1) * m + j))
    top = len(verts)
    verts.append(place(0, 0, proud))
    bot = len(verts)
    verts.append(place(0, 0, -depth))
    li = (len(loops) - 1) * m
    for j in range(m):
        faces.append((li + j, li + (j + 1) % m, top))
        faces.append(((j + 1) % m, j, bot))
    return make_object(col, name, verts, faces)


def build_eyes(col, P):
    E, H = P["eyes"], P["highlights"]
    r_out, _ = band_profile_fns(P)
    eyes, hls = [], []
    for sx in (-1, 1):
        x = sx * E["x"]

        def eye_outline(inset):
            return stadium(E["half_straight"], E["radius"] - inset, E["n_outline"])

        eyes.append(boss(col, f"eye{sx}", P, x, E["centre_z"], eye_outline, E["pocket_depth"], E["proud"],
                         E["edge_r"], E["n_edge"], r_out))

        def eye_top(z):
            return r_out(z) + E["proud"]

        def hl_outline(inset):
            return ellipse(H["semi_x"] - inset, H["semi_z"] - inset, H["n_outline"])

        hls.append(boss(col, f"hl{sx}", P, x + sx * H["dx"], H["centre_z"], hl_outline, H["depth"],
                        H["proud"], H["edge_r"], H["n_edge"], eye_top))
    eye = join_copies(col, "eyes", eyes)
    hl = join_copies(col, "highlights", hls)
    remove(*eyes, *hls)
    return eye, hl


# ---------- assembly ----------

def build(P) -> dict:
    col = fresh_collection()
    lip = build_lip(col, P)
    wall = build_wall(col, P)
    boolean(wall, lip, "UNION")
    remove(lip)
    band = wall
    band.name = "band"
    band_solid = band.copy()
    band_solid.data = band.data.copy()
    col.objects.link(band_solid)

    balls, seats = build_balls(col, P)
    eyes, hls = build_eyes(col, P)

    cushion = build_cushion(col, P)
    cutter = build_side_cutter(col, P)
    sides = cushion.copy()
    sides.data = cushion.data.copy()
    col.objects.link(sides)
    sides.name = "sides"
    boolean(sides, cutter, "INTERSECT")
    boolean(cushion, cutter, "DIFFERENCE")
    for ob in (cushion, sides):
        boolean(ob, band_solid, "DIFFERENCE")
        boolean(ob, seats, "DIFFERENCE")
    cushion.name = "cushion"

    boolean(band, seats, "DIFFERENCE")
    boolean(band, eyes, "DIFFERENCE")
    boolean(eyes, hls, "DIFFERENCE")
    remove(band_solid, cutter, seats)

    parts = {"band": band, "cushion": cushion, "sides": sides, "balls": balls, "eyes": eyes, "highlights": hls}
    for name, ob in parts.items():
        ob.name = name
        ob.data.name = name
        colour = P["colours"][P["part_colour"][name]]
        mat = bpy.data.materials.get("MAT_" + name) or bpy.data.materials.new("MAT_" + name)
        mat.diffuse_color = (*colour["base"], 1.0)
        mat.use_nodes = True
        bsdf = next(n for n in mat.node_tree.nodes if n.type == "BSDF_PRINCIPLED")
        bsdf.inputs["Base Color"].default_value = (*colour["base"], 1.0)
        bsdf.inputs["Roughness"].default_value = colour.get("roughness", 0.5)
        bsdf.inputs["Metallic"].default_value = colour.get("metallic", 0.0)
        ob.data.materials.clear()
        ob.data.materials.append(mat)
        for poly in ob.data.polygons:
            poly.use_smooth = True
    return parts


def export(parts: dict, out_dir: Path) -> None:
    """One binary STL per part, in the original's frame (+Y up, front +Z): (x, y, z) -> (x, z, -y)."""
    out_dir.mkdir(parents=True, exist_ok=True)
    to_y_up = Matrix.Rotation(math.radians(-90.0), 4, "X")
    for name, ob in parts.items():
        tmp = ob.data.copy()
        tmp.transform(to_y_up)
        bm = bmesh.new()
        bm.from_mesh(tmp)
        bmesh.ops.triangulate(bm, faces=bm.faces, quad_method="BEAUTY", ngon_method="BEAUTY")
        tris = []
        for f in bm.faces:
            t = [tuple(v.co) for v in f.verts]
            k = min(range(3), key=lambda i: t[i])
            tris.append(tuple(t[k:] + t[:k]))  # smallest vertex first, winding kept
        bm.free()
        # canonical order: the Manifold solver is multithreaded, so its triangle order varies run to run
        # (the geometry does not); sorting makes the STL bytes repeatable
        tris.sort()
        index, verts, faces = {}, [], []
        for t in tris:
            face = []
            for v in t:
                if v not in index:
                    index[v] = len(verts)
                    verts.append(v)
                face.append(index[v])
            faces.append(face)
        bpy.data.meshes.remove(tmp)
        tmp = bpy.data.meshes.new(name + "_export")
        tmp.from_pydata(verts, [], faces)
        exp = bpy.data.objects.new(name + "_export", tmp)
        bpy.context.scene.collection.objects.link(exp)
        bpy.context.view_layer.update()
        for o in bpy.context.scene.objects:
            o.select_set(False)
        exp.select_set(True)
        bpy.context.view_layer.objects.active = exp
        bpy.ops.wm.stl_export(filepath=str(out_dir / f"{name}.stl"), export_selected_objects=True,
                              ascii_format=False, apply_modifiers=False, global_scale=1.0,
                              forward_axis="Y", up_axis="Z", use_scene_unit=False)
        bpy.data.objects.remove(exp, do_unlink=True)
        bpy.data.meshes.remove(tmp)
        print(f"wrote {out_dir / (name + '.stl')}")


def main() -> None:
    args = parse_args()
    P = json.loads(Path(args.params).read_text())
    parts = build(P)
    for name, ob in parts.items():
        print(f"{name}: {len(ob.data.vertices)} verts, {len(ob.data.polygons)} faces")
    if not args.no_export:
        export(parts, Path(args.out))


if __name__ == "__main__":
    main()
