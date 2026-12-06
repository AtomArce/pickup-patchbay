"""Pure-Python geometry for job bowsette-horns-hp. No bpy: it runs in Blender's Python and in pytest.

The first block is a port of the FreeCAD macro's maths (source/airpods_max_headband_sleeve.FCMacro),
kept line for line so the two can be compared. Everything after it is new for the Blender build and
says where it departs from the macro.

Coordinates (world, mm): X across the head (+X is horn_r's side), Y front to back (front = -Y, the
rail opens there), Z up, Z = 0 at the sliding-arm joints. The frame's outer arc is
x = a sin t, z = b cos t, with t = 0 at the top centre.

Pad-local frame (the macro's local_placement): origin on the frame's outer arc at the horn's t,
local x = arc tangent, local y = world Y, local z = outward normal. A profile point (u, v) of the
sleeve maps to local (0, u, v).
"""

from __future__ import annotations

import json
import math
import struct
from pathlib import Path

PARAMS_FILE = Path(__file__).resolve().parent.parent / "params.json"
CUT_EXT = 0.5  # cutters run this far past the faces they open, so no boolean face is coplanar
BUMP_EMBED = 0.2  # the bump cap starts this far below the slot floor, inside the pad
FACET_MARGIN = 0.02  # extra offset so two faceted curves (part and stand-in) still keep the full gap


# --------------------------------------------------------------------------
# Port of the macro (unchanged maths)
# --------------------------------------------------------------------------
def arc_point(a, b, t):
    return (a * math.sin(t), b * math.cos(t))


def arc_tangent(a, b, t):
    tx, tz = a * math.cos(t), -b * math.sin(t)
    n = math.hypot(tx, tz)
    return (tx / n, tz / n)


def arc_normal(a, b, t):
    """Outward unit normal."""
    nx, nz = math.sin(t) / a, math.cos(t) / b
    n = math.hypot(nx, nz)
    return (nx / n, nz / n)


def arc_length(a, b, t0, t1, steps=2000):
    s, h = 0.0, (t1 - t0) / steps
    for i in range(steps):
        tm = t0 + (i + 0.5) * h
        s += math.hypot(a * math.cos(tm), b * math.sin(tm)) * h
    return s


def t_at_length(a, b, s_target):
    """Ellipse parameter t (from the top) whose arc length from the top is s_target."""
    lo, hi = 0.0, math.pi / 2
    for _ in range(60):
        mid = (lo + hi) / 2
        if arc_length(a, b, 0.0, mid, 400) < s_target:
            lo = mid
        else:
            hi = mid
    return (lo + hi) / 2


def sleeve_profile(p):
    """Cross-section of the sleeve as (u, v) points: u front-back, v outward
    from the frame's outer surface. Frame occupies |u|<=W/2, -T<=v<=0."""
    hw = p["Frame_Width"] / 2.0
    c = p["Clear"] + p["Liner"]
    w, t = p["Wall"], p["Frame_Thick"]
    h, ht = p["Hook_In"], p["Hook_Thick"]
    o = hw + c + w
    return [
        (-o, c + w), (o, c + w), (o, -t - c - ht), (hw - h, -t - c - ht),
        (hw - h, -t - c), (hw + c, -t - c), (hw + c, c), (-hw - c, c),
        (-hw - c, -t - c), (-hw + h, -t - c), (-hw + h, -t - c - ht), (-o, -t - c - ht),
    ]


def keepout_profile(p):
    hw = p["Frame_Width"] / 2.0
    c = p["Clear"] + p["Liner"]
    t = p["Frame_Thick"]
    return [(-hw - c, c), (hw + c, c), (hw + c, -t - c), (-hw - c, -t - c)]


