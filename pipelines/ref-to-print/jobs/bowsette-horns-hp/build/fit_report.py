"""Fit report for bowsette-horns-hp: measures the built parts with Blender BVH trees, writes reports/fit.json.

    /Applications/Blender.app/Contents/MacOS/Blender -b --factory-startup --python build/fit_report.py -- \
        [--params params.json] [--job-dir .] [--set Band_Rise=95 ...]

Reads parts/*.stl (geom.read_stl) and measures, in the seated pose the lanes export:
  sleeve_frame_gap   smallest sleeve-to-ref_frame (two rails) distance >= 0.1 mm, no surface intersection (Apple note 6)
  canopy_clearance   sleeve and horns stay >= Canopy_Gap (2 mm) from the canopy stand-in, no intersection (notes 6, 7)
  canopy_clearance_worn  the same against the canopy risen Canopy_Travel, as when worn (EST guess)
  hook_end_relief    (mount style 1) no hooks over the last Hook_EndRelief of arc at each end
  install_flex       ADVISORY: estimated outer-wall bending strain to pass the hooks over the rails
  lip_canopy_gap     each lip's inner edge >= Canopy_Gap (2 mm) from the canopy edge (Apple note 7)
  arm_keepout        arc from each sleeve end to the arm joint >= Arm_Keepout (12 mm) (Apple note 9)
  rail_clearance     male to female, square to the faces: sides and floor = Rail_Clear (0.05) +- 0.005 mm
  pad_under_slot     pad material from the slot floor down to the sleeve top >= 1 mm
  bump_dimple        bump apex and dimple apex line up seated (|offset| <= 0.02 mm), and the bump
                     clears the dimple by >= Rail_Clear
  bed_fit            each printed part, rotated so its print_up is +Z, fits the printer's usable volume
Every rule is measured on the meshes; geom.py is used only for frames and expected values.
Exit 0 when every rule passes, 1 otherwise.
"""

from __future__ import annotations

import json
import math
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from mathutils import Vector  # noqa: E402
from mathutils.bvhtree import BVHTree  # noqa: E402

import bpyutil  # noqa: E402
import geom  # noqa: E402

RAIL_TOL = 0.005
ALIGN_TOL = 0.02
SAMPLE_N = 5  # barycentric grid subdivisions per triangle


def load(job_dir, name):
    verts, tris = geom.read_stl(Path(job_dir) / "parts" / f"{name}.stl")
    return verts, tris, BVHTree.FromPolygons([Vector(v) for v in verts], tris)


def samples(verts, tris, keep=None, n=SAMPLE_N):
    """Points on each kept triangle: a barycentric grid (corners, edges and interior)."""
    out = []
    for t in tris:
        if keep is not None and not keep(t):
            continue
        a, b, c = (Vector(verts[i]) for i in t)
        for i in range(n + 1):
            for j in range(n + 1 - i):
                out.append(a + (b - a) * (i / n) + (c - a) * (j / n))
    return out


def min_dist(points, bvh):
    best, where = math.inf, None
    for q in points:
        hit = bvh.find_nearest(q)
        if hit[0] is not None and hit[3] < best:
            best, where = hit[3], q
    return best, where


def rule(name, passed, value=None, limit=None, unit="mm", note="", **extra):
    r = {"rule": name, "passed": bool(passed), "value": None if value is None else round(float(value), 4),
         "limit": limit, "unit": unit, "note": note}
    r.update(extra)
    return r


def to_local(p, side):
    """World -> pad-local (of the R pad) for parts on `side`; the L side is mirrored back first."""
    inv = geom.invert_rigid(geom.pad_frame(p, "R"))
    if side == "R":
        return lambda v: geom.apply(inv, v)
    return lambda v: geom.apply(inv, (-v[0], v[1], v[2]))