def checks(p):
    """Return a list of warnings for parameter combinations that break fit rules."""
    warn = []
    a, b = p["Band_HalfSpan"], p["Band_Rise"]
    quarter = arc_length(a, b, 0.0, math.pi / 2)
    if p["Cover_HalfLen"] > quarter - p["Arm_Keepout"]:
        warn.append("Sleeve reaches within %.1f mm of the sliding arms (limit %.1f). Shorten Cover_HalfLen."
                    % (quarter - p["Cover_HalfLen"], p["Arm_Keepout"]))
    lip_inner = p["Frame_Width"] / 2.0 - p["Hook_In"]
    gap = lip_inner - p["Canopy_Width"] / 2.0
    if gap < p["Canopy_Gap"]:
        warn.append("Lips come within %.2f mm of the canopy edge (want %.1f). Reduce Hook_In." % (gap, p["Canopy_Gap"]))
    if p["Horn_Offset"] + p["Pad_Len"] / 2.0 > p["Cover_HalfLen"]:
        warn.append("Horn pad runs past the sleeve end. Reduce Horn_Offset or Pad_Len.")
    if p["Horn_Offset"] - p["Pad_Len"] / 2.0 < 0:
        warn.append("The two horn pads overlap at the top. Increase Horn_Offset.")
    if p["Rail_TopW"] >= p["Rail_BaseW"]:
        warn.append("Rail_TopW must be narrower than Rail_BaseW for a dovetail.")
    if p["Rail_Depth"] + 1.0 > p["Pad_Height"]:
        warn.append("Rail_Depth leaves under 1 mm of pad below the slot. Raise Pad_Height.")
    if p["Rail_Stop"] + p["Click_Pos"] + p["Click_D"] > p["Pad_Width"]:
        warn.append("Pad_Width too short for the rail stop and click bump.")
    return warn, quarter


# --------------------------------------------------------------------------
# Parameters
# --------------------------------------------------------------------------
def load_params(path=None, overrides=None):
    """params.json -> {name: float}. overrides ({name: value}) replace values, e.g. Band_Rise=95."""
    doc = json.loads(Path(path or PARAMS_FILE).read_text())
    p = {k: float(v["value"]) for k, v in doc["params"].items()}
    for k, v in (overrides or {}).items():
        if k not in p:
            raise KeyError(f"unknown parameter {k}")
        p[k] = float(v)
    return p


def param_tags(path=None):
    doc = json.loads(Path(path or PARAMS_FILE).read_text())
    return {k: v["tag"] for k, v in doc["params"].items()}


def parse_overrides(words):
    """['Band_Rise=95', ...] -> {'Band_Rise': 95.0}."""
    out = {}
    for w in words or []:
        k, _, v = w.partition("=")
        out[k.strip()] = float(v)
    return out


# --------------------------------------------------------------------------
# Arc sampling and frames (new)
# --------------------------------------------------------------------------
def to3d(a, b, t, u, v):
    """Profile point (u, v) at arc parameter t -> world (x, y, z). Same as the macro's to3d."""
    x, z = arc_point(a, b, t)
    nx, nz = arc_normal(a, b, t)
    return (x + v * nx, u, z + v * nz)


def sleeve_ts(p):
    """Ring parameters for the sleeve: Arc_Samples points from -t_end to t_end (the macro's spine)."""
    a, b = p["Band_HalfSpan"], p["Band_Rise"]
    n = max(12, int(p["Arc_Samples"]))
    t_end = t_at_length(a, b, p["Cover_HalfLen"])
    return [-t_end + 2 * t_end * i / (n - 1) for i in range(n)]


def keepout_t(p):
    a, b = p["Band_HalfSpan"], p["Band_Rise"]
    return min(t_at_length(a, b, p["Cover_HalfLen"] + 20.0), math.pi / 2 - 1e-3)


def ref_ts(p):
    """Ring parameters for ref_frame: the sleeve's grid extended by whole steps to +-t_ko, so the
    sleeve and the frame share rings over the sleeve's length (the 0.15 mm gap is then not eaten
    by chords of two different samplings)."""
    ts = sleeve_ts(p)
    dt = ts[1] - ts[0]
    t_ko = keepout_t(p)
    right = list(ts)
    while right[-1] + dt < t_ko:
        right.append(right[-1] + dt)
    right.append(t_ko)
    pos = [t for t in right if t > 1e-12]
    has_zero = any(abs(t) <= 1e-12 for t in right)
    return [-t for t in reversed(pos)] + ([0.0] if has_zero else []) + pos


def rail_width(p):
    """Each frame rail's width: Apple's frame width is outside to outside of the two rails and its
    canopy width is the gap between them."""
    return (p["Frame_Width"] - p["Canopy_Width"]) / 2.0