def rotate_up(verts, up):
    """Rotate so `up` points +Z (Rodrigues); returns extents."""
    u = Vector(up).normalized()
    z = Vector((0, 0, 1))
    axis = u.cross(z)
    if axis.length < 1e-12:
        q = None if u.z > 0 else ((1, 0, 0), math.pi)
    else:
        q = (tuple(axis.normalized()), math.acos(max(-1, min(1, u.dot(z)))))
    from mathutils import Matrix
    m = Matrix.Identity(3) if q is None else Matrix.Rotation(q[1], 3, Vector(q[0]))
    pts = [m @ Vector(v) for v in verts]
    return [max(pt[i] for pt in pts) - min(pt[i] for pt in pts) for i in range(3)]


_ARC = {}


def arc_coords(p, pt):
    """World point -> (s, u, v): signed arc length of its foot on the frame's outer arc, Y, and the
    distance along the outward normal from that arc. Fast: the foot is found from the parametric
    angle by a short ternary search, the arc length from a cumulative table."""
    A, B = p["Band_HalfSpan"], p["Band_Rise"]
    key = (A, B)
    if key not in _ARC:
        n = 6000
        ts = [math.pi / 2 * i / n for i in range(n + 1)]
        cum = [0.0]
        for t0, t1 in zip(ts, ts[1:]):
            tm = (t0 + t1) / 2
            cum.append(cum[-1] + math.hypot(A * math.cos(tm), B * math.sin(tm)) * (t1 - t0))
        _ARC[key] = (n, cum)
    n, cum = _ARC[key]
    x, y, z = pt

    def d2(t):
        px, pz = geom.arc_point(A, B, t)
        return (px - x) ** 2 + (pz - z) ** 2

    t0 = math.atan2(x / A, z / B)
    lo, hi = t0 - 0.15, t0 + 0.15
    for _ in range(40):
        m1, m2 = lo + (hi - lo) / 3, hi - (hi - lo) / 3
        if d2(m1) < d2(m2):
            hi = m2
        else:
            lo = m1
    t = (lo + hi) / 2
    px, pz = geom.arc_point(A, B, t)
    nx, nz = geom.arc_normal(A, B, t)
    f = min(abs(t), math.pi / 2) / (math.pi / 2) * n
    i = min(int(f), n - 1)
    s_len = cum[i] + (cum[i + 1] - cum[i]) * (f - i)
    return (math.copysign(s_len, t), y, (x - px) * nx + (z - pz) * nz)