def rail_profiles(p, corner_pts=8):
    """The two frame rails as rounded rectangles (u, v), CCW, each Frame_Thick tall from v = -T to 0.
    The macro (and this build before 2026-12-01) treated the frame as one solid 44.15 x 6.6 bar; the
    real frame is two rails with the canopy slung between them (Sketchfab section, see params.json)."""
    hw, w, t = p["Frame_Width"] / 2.0, rail_width(p), p["Frame_Thick"]
    r = max(0.0, min(p["Frame_EdgeR"], w / 2.0 - 1e-3, t / 2.0 - 1e-3))
    out = []
    for sign in (-1.0, 1.0):
        u0, u1 = (hw - w, hw) if sign > 0 else (-hw, -hw + w)
        corners = [(u1 - r, -t + r, -90.0), (u1 - r, -r, 0.0), (u0 + r, -r, 90.0), (u0 + r, -t + r, 180.0)]
        pts = []
        for cu, cv, a0 in corners:
            for k in range(corner_pts + 1):
                a = math.radians(a0 + 90.0 * k / corner_pts)
                pts.append((cu + r * math.cos(a), cv + r * math.sin(a)))
        out.append(pts)
    return out


def canopy_profile(p):
    """Stand-in mesh canopy section (u, v), CCW: a parabolic U between the rails' inner bottom
    edges. Its underside drops Canopy_Drop below the frame's bottom (v = -T) at the centre;
    Canopy_Thick thick. Kept 0.5 mm in from the rails so the stand-ins do not overlap."""
    hc = p["Canopy_Width"] / 2.0 - 0.5
    t, drop, th = p["Frame_Thick"], p["Canopy_Drop"], p["Canopy_Thick"]
    n = max(5, int(p["Canopy_Samples"]))
    us = [-hc + 2 * hc * i / (n - 1) for i in range(n)]
    half = p["Canopy_Width"] / 2.0

    def under(u):
        return -t - drop * (1.0 - (u / half) ** 2)

    bottom = [(u, under(u)) for u in us]
    top = [(u, under(u) + th) for u in reversed(us)]
    return bottom + top


def worn_params(p):
    """Parameters for the canopy's worn position: the U rises Canopy_Travel at the centre (EST guess)."""
    return dict(p, Canopy_Drop=max(0.0, p["Canopy_Drop"] - p["Canopy_Travel"]))


def canopy_top(p, u):
    """Top surface of the canopy stand-in at u (rest position for p, worn for worn_params(p))."""
    half = p["Canopy_Width"] / 2.0
    return -p["Frame_Thick"] - p["Canopy_Drop"] * (1.0 - (u / half) ** 2) + p["Canopy_Thick"]


def offset_above_canopy(p, dist, u_limit, n=121):
    """Curve kept `dist` above the canopy's top surface, measured square to the surface (not just
    vertically, which would lose about 15 % on the slopes), sampled for |u| <= u_limit, from +u_limit
    to -u_limit. p decides rest or worn (pass worn_params(p) for the worn U)."""
    half = p["Canopy_Width"] / 2.0
    drop = p["Canopy_Drop"]
    pts = []
    for i in range(4 * n + 1):
        u = -half + 2 * half * i / (4 * n)
        f = canopy_top(p, u)
        df = 2.0 * drop * u / half ** 2
        s = math.hypot(df, 1.0)
        pts.append((u - dist * df / s, f + dist / s))
    pts = [q for q in pts if abs(q[0]) <= u_limit] or [(0.0, canopy_top(p, 0.0) + dist)]

    def at(u):  # interpolate the offset curve at u (it stays a function of u for these slopes)
        seq = sorted(pts)
        if u <= seq[0][0]:
            return seq[0][1]
        if u >= seq[-1][0]:
            return seq[-1][1]
        for (u0, v0), (u1, v1) in zip(seq, seq[1:]):
            if u0 <= u <= u1:
                return v0 + (v1 - v0) * (u - u0) / ((u1 - u0) or 1.0)
        return seq[-1][1]

    us = [u_limit - 2 * u_limit * i / (n - 1) for i in range(n)]
    return [(u, at(u)) for u in us]


def insert_profile(p):
    """Mount style 1 section (u, v): thin caps over the rail tops (Wall thick, Clear above), outer
    walls Clear outside the rails, hooks Hook_In under the rails' OUTER bottom edges (the canopy
    joins the rails at their inner bottom edges), and a body between the rails, Clear from their
    inner faces, whose underside follows the canopy's curve Canopy_Gap above its WORN position."""
    hw, ui = p["Frame_Width"] / 2.0, p["Canopy_Width"] / 2.0
    c = p["Clear"] + p["Liner"]
    w, t, h, ht = p["Wall"], p["Frame_Thick"], p["Hook_In"], p["Insert_Hook_Thick"]
    li, rel = p["Hook_LeadIn"], p["Hook_Release"]
    o, tv = hw + c + w, c + w
    hb, htop, uh = -t - c - ht, -t - c, hw - h
    right = [(o, tv), (o, hb), (uh + li, hb), (uh, hb + li), (uh, htop - rel), (uh + rel, htop),
             (hw + c, htop), (hw + c, c), (ui - c, c)]
    under = offset_above_canopy(worn_params(p), p["Canopy_Gap"] + FACET_MARGIN, ui - c)
    left = [(-u, v) for (u, v) in reversed(right)]
    return right + under + left


def insert_cavity_profile(p, deck_extra=0.2):
    """The hollow inside the insert's body: Insert_Wall in from its sides and curved underside, and
    Insert_Wall + deck_extra under the top (so the cavity's top is not coplanar with the caps' undersides)."""
    ui, c = p["Canopy_Width"] / 2.0, p["Clear"] + p["Liner"]
    iw = p["Insert_Wall"]
    us = ui - c - iw
    top = c + p["Wall"] - iw - deck_extra
    bottom = offset_above_canopy(worn_params(p), p["Canopy_Gap"] + FACET_MARGIN + iw, us)  # from +us to -us
    return [(us, top)] + bottom + [(-us, top)]


# --------------------------------------------------------------------------
# Style 2: two pods with a plug-in socket (6 Dec)
# --------------------------------------------------------------------------
def fillet_polygon(pts, radii, n=6):
    """Round the corners named in `radii` ({index: radius}) of a closed polygon with circular arcs."""
    out = []
    N = len(pts)
    for i, P in enumerate(pts):
        r = radii.get(i, 0.0)
        if r <= 0:
            out.append(P)
            continue
        A, B = pts[i - 1], pts[(i + 1) % N]
        ax, ay = A[0] - P[0], A[1] - P[1]
        bx, by = B[0] - P[0], B[1] - P[1]
        la, lb = math.hypot(ax, ay), math.hypot(bx, by)
        ax, ay, bx, by = ax / la, ay / la, bx / lb, by / lb
        half = math.acos(max(-1.0, min(1.0, ax * bx + ay * by))) / 2.0
        d = min(r / math.tan(half), 0.45 * la, 0.45 * lb)
        r = d * math.tan(half)
        T1 = (P[0] + ax * d, P[1] + ay * d)
        T2 = (P[0] + bx * d, P[1] + by * d)
        mx, my = ax + bx, ay + by
        m = math.hypot(mx, my)
        C = (P[0] + mx / m * r / math.sin(half), P[1] + my / m * r / math.sin(half))
        a1 = math.atan2(T1[1] - C[1], T1[0] - C[0])
        a2 = math.atan2(T2[1] - C[1], T2[0] - C[0])
        da = (a2 - a1 + math.pi) % (2 * math.pi) - math.pi
        out += [(C[0] + r * math.cos(a1 + da * k / n), C[1] + r * math.sin(a1 + da * k / n)) for k in range(n + 1)]
    return out


def pod_profile(p):
    """Style 2 pod section: the insert section, its top outer corners filleted by Mount_Round and
    the outer walls' bottom outer corners by a third of that."""
    prof = insert_profile(p)
    n = len(prof)
    radii = {0: p["Mount_Round"], 1: p["Mount_Round"] / 3, n - 1: p["Mount_Round"], n - 2: p["Mount_Round"] / 3}
    return fillet_polygon(prof, radii)


def s_to_t(p, s):
    """Signed arc length from the top -> arc parameter t."""
    a, b = p["Band_HalfSpan"], p["Band_Rise"]
    return t_at_length(a, b, abs(s)) * (1 if s >= 0 else -1)