def main_pods(a, p, job):
    """Style 2 rules (two pods with a plug-in socket)."""
    results = []
    c = p["Clear"] + p["Liner"]
    lock = int(p.get("Lock_Style", 0))
    top = c + p["Wall"]
    if lock == 2:
        top = geom.twist_dims(p)["top"]
    foot_bot = top - p["Foot_Depth"]
    plug_bot = foot_bot - p["Plug_Depth"]
    rc = p["Plug_Clear"]
    rv, rt, rb = load(job, "ref_frame")
    mounts = {n: load(job, n) for n in ("mount_r", "mount_l")}
    horns = {n: load(job, n) for n in ("horn_r", "horn_l")}

    for n, (mv, mt, mb) in mounts.items():
        inter = mb.overlap(rb)
        g = min(min_dist(samples(rv, rt), mb)[0], min_dist(samples(mv, mt), rb)[0])
        results.append(rule(f"mount_frame_gap_{n[-1]}", g >= 0.1 and not inter, g, 0.1,
                            note=f"{len(inter)} intersecting triangle pairs; nominal Clear {c}"))
    for ref, label, rule_name in (("ref_canopy", "rest", "canopy_clearance"),
                                  ("ref_canopy_worn", "WORN, risen %.1f (EST GUESS)" % p["Canopy_Travel"], "canopy_clearance_worn")):
        cv, ct, cb = load(job, ref)
        cp = samples(cv, ct)
        near = {}
        for n, (vv, tt, bb) in {**mounts, **horns}.items():
            near[n] = (min(min_dist(cp, bb)[0], min_dist(samples(vv, tt, n=2 if n.startswith("mount") else 1), cb)[0]),
                       len(bb.overlap(cb)))
        worst = min(near, key=lambda k: near[k][0])
        results.append(rule(rule_name, all(g >= p["Canopy_Gap"] and not k for g, k in near.values()), near[worst][0],
                            p["Canopy_Gap"], note=f"canopy {label}: " + "; ".join(f"{k} {g:.3f}" for k, (g, _) in near.items())))

    A, B = p["Band_HalfSpan"], p["Band_Rise"]
    mv, mt, mb = mounts["mount_r"]
    lip_u, s_all, s_hook = [], [], []
    for pt in mv:
        s, u, v = arc_coords(p, pt)
        s_all.append(s)
        if v < -p["Frame_Thick"] - 1e-6 and abs(u) > p["Canopy_Width"] / 2.0:
            lip_u.append(abs(u))
            if v < -p["Frame_Thick"] - c - 1e-3:
                s_hook.append(s)
    lip_gap = min(lip_u) - p["Canopy_Width"] / 2.0
    results.append(rule("lip_canopy_gap", lip_gap >= p["Canopy_Gap"], lip_gap, p["Canopy_Gap"],
                        note=f"hook inner edge at |y| = {min(lip_u):.3f}, canopy edge {p['Canopy_Width'] / 2:.3f}"))
    s_end = max(abs(x) for x in s_all)
    keep = geom.arc_length(A, B, 0, math.pi / 2) - s_end
    results.append(rule("arm_keepout", keep >= p["Arm_Keepout"], keep, p["Arm_Keepout"],
                        note=f"pod's far end {s_end:.2f} mm of arc from the top (the pods can be clipped elsewhere; this is the built position)"))
    relief = min(min(s_hook) - min(s_all), max(s_all) - max(s_hook))
    results.append(rule("hook_end_relief", relief >= p["Hook_EndRelief"] - 0.5, relief, p["Hook_EndRelief"],
                        note="arc at each pod end with no hook, for lifting an end to take it off"))
    strain = geom.hook_flex_strain(dict(p, Hook_Thick=p["Insert_Hook_Thick"]))
    results.append(rule("install_flex", True, strain, None, unit="",
                        note=f"ADVISORY estimate: outer wall bends ~{strain:.1%} to pass a {p['Hook_In']} mm hook over the rail. "
                             "No verified TPU 95A limit; the coupon print decides"))

    for side in ("r", "l"):
        mv, mt, mb = mounts[f"mount_{side}"]
        hv, ht, hb = horns[f"horn_{side}"]
        inter = len(mb.overlap(hb))
        # horn vertices in the socket (below the pod top), in arc coordinates
        cand = {}
        for i, pt in enumerate(hv):
            if abs(abs(pt[0]) - abs(geom.pad_frame(p, "R")[0][3])) > 20:
                continue
            s, u, v = arc_coords(p, pt)
            if v < top + 0.5:
                cand[i] = v
        tris = [t for t in ht if all(i in cand and cand[i] < top - 0.02 for i in t)]
        pts = samples(hv, tris)
        floor_pts, side_pts = [], []
        for q in pts:
            v = arc_coords(p, q)[2]
            (floor_pts if v < plug_bot + 0.01 else side_pts).append(q)
        g_side = min_dist(side_pts, mb)[0]
        g_floor = min_dist(floor_pts, mb)[0]
        ok = inter == 0 and abs(g_side - rc) <= 0.01 and abs(g_floor - rc) <= 0.01
        lock_name = ("friction plug", "drop and slide", "twist", "click plug")[lock]
        results.append(rule(f"socket_fit_{side.upper()}", ok, g_side, rc,
                            note=f"{lock_name}: smallest gap horn to socket {g_side:.4f}, plug floor {g_floor:.4f} (want {rc} +- 0.01; "
                                 f"arc-following and slanted walls lose up to ~7 %); {inter} intersecting pairs",
                            sides=round(g_side, 4), floor=round(g_floor, 4)))
        # flush: probe heights straight down just inside the foot's edge (horn) and just outside the
        # pocket's (pod); both should sit at the design top. Slide: pod probes on the locked half only
        # (the rest of the pocket is open for the slide). Twist: straight along the plug axis.
        fr = geom.pad_frame(p, "R")
        heights = []

        def probe(bvh, local=None, arc=None, z0=None):
            if local is not None:
                x, y, z = geom.apply(fr, (local[0], local[1], top + 0.6 if z0 is None else z0))
                down = Vector((-fr[0][2], -fr[1][2], -fr[2][2]))
            else:
                t = geom.s_to_t(p, p["Horn_Offset"] + arc[0])
                x, y, z = geom.to3d(A, B, t, arc[1], top + 0.6)
                nx, nz = geom.arc_normal(A, B, t)
                down = Vector((-nx, 0.0, -nz))
            start = Vector((x, y, z))
            if side == "l":
                start, down = Vector((-x, y, z)), Vector((-down.x, down.y, down.z))
            return bvh.ray_cast(start, down)

        if lock == 2:
            d = geom.twist_dims(p)
            for k in range(16):
                a = 2 * math.pi * k / 16
                for bvh, r in ((hb, d["rf"] - 0.15), (mb, d["rf"] + rc + 0.4)):
                    hit = probe(bvh, local=(r * math.cos(a), r * math.sin(a)))
                    if hit[0] is not None:
                        heights.append(top + 0.6 - hit[3])
        else:
            o = geom.outline(p["Foot_L"], p["Foot_W"])
            for k in range(0, len(o), len(o) // 16):
                ds, u = o[k]
                r = math.hypot(ds, u)
                for bvh, inset in ((hb, -0.15), (mb, rc + 0.4)):
                    if bvh is mb and lock == 1 and ds < 0:
                        continue
                    hit = probe(bvh, arc=(ds * (r + inset) / r, u * (r + inset) / r))
                    if hit[0] is not None:
                        heights.append(top + 0.6 - hit[3])
        off = max(abs(h - top) for h in heights) if heights else float("nan")
        results.append(rule(f"foot_flush_{side.upper()}", off <= 0.02, off, 0.02,
                            note=f"largest height error against the design top {top:.3f}: {len(heights)} probes just inside "
                                 "the foot's edge (horn) and just outside the pocket's (pod)"))
        # the lock holds: straight down over the foot's dovetail edge (slide) or over a tab (twist),
        # the first thing hit must be the pod (a lip), above the horn
        if lock in (1, 2):
            spots = []
            if lock == 1:
                w = geom.halfwidth_fn(geom.outline(p["Foot_L"], p["Foot_W"]))[0]
                for f in (0.25, 0.5, 0.75):
                    ds = p["Foot_L"] / 2.0 - p["Slide_Len"] * f
                    for sgn in (1, -1):
                        spots.append(probe(mb, arc=(ds, sgn * (w(ds) + 0.6 * p["Dove"]))))
                        spots.append(probe(hb, arc=(ds, sgn * (w(ds) + 0.6 * p["Dove"]))))
            else:
                d = geom.twist_dims(p)
                for a_deg in (p["Twist_Deg"], 180 + p["Twist_Deg"]):
                    a = math.radians(a_deg)
                    r = d["rp"] + 0.6 * p["Tab_L"]
                    z0 = d["foot_bot"] - rc / 2  # in the gap under the foot: the lip must come before the tab
                    spots.append(probe(mb, local=(r * math.cos(a), r * math.sin(a)), z0=z0))
                    spots.append(probe(hb, local=(r * math.cos(a), r * math.sin(a)), z0=z0))
            held = all(pm[0] is not None and ph[0] is not None and pm[3] < ph[3] for pm, ph in zip(spots[::2], spots[1::2]))
            what = (f"dovetail lips over {p['Slide_Len']:.0f} mm of the foot, {p['Dove']} mm undercut per side" if lock == 1
                    else f"lips over both tabs after a {p['Twist_Deg']:.0f} deg turn, {p['Tab_L']} mm overlap")
            results.append(rule(f"lock_holds_{side.upper()}", held, len(spots) // 2, None, unit="probes",
                                note=f"{what}: every probe straight down meets the pod before the horn"))
        # the click: across the band at each notch, from the plug's centre line outward. The pod's
        # first hit (the bump's crest) must stand inside the plug's side (so the plug has to spread it
        # going in) and the horn's (the dimple's floor) further in still (the seated bump is free)
        if lock == 3:
            depths, frees = [], []
            for sn, u_c, v_c, r, u_w in geom.click_notches(p):
                sgn = 1.0 if u_w > 0 else -1.0
                t = geom.s_to_t(p, sn)
                x, y, z = geom.to3d(A, B, t, 0.0, v_c)
                start = Vector((x if side == "r" else -x, y, z))
                out = Vector((0.0, sgn, 0.0))
                hm, hh = mb.ray_cast(start, out), hb.ray_cast(start, out)
                if hm[0] is None or hh[0] is None:
                    depths.append(float("nan"))
                    continue
                depths.append((abs(u_w) - rc) - hm[3])  # how far the crest stands into the plug's path
                frees.append(hm[3] - hh[3])  # dimple floor to bump crest, seated
            depth = min(depths)
            free = min(frees) if frees else float("nan")
            ok = depth >= 0.15 and free >= 0.05
            results.append(rule(f"click_engaged_{side.upper()}", ok, depth, 0.15,
                                note=f"{len(depths)} notches: bump crest {depth:.3f} mm into the plug's path (want >= 0.15, "
                                     f"design {p['Notch_H'] - rc:.2f}), seated gap to the dimple {free:.3f} (want >= 0.05)",
                                free=round(free, 4)))
        # material under the socket floor, straight down the plug axis
        fr = geom.pad_frame(p, "R")
        o = geom.apply(fr, (0.0, 0.0, plug_bot - rc - 1e-3))  # the plug axis
        nrm = Vector((fr[0][2], fr[1][2], fr[2][2]))
        if side == "l":
            o, nrm = (-o[0], o[1], o[2]), Vector((-nrm.x, nrm.y, nrm.z))
        hit = mb.ray_cast(Vector(o), -nrm)
        wall = (hit[3] + 1e-3) if hit[0] is not None else float("nan")
        results.append(rule(f"socket_floor_wall_{side.upper()}", wall >= 1.2, wall, 1.2,
                            note="TPU from the socket floor down to the pod's underside, on the plug axis"))

    printer = json.loads((Path(__file__).resolve().parents[3] / "printer" / "ender3-v3se.json").read_text())
    bx, by, bz = printer["build_volume_mm"]
    m = printer["bed_margin_mm"]
    ux, uy, uz = bx - 2 * m, by - 2 * m, bz
    lanes = {}
    for ln in ("sleeve", "horn"):
        lanes.update(json.loads((job / "reports" / f"lane_{ln}.json").read_text())["parts"])
    for name, (vv, _, _) in {**mounts, **horns}.items():
        up = lanes[name]["print_up"]
        ex, ey, ez = rotate_up(vv, up)
        over = max(min(max(ex - ux, ey - uy), max(ey - ux, ex - uy)), ez - uz)
        results.append(rule(f"bed_fit_{name}", over <= 0, over, 0.0,
                            note=f"{ex:.1f} x {ey:.1f} x {ez:.1f} mm with print_up {list(up)}"))
    return results


def main():
    a = bpyutil.args()
    if int(a.p["Mount_Style"]) == 2:
        return finish_report(a, main_pods(a, a.p, a.job_dir))
    p, job = a.p, a.job_dir
    D = geom.derived(p)
    results = []

    sv, st, sb = load(job, "sleeve_print")
    rv, rt, rb = load(job, "ref_frame")
    cv, ct, cb = load(job, "ref_canopy")

    # --- sleeve vs ref_frame (Apple note 6) ---
    inter = sb.overlap(rb)
    g1, w1 = min_dist(samples(rv, rt), sb)
    g2, w2 = min_dist(samples(sv, st), rb)
    gap, where = (g1, w1) if g1 < g2 else (g2, w2)
    results.append(rule("sleeve_frame_gap", gap >= 0.1 and not inter, gap, 0.1,
                        note=f"{len(inter)} intersecting triangle pairs; nominal Clear {D['clear']}; nearest at "
                             f"{[round(c, 2) for c in where]}", intersecting_pairs=len(inter)))

    # --- sleeve and horns vs the mesh canopy (notes 6 and 7), at rest and in the guessed worn position ---
    for ref, label, rule_name in (("ref_canopy", "rest: U drops Canopy_Drop (apple)", "canopy_clearance"),
                                  ("ref_canopy_worn", "WORN: U risen Canopy_Travel = %.1f (EST GUESS)" % p["Canopy_Travel"],
                                   "canopy_clearance_worn")):
        cv, ct, cb = load(job, ref)
        canopy_pts = samples(cv, ct)
        near = {}
        for name in ("sleeve_print", "horn_r", "horn_l"):
            vv, tt, bb = (sv, st, sb) if name == "sleeve_print" else load(job, name)
            g_a, _ = min_dist(canopy_pts, bb)
            g_b, _ = min_dist(samples(vv, tt, n=2), cb)
            near[name] = (min(g_a, g_b), len(bb.overlap(cb)))
        worst = min(near, key=lambda n: near[n][0])
        results.append(rule(rule_name, all(g >= p["Canopy_Gap"] and not k for g, k in near.values()),
                            near[worst][0], p["Canopy_Gap"],
                            note="; ".join(f"{n} {g:.3f} mm, {k} intersecting pairs" for n, (g, k) in near.items())
                                 + f". Canopy stand-in {label}, {p['Canopy_Thick']} thick (EST)"))

    # --- lips vs canopy edge, sideways (note 7) and sleeve ends vs arm joints (note 9) ---
    A, B = D["a"], D["b"]
    lip_u, t_max, hook_t = [], 0.0, 0.0
    for x, y, z in sv:
        t = geom.foot_t(A, B, x, z)
        px, pz = geom.arc_point(A, B, t)
        nx, nz = geom.arc_normal(A, B, t)
        v = (x - px) * nx + (z - pz) * nz
        if v < -p["Frame_Thick"] - 1e-6 and abs(y) > p["Canopy_Width"] / 2.0:  # lips/hooks outside the rails
            lip_u.append(abs(y))
            if v < -p["Frame_Thick"] - D["clear"] - 1e-3:
                hook_t = max(hook_t, abs(t))
        t_max = max(t_max, abs(t))
    lip_gap = min(lip_u) - p["Canopy_Width"] / 2.0
    results.append(rule("lip_canopy_gap", lip_gap >= p["Canopy_Gap"], lip_gap, p["Canopy_Gap"],
                        note=f"lip inner edge at |y| = {min(lip_u):.3f}, canopy edge {p['Canopy_Width'] / 2:.3f}"))
    # hook-free ends (mount style 1): measured from the furthest hook vertex
    if int(p["Mount_Style"]) == 1 and p["Hook_EndRelief"] > 0:
        relief = geom.arc_length(A, B, hook_t, t_max)
        results.append(rule("hook_end_relief", relief >= p["Hook_EndRelief"] - 0.5, relief, p["Hook_EndRelief"],
                            note="arc length at each end with no hook, so a fingertip can lift an end to peel the "
                                 "insert off (measured from the furthest hook vertex)"))
    strain = geom.hook_flex_strain(p)
    results.append(rule("install_flex", True, strain, None, unit="",
                        note=f"ADVISORY estimate: outer wall bends ~{strain:.1%} to pass a {p['Hook_In']} mm hook over "
                             f"the rail (cantilever, Wall {p['Wall']}); hook lead-in {p['Hook_LeadIn']} mm, release "
                             f"chamfer {p['Hook_Release']} mm. No verified TPU 95A limit; the coupon print decides"))
    keep = geom.arc_length(A, B, t_max, math.pi / 2)
    results.append(rule("arm_keepout", keep >= p["Arm_Keepout"], keep, p["Arm_Keepout"],
                        note=f"furthest sleeve point at t = {t_max:.4f} rad; quarter arc {D['quarter']:.2f}"))

    # --- the rail on each side ---
    printed = {"sleeve_print": (sv, (0.0, 1.0, 0.0))}
    lane_horn = json.loads((job / "reports" / "lane_horn.json").read_text())["parts"]
    for side in ("R", "L"):
        name = f"horn_{side.lower()}"
        hv, ht, hb = load(job, name)
        printed[name] = (hv, lane_horn[name]["print_up"])
        loc = to_local(p, side)
        hl = [loc(v) for v in hv]
        sl = [loc(v) for v in sv]
        top, kb = D["pad_top"], D["key_bottom"]

        flip = 1.0 if side == "R" else -1.0  # mirroring back reverses the winding

        def tri_n(t):
            a_, b_, c_ = (Vector(hl[i]) for i in t)
            return (b_ - a_).cross(c_ - a_).normalized() * flip

        z_plate = D["plate_z0"] - 1e-3
        dim_y, dim_r = D["dimple_centre"][1], D["dimple_r"]
        rim = lambda q: math.hypot(q[0], q[1] - dim_y)  # noqa: E731
        fr = geom.pad_frame(p, "R")

        def gap_of(tri_keep, point_keep):
            """Sample the horn's triangles picked by normal, keep the points under the plate that
            point_keep accepts (local frame), and measure them against the world-space sleeve."""
            best = math.inf
            for q in samples(hl, ht, tri_keep):
                if q[2] >= z_plate or not point_keep(q):
                    continue
                w = geom.apply(fr, tuple(q))
                hit = sb.find_nearest(Vector((w[0] * flip, w[1], w[2])))
                if hit[0] is not None:
                    best = min(best, hit[3])
            return best

        off_stop = lambda q: q[1] < D["key_back"] - 0.1  # noqa: E731  (the back end touches the stop)
        side_gap = gap_of(lambda t: abs(tri_n(t).x) > 0.5, off_stop)
        floor_gap = gap_of(lambda t: tri_n(t).z < -0.99, lambda q: off_stop(q) and rim(q) > dim_r + 0.05)
        back_gap = gap_of(lambda t: tri_n(t).y > 0.99, lambda q: q[2] > D["key_bottom"] + 1e-3)
        dimple_gap = gap_of(lambda t: True, lambda q: rim(q) < dim_r - 0.02 and q[2] > D["key_bottom"] + 1e-3)
        rc = p["Rail_Clear"]
        ok = abs(side_gap - rc) <= RAIL_TOL and abs(floor_gap - rc) <= RAIL_TOL
        results.append(rule(f"rail_clearance_{side}", ok, side_gap, rc,
                            note=f"sides {side_gap:.4f}, floor {floor_gap:.4f} (want {rc} +- {RAIL_TOL}); back end on the "
                                 f"stop {back_gap:.4f} and plate on the pad top: contact by design (seated pose)",
                            sides=round(side_gap, 4), floor=round(floor_gap, 4), back_end=round(back_gap, 4)))

        # pad left under the slot: cast down the slot axis between the bump and the stop
        ym = (D["bump_centre"][1] + D["bump_r"] + D["stop_y"]) / 2.0
        o = geom.apply(fr, (0.0, ym, top + 5.0))
        o = Vector((o[0] if side == "R" else -o[0], o[1], o[2]))
        nrm = Vector((fr[0][2] if side == "R" else -fr[0][2], fr[1][2], fr[2][2]))
        hit = sb.ray_cast(o, -nrm)
        floor_z = top + 5.0 - hit[3] if hit[0] is not None else float("nan")
        under = floor_z - D["top_v"]
        hit2 = sb.ray_cast(hit[0] - nrm * 1e-3, -nrm) if hit[0] is not None else (None, None, None, None)
        solid = hit2[3] + 1e-3 if hit2[0] is not None else float("nan")
        results.append(rule(f"pad_under_slot_{side}", under >= 1.0, under, 1.0,
                            note=f"slot floor at local z {floor_z:.4f} (want {D['floor']:.4f}); sleeve top at {D['top_v']:.4f}; "
                                 f"solid TPU under the floor {solid:.3f} mm"))

        # bump and dimple apexes, seated
        bump = [v for v in sl if abs(v[0]) < 1e-3 and abs(v[1] - D["bump_centre"][1]) < 1e-3 and v[2] > D["floor"] + 1e-3]
        dim = [v for v in hl if abs(v[0]) < 1e-3 and v[2] < D["plate_z0"] - 1e-4 and abs(v[1] - dim_y) < dim_r]
        b_apex = max(bump, key=lambda v: v[2])
        d_apex = max(dim, key=lambda v: v[2])
        off = d_apex[1] - b_apex[1]
        ok = abs(off) <= ALIGN_TOL and dimple_gap >= rc
        results.append(rule(f"bump_dimple_{side}", ok, off, ALIGN_TOL,
                            note=f"bump apex y {b_apex[1]:.4f} z {b_apex[2]:.4f}; dimple apex y {d_apex[1]:.4f} z {d_apex[2]:.4f}; "
                                 f"smallest dimple-to-sleeve gap {dimple_gap:.4f} (>= {rc}); the macro's numbers gave "
                                 f"{D['macro_dimple_offset']:.2f} mm offset (fixed: dimple at Click_Pos - Key_EndGap)",
                            dimple_gap=round(dimple_gap, 4)))

    # --- bed fit in the print orientation ---
    printer = json.loads((Path(__file__).resolve().parents[3] / "printer" / "ender3-v3se.json").read_text())
    bx, by, bz = printer["build_volume_mm"]
    m = printer["bed_margin_mm"]
    ux, uy, uz = bx - 2 * m, by - 2 * m, bz
    for name, (verts, up) in printed.items():
        ex, ey, ez = rotate_up(verts, up)
        over = max(min(max(ex - ux, ey - uy), max(ey - ux, ex - uy)), ez - uz)
        results.append(rule(f"bed_fit_{name}", over <= 0, over, 0.0,
                            note=f"{ex:.1f} x {ey:.1f} x {ez:.1f} mm with print_up {list(up)}; usable {ux} x {uy} x {uz}"))

    return finish_report(a, results)


def finish_report(a, results):
    p, job = a.p, a.job_dir
    printer = json.loads((Path(__file__).resolve().parents[3] / "printer" / "ender3-v3se.json").read_text())
    warn = geom.checks(p)[0] + geom.extra_checks(p) + (geom.pod_checks(p) if int(p["Mount_Style"]) == 2 else [])
    passed = all(r["passed"] for r in results) and not warn
    brief = json.loads((Path(__file__).resolve().parent.parent / "brief.json").read_text())
    doc = {
        "schema": "bowsette.fit/1",
        "job": "bowsette-horns-hp",
        "passed": passed,
        "params_overrides": a.set,
        "param_warnings": warn,
        "gate_thresholds": {
            "printer_profile": {"clearance_mm": printer["defaults"]["clearance_mm"], "min_wall_mm": printer["defaults"]["min_wall_mm"],
                                "source": "printer/ender3-v3se.json (rigid PLA, unchanged)"},
            "job_override_tpu95a": {**brief["constraints"],
                                    "source": "brief.json constraints (per-job; read by mesh_check and, through "
                                              "parts.manifest.json, by mate_check)",
                                    "why": "Spec v0.2: 0.05 mm per side is the TPU rail grip and the 1.2 mm lip is three "
                                           "0.4 mm lines. The printer's 0.3 mm is a PLA slide-fit placeholder."},
        },
        "results": results,
    }
    out = job / "reports" / "fit.json"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(doc, indent=1) + "\n")
    print(f"FIT {'PASS' if passed else 'FAIL'} ({out})")
    for r in results:
        print(f"  {'pass' if r['passed'] else 'FAIL'}  {r['rule']:24} {r['value']}  {r['note']}")
    return 0 if passed else 1


if __name__ == "__main__":
    rc = main()
    sys.stdout.flush()
    import os
    os._exit(rc)