def outline(L, W, key=0.0, n=96):
    """Closed plan outline (ds along the arc, u across), an ellipse L x W, egg-shaped by `key`
    (wider towards +ds). CCW."""
    pts = []
    for k in range(n):
        a = 2 * math.pi * k / n
        q = math.cos(a)
        pts.append((L / 2.0 * q, W / 2.0 * math.sin(a) * (1 + key * q)))
    return pts


def offset_outline(pts, d):
    """Move each point of a closed convex CCW outline outward by d along its vertex normal."""
    out, N = [], len(pts)
    for i in range(N):
        (x0, y0), (x1, y1), (x2, y2) = pts[i - 1], pts[i], pts[(i + 1) % N]
        tx, ty = x2 - x0, y2 - y0
        L = math.hypot(tx, ty) or 1.0
        out.append((x1 + d * ty / L, y1 - d * tx / L))
    return out


def halfwidth_fn(pts):
    """u half-width of an outline (symmetric in u) as a function of ds, plus its ds range."""
    upper = sorted((x, abs(y)) for x, y in pts)
    lo, hi = upper[0][0], upper[-1][0]

    def w(ds):
        if ds <= lo or ds >= hi:
            return 0.0
        for (x0, y0), (x1, y1) in zip(upper, upper[1:]):
            if x0 <= ds <= x1:
                return y0 + (y1 - y0) * (ds - x0) / ((x1 - x0) or 1.0)
        return 0.0

    # use the larger |y| at each x (outline points come in +y/-y pairs)
    best = {}
    for x, y in upper:
        best[round(x, 9)] = max(best.get(round(x, 9), 0.0), y)
    upper[:] = sorted(best.items())
    return w, lo, hi


def socket_sections(p, grow=0.0, n=40, top_extra=0.0):
    """Arc-following blocks of the foot and the plug as rings for a loft: [(s, [(u, v), ...]), ...]
    per block. grow = clearance added square to the plan outline and below each floor (the female
    socket); top_extra lifts the top (cutter runs out through the pod top). The plan outlines are
    laid along the arc (ds = arc length), so the walls are radial and open slightly upward, a draft
    that helps the straight push-in."""
    c = p["Clear"] + p["Liner"]
    top = c + p["Wall"]
    foot_bot = top - p["Foot_Depth"]
    plug_bot = foot_bot - p["Plug_Depth"]
    s0 = p["Horn_Offset"]
    blocks = []
    for (L, W, key), (vb, vt) in (((p["Foot_L"], p["Foot_W"], 0.0), (foot_bot - grow, top + top_extra)),
                                  ((p["Plug_L"], p["Plug_W"], p["Plug_Key"]), (plug_bot - grow, foot_bot + 0.3))):
        o = outline(L, W, key)
        if grow:
            o = offset_outline(o, grow)
        w, lo, hi = halfwidth_fn(o)
        rings = []
        for k in range(n):
            q = -math.cos(math.pi * k / (n - 1))  # cluster rings at the rounded ends
            ds = lo + (hi - lo) * (0.5 + 0.47 * q)  # end 3 % short of the tips: no sliver end caps
            hw = max(w(ds), 0.5)
            rings.append((s0 + ds, [(-hw, vb), (hw, vb), (hw, vt), (-hw, vt)]))
        blocks.append(rings)
    return blocks


def pod_checks(p):
    """Style 2 warnings: the foot inside the body, the socket floor above the body's underside."""
    warn = []
    c = p["Clear"] + p["Liner"]
    ui = p["Canopy_Width"] / 2.0 - c
    if p["Foot_W"] / 2.0 + p["Plug_Clear"] + 1.2 > ui:
        warn.append("Foot is too wide for the body between the rails (needs a 1.2 mm wall).")
    if p["Foot_L"] + 2 * p["Mount_EndRound"] + 2 > p["Mount_Len"]:
        warn.append("Pod too short for the foot and its rounded ends.")
    top = c + p["Wall"]
    floor = top - p["Foot_Depth"] - p["Plug_Depth"] - p["Plug_Clear"]
    under = offset_above_canopy(worn_params(p), p["Canopy_Gap"] + FACET_MARGIN, ui)
    edge = p["Plug_W"] / 2.0 * (1 + p["Plug_Key"]) + p["Plug_Clear"]
    lowest_under = max(v for u, v in under if abs(u) <= edge)
    if floor - lowest_under < 1.2:
        warn.append("Socket floor leaves %.2f mm above the body's underside (want 1.2)." % (floor - lowest_under))
    return warn


def hook_flex_strain(p):
    """Rough bending strain in the outer wall when a hook is pushed out by Hook_In to pass the rail:
    a cantilever of length L (cap underside to hook top) and thickness Wall, eps = 3 t d / (2 L^2).
    An estimate for comparing designs, not a verified TPU limit."""
    L = p["Frame_Thick"] + 2 * (p["Clear"] + p["Liner"])
    return 3.0 * p["Wall"] * p["Hook_In"] / (2.0 * L * L)


def pad_frame(p, side="R"):
    """4x4 row-major matrix, pad-local -> world, for the horn pad on `side` ('R' = +X, 'L' = -X).
    The macro's local_placement: columns are tangent, Y, normal, origin."""
    a, b = p["Band_HalfSpan"], p["Band_Rise"]
    return arc_frame(p, t_at_length(a, b, p["Horn_Offset"]) * (1 if side == "R" else -1))


def arc_frame(p, t):
    """4x4 row-major, local -> world, on the frame's outer arc at parameter t (tangent, Y, normal, origin)."""
    a, b = p["Band_HalfSpan"], p["Band_Rise"]
    x, z = arc_point(a, b, t)
    tx, tz = arc_tangent(a, b, t)
    nx, nz = arc_normal(a, b, t)
    return [[tx, 0.0, nx, x], [0.0, 1.0, 0.0, 0.0], [tz, 0.0, nz, z], [0.0, 0.0, 0.0, 1.0]]


def apply(m, pt):
    x, y, z = pt
    return tuple(m[i][0] * x + m[i][1] * y + m[i][2] * z + m[i][3] for i in range(3))


def invert_rigid(m):
    """Inverse of a rotation + translation 4x4 (row-major)."""
    r = [[m[j][i] for j in range(3)] for i in range(3)]
    tr = [m[i][3] for i in range(3)]
    t = [-(r[i][0] * tr[0] + r[i][1] * tr[1] + r[i][2] * tr[2]) for i in range(3)]
    return [r[0] + [t[0]], r[1] + [t[1]], r[2] + [t[2]], [0.0, 0.0, 0.0, 1.0]]


MIRROR_X = [[-1.0, 0, 0, 0], [0, 1.0, 0, 0], [0, 0, 1.0, 0], [0, 0, 0, 1.0]]


# --------------------------------------------------------------------------
# Derived sizes for both lanes (new). All local z values are in the pad-local frame.
# --------------------------------------------------------------------------
def derived(p):
    a, b = p["Band_HalfSpan"], p["Band_Rise"]
    c = p["Clear"] + p["Liner"]
    top_v = c + p["Wall"]
    W = p["Pad_Width"]
    rc = p["Rail_Clear"]
    d = p["Rail_Depth"]
    pad_top = top_v + p["Pad_Height"]
    floor = pad_top - d - rc
    stop_y = W / 2.0 - p["Rail_Stop"]
    key_len = W - p["Rail_Stop"] - p["Key_EndGap"]
    key_front = stop_y - key_len  # seated: the key's back end touches the stop
    bump_y = -W / 2.0 + p["Click_Pos"]
    # Macro: dimple at Click_Pos from the key front. Seated against the stop that lands
    # Key_EndGap (0.3 mm) off the bump, so the dimple moves back by Key_EndGap.
    dimple_from_front = p["Click_Pos"] - p["Key_EndGap"]
    dimple_r = p["Click_D"] / 2.0 + p["Dimple_Extra"]
    return {
        "a": a, "b": b,
        "quarter": arc_length(a, b, 0.0, math.pi / 2),
        "t_end": t_at_length(a, b, p["Cover_HalfLen"]),
        "t_ko": keepout_t(p),
        "t_horn": t_at_length(a, b, p["Horn_Offset"]),
        "clear": c,
        "top_v": top_v,
        "pad_base": top_v - p["Pad_Sink"],
        "pad_top": pad_top,
        "pad_x": p["Pad_Len"] / 2.0,
        "pad_y": W / 2.0,
        "floor": floor,
        "slot_y0": -W / 2.0 - CUT_EXT,
        "stop_y": stop_y,
        "bump_centre": (0.0, bump_y, floor - p["Click_D"] / 2.0 + p["Click_H"]),
        "bump_r": p["Click_D"] / 2.0,
        "bump_zmin": floor - BUMP_EMBED,
        "key_len": key_len,
        "key_front": key_front,
        "key_back": stop_y,
        "key_bottom": pad_top - d,
        "plate_half_x": p["Rail_BaseW"] / 2.0 + p["Key_Plate_Margin"],
        "plate_z0": pad_top,
        "plate_z1": pad_top + p["Key_Plate"],
        "dimple_from_front": dimple_from_front,
        "dimple_centre": (0.0, key_front + dimple_from_front,
                          pad_top - d - p["Click_D"] / 2.0 + p["Click_H"] + p["Dimple_Extra"]),
        "dimple_r": dimple_r,
        "macro_dimple_offset": p["Key_EndGap"],
    }


def male_profile(p):
    """Male dovetail section (x, z) in the pad-local frame, nominal size (no clearance), CCW."""
    D = derived(p)
    ht, hb, top, d = p["Rail_TopW"] / 2.0, p["Rail_BaseW"] / 2.0, D["pad_top"], p["Rail_Depth"]
    return [(-hb, top - d), (hb, top - d), (ht, top), (-ht, top)]


def female_profile(p, ext=CUT_EXT):
    """Female slot section (x, z): the male section grown by Rail_Clear square to every face
    (sides and floor), then carried up `ext` past the pad top so the cutter opens the top. CCW.

    Departs from the macro, which widened the slot by Rail_Clear horizontally at the top and the
    floor but drew the sides through z = top + 0.1: that gave 0.026 mm (horizontal) at the floor
    and 0.098 mm at the neck instead of 0.05 mm everywhere."""
    D = derived(p)
    ht, hb, top, d, rc = p["Rail_TopW"] / 2.0, p["Rail_BaseW"] / 2.0, D["pad_top"], p["Rail_Depth"], p["Rail_Clear"]
    slope = (hb - ht) / d  # dx per mm of depth
    shift = rc * math.hypot(d, hb - ht) / d  # horizontal shift of a side moved rc square to itself

    def half_width(z):  # right side of the grown slot at height z
        return ht + slope * (top - z) + shift

    z0, z1 = top - d - rc, top + ext
    return [(-half_width(z0), z0), (half_width(z0), z0), (half_width(z1), z1), (-half_width(z1), z1)]


def rail_side_gap(p):
    """Perpendicular gap between a male side face and the female side face (should be Rail_Clear)."""
    (mx0, mz0), (mx1, mz1) = male_profile(p)[1], male_profile(p)[2]
    fx, fz = female_profile(p)[1]
    ex, ez = mx1 - mx0, mz1 - mz0
    L = math.hypot(ex, ez)
    return abs((fx - mx0) * ez - (fz - mz0) * ex) / L


def extra_checks(p):
    """Warnings the macro did not have, for the parts this build adds."""
    D = derived(p)
    warn = []
    if D["key_len"] <= 0:
        warn.append("Key length is not positive: Pad_Width too short for Rail_Stop + Key_EndGap.")
    if D["dimple_from_front"] - D["dimple_r"] < 0.5:
        warn.append("Dimple runs off the key front: Click_Pos too small for Key_EndGap.")
    if 2 * D["plate_half_x"] > p["Pad_Len"]:
        warn.append("Key plate is wider than the pad.")
    if int(p.get("Mount_Style", 0)) == 1 and p["Insert_Hook_Thick"] < p["Hook_LeadIn"] + 0.85:
        warn.append("Insert hook too thin for its lead-in chamfer: the tip drops under a 1.2 mm wall.")
    if p["Horn_Tip_D"] < 1.2:
        warn.append("Horn tip is thinner than the 1.2 mm wall gate.")
    s = bump_dimple_slack(p)
    if s["apex_gap"] < p["Rail_Clear"]:
        warn.append("Bump apex comes within %.3f mm of the dimple top." % s["apex_gap"])
    if s["radial_slack"] < p["Rail_Clear"]:
        warn.append("Bump fills the dimple mouth (slack %.3f mm)." % s["radial_slack"])
    return warn


def bump_dimple_slack(p):
    """Seated and aligned: gap from the bump apex to the dimple top, and how much wider the dimple
    is than the bump where the bump enters the key (the key's bottom face)."""
    D = derived(p)
    kb = D["key_bottom"]
    bz, dz = D["bump_centre"][2], D["dimple_centre"][2]
    rb2 = D["bump_r"] ** 2 - (kb - bz) ** 2
    rd2 = D["dimple_r"] ** 2 - (kb - dz) ** 2
    return {"apex_gap": (dz + D["dimple_r"]) - (bz + D["bump_r"]),
            "radial_slack": math.sqrt(max(rd2, 0.0)) - math.sqrt(max(rb2, 0.0))}


# --------------------------------------------------------------------------
# Ellipse foot point and plain mesh writers (new)
# --------------------------------------------------------------------------
def foot_t(a, b, x, z):
    """Arc parameter of the point on the frame's outer arc nearest to (x, z)."""
    def dist2(t):
        px, pz = arc_point(a, b, t)
        return (px - x) ** 2 + (pz - z) ** 2

    n = 720
    best = min(range(n + 1), key=lambda i: dist2(-math.pi + 2 * math.pi * i / n))
    lo = -math.pi + 2 * math.pi * (best - 1) / n
    hi = -math.pi + 2 * math.pi * (best + 1) / n
    for _ in range(80):
        m1, m2 = lo + (hi - lo) / 3, hi - (hi - lo) / 3
        if dist2(m1) < dist2(m2):
            hi = m2
        else:
            lo = m1
    return (lo + hi) / 2


def write_stl(path, verts, tris):
    """Binary STL, float32, no dependence on Blender's exporter (same bytes on 4.2 and 5.2)."""
    out = bytearray(b"bowsette-horns-hp".ljust(80, b" "))
    out += struct.pack("<I", len(tris))
    for i, j, k in tris:
        p0, p1, p2 = verts[i], verts[j], verts[k]
        ux, uy, uz = p1[0] - p0[0], p1[1] - p0[1], p1[2] - p0[2]
        vx, vy, vz = p2[0] - p0[0], p2[1] - p0[1], p2[2] - p0[2]
        nx, ny, nz = uy * vz - uz * vy, uz * vx - ux * vz, ux * vy - uy * vx
        n = math.sqrt(nx * nx + ny * ny + nz * nz) or 1.0
        out += struct.pack("<12fH", nx / n, ny / n, nz / n, *p0, *p1, *p2, 0)
    Path(path).write_bytes(bytes(out))


def canonical(verts, tris):
    """Sort vertices, then triangles (each rotated to start at its lowest index, winding kept), so
    the same geometry always writes the same bytes. Voxel remesh and EXACT booleans do not promise
    an element order from run to run."""
    order = sorted(range(len(verts)), key=lambda i: tuple(verts[i]))
    new = {old: k for k, old in enumerate(order)}
    out = []
    for t in tris:
        a, b, c = (new[i] for i in t)
        m = min(a, b, c)
        out.append((a, b, c) if m == a else (b, c, a) if m == b else (c, a, b))
    return [tuple(verts[i]) for i in order], sorted(out)


def read_stl(path):
    """Binary STL -> (verts, tris) with vertices merged on exact float32 equality."""
    data = Path(path).read_bytes()
    (n,) = struct.unpack_from("<I", data, 80)
    index, verts, tris = {}, [], []
    for f in range(n):
        vals = struct.unpack_from("<12f", data, 84 + 50 * f)
        tri = []
        for k in range(3):
            v = vals[3 + 3 * k: 6 + 3 * k]
            if v not in index:
                index[v] = len(verts)
                verts.append(v)
            tri.append(index[v])
        tris.append(tuple(tri))
    return verts, tris


def write_obj(path, verts, tris):
    """OBJ with shared vertices and no normals or UVs (mesh_check reads it as watertight)."""
    lines = ["# bowsette-horns-hp"]
    lines += ["v %.6f %.6f %.6f" % tuple(v) for v in verts]
    lines += ["f %d %d %d" % (i + 1, j + 1, k + 1) for i, j, k in tris]
    Path(path).write_text("\n".join(lines) + "\n")


if __name__ == "__main__":
    p = load_params()
    warn, quarter = checks(p)
    D = derived(p)
    print("Quarter arc length: %.1f mm" % quarter)
    print("Horn centre at t = %.3f rad" % D["t_horn"])
    print("Warnings:", (warn + extra_checks(p)) or "none")
