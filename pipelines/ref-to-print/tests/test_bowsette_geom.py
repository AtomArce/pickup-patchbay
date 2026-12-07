"""Tests for jobs/bowsette-horns-hp/build/geom.py: the macro's maths and the build's derived sizes."""

from __future__ import annotations

import importlib.util
import math
from pathlib import Path

import pytest
import trimesh

JOB = Path(__file__).resolve().parents[1] / "jobs" / "bowsette-horns-hp"
spec = importlib.util.spec_from_file_location("bowsette_geom", JOB / "build" / "geom.py")
geom = importlib.util.module_from_spec(spec)
spec.loader.exec_module(geom)


@pytest.fixture
def p():
    return geom.load_params()


def test_defaults_match_the_spec(p):
    warn, quarter = geom.checks(p)
    assert quarter == pytest.approx(137.7, abs=0.05)
    assert geom.derived(p)["t_horn"] == pytest.approx(0.53, abs=0.005)
    assert warn == []
    assert geom.extra_checks(p) == []


def test_every_param_is_tagged():
    tags = geom.param_tags()
    assert set(tags.values()) <= {"apple", "EST", "design"}
    assert tags["Band_Rise"] == "EST" and tags["Frame_Thick"] == "EST"
    assert tags["Band_HalfSpan"] == "apple"


def test_arc_frame_is_orthonormal_and_on_the_arc(p):
    a, b = p["Band_HalfSpan"], p["Band_Rise"]
    for t in (-1.2, -0.3, 0.0, 0.53, 1.4):
        tx, tz = geom.arc_tangent(a, b, t)
        nx, nz = geom.arc_normal(a, b, t)
        assert tx * nx + tz * nz == pytest.approx(0, abs=1e-12)
        x, z = geom.arc_point(a, b, t)
        assert (x / a) ** 2 + (z / b) ** 2 == pytest.approx(1)
        assert geom.foot_t(a, b, x + 3 * nx, z + 3 * nz) == pytest.approx(t, abs=1e-6)


def test_t_at_length_inverts_arc_length(p):
    a, b = p["Band_HalfSpan"], p["Band_Rise"]
    t = geom.t_at_length(a, b, 95.0)
    assert geom.arc_length(a, b, 0, t) == pytest.approx(95.0, abs=0.01)


def test_pad_frame_is_right_handed_and_mirrors(p):
    m = geom.pad_frame(p, "R")
    x = [m[i][0] for i in range(3)]
    y = [m[i][1] for i in range(3)]
    z = [m[i][2] for i in range(3)]
    cross = [x[1] * y[2] - x[2] * y[1], x[2] * y[0] - x[0] * y[2], x[0] * y[1] - x[1] * y[0]]
    assert cross == pytest.approx(z)
    left = geom.pad_frame(p, "L")
    assert left[0][3] == pytest.approx(-m[0][3]) and left[2][3] == pytest.approx(m[2][3])
    pt = (1.0, 2.0, 3.0)
    back = geom.apply(geom.invert_rigid(m), geom.apply(m, pt))
    assert back == pytest.approx(pt)


def test_rail_clearance_is_square_to_every_face(p):
    assert geom.rail_side_gap(p) == pytest.approx(p["Rail_Clear"], abs=1e-9)
    D = geom.derived(p)
    female, male = geom.female_profile(p), geom.male_profile(p)
    assert male[0][1] - female[0][1] == pytest.approx(p["Rail_Clear"])  # floor
    assert D["floor"] - D["top_v"] >= 1.0  # pad left under the slot


def test_bump_and_dimple_line_up_when_seated(p):
    D = geom.derived(p)
    assert D["dimple_centre"][1] == pytest.approx(D["bump_centre"][1], abs=1e-9)
    assert D["key_back"] == pytest.approx(D["stop_y"])
    assert D["macro_dimple_offset"] == pytest.approx(0.3)  # what the macro's numbers gave
    s = geom.bump_dimple_slack(p)
    assert s["apex_gap"] >= p["Rail_Clear"] and s["radial_slack"] >= p["Rail_Clear"]


def test_ref_grid_contains_the_sleeve_grid(p):
    ts, rs = geom.sleeve_ts(p), geom.ref_ts(p)
    assert len(ts) == int(p["Arc_Samples"])
    for t in ts:
        assert min(abs(t - r) for r in rs) < 1e-9
    assert rs[-1] == pytest.approx(geom.keepout_t(p))
    assert rs == sorted(rs)


def test_band_rise_override(p):
    q = geom.load_params(overrides={"Band_Rise": 95})
    assert q["Band_Rise"] == 95.0
    warn, quarter = geom.checks(q)
    assert warn == [] and quarter > geom.checks(p)[1]
    with pytest.raises(KeyError):
        geom.load_params(overrides={"Band_Ryse": 95})


def test_stl_and_obj_writers_round_trip(tmp_path):
    box = trimesh.creation.box(extents=(2, 3, 4))
    verts, tris = box.vertices.tolist(), box.faces.tolist()
    geom.write_stl(tmp_path / "b.stl", verts, tris)
    geom.write_obj(tmp_path / "b.obj", verts, tris)
    for name in ("b.stl", "b.obj"):
        m = trimesh.load(tmp_path / name, force="mesh")
        assert m.is_watertight and m.volume == pytest.approx(24, rel=1e-6)
    assert math.isclose(trimesh.load(tmp_path / "b.stl").extents[2], 4, rel_tol=1e-6)


def test_canonical_order_is_stable_and_keeps_winding():
    box = trimesh.creation.box(extents=(2, 3, 4))
    v, t = box.vertices.tolist(), box.faces.tolist()
    perm = list(reversed(range(len(v))))
    v2 = [v[i] for i in perm]
    inv = {old: k for k, old in enumerate(perm)}
    t2 = [tuple(inv[i] for i in (f[1], f[2], f[0])) for f in reversed(t)]
    assert geom.canonical(v, t) == geom.canonical(v2, t2)
    cv, ct = geom.canonical(v, t)
    m = trimesh.Trimesh(cv, ct, process=False)
    assert m.is_watertight and m.volume == pytest.approx(24)


def _area(pts):
    return sum(pts[i][0] * pts[(i + 1) % len(pts)][1] - pts[(i + 1) % len(pts)][0] * pts[i][1]
               for i in range(len(pts))) / 2


def test_frame_is_two_rails_with_the_canopy_between(p):
    w = geom.rail_width(p)
    assert w == pytest.approx((44.15 - 30.75) / 2)
    hw = p["Frame_Width"] / 2
    for pts in geom.rail_profiles(p):
        us, vs = [u for u, _ in pts], [v for _, v in pts]
        assert max(us) - min(us) == pytest.approx(w) and max(vs) - min(vs) == pytest.approx(p["Frame_Thick"])
        assert max(abs(u) for u in us) == pytest.approx(hw)
        assert _area(pts) > 0  # CCW
    c = geom.canopy_profile(p)
    assert min(v for _, v in c) == pytest.approx(-p["Frame_Thick"] - p["Canopy_Drop"])
    assert max(abs(u) for u, _ in c) < p["Canopy_Width"] / 2  # stays inside the rails
    assert _area(c) > 0
    # the macro's own lip-to-canopy check and the sleeve's inner walls still clear the rails
    prof = geom.sleeve_profile(p)
    assert min(u for u, v in prof if u > 0) > p["Canopy_Width"] / 2


def test_insert_keeps_the_gap_above_the_worn_canopy_square_to_it(p):
    worn = geom.worn_params(p)
    assert worn["Canopy_Drop"] == pytest.approx(p["Canopy_Drop"] - p["Canopy_Travel"])
    prof = geom.insert_profile(p)
    ui, c = p["Canopy_Width"] / 2, p["Clear"]
    body_under = [q for q in prof if abs(q[0]) <= ui - c + 1e-9 and q[1] < 0]
    half = p["Canopy_Width"] / 2 - 0.5
    canopy = [(u / 50, geom.canopy_top(worn, u / 50)) for u in range(int(-half * 50), int(half * 50) + 1)]
    gap = min(math.dist(a, b) for a in body_under for b in canopy)
    assert gap >= p["Canopy_Gap"]
    # hooks under the rails' OUTER bottom edges only, clear of the rails by Clear
    hooks = [q for q in prof if q[1] < -p["Frame_Thick"] - c - 1e-9 and abs(q[0]) > ui]
    assert min(abs(u) for u, _ in hooks) == pytest.approx(p["Frame_Width"] / 2 - p["Hook_In"])
    assert abs(_area(prof)) > 100  # closed, non-degenerate
    assert geom.extra_checks(p) == []  # hook thick enough for its lead-in


def test_insert_cavity_sits_inside_the_body(p):
    prof, cav = geom.insert_profile(p), geom.insert_cavity_profile(p)
    assert max(abs(u) for u, _ in cav) == pytest.approx(p["Canopy_Width"] / 2 - p["Clear"] - p["Insert_Wall"])
    assert max(v for _, v in cav) < p["Clear"]  # under the deck, and not coplanar with the caps' undersides
    body_min = min(v for u, v in prof if abs(u) < 1e-9)
    cav_min = min(v for u, v in cav if abs(u) < 1e-9)
    assert cav_min - body_min == pytest.approx(p["Insert_Wall"], abs=0.01)


def test_hook_flex_estimate_scales_with_hook_depth(p):
    e = geom.hook_flex_strain(p)
    assert 0 < e < 0.2
    assert geom.hook_flex_strain(dict(p, Hook_In=1.0)) == pytest.approx(e / 2)


def test_pod_defaults_have_no_warnings(p):
    assert int(p["Mount_Style"]) == 2
    assert geom.pod_checks(p) == []


def test_socket_is_the_plug_grown_by_the_clearance(p):
    male = geom.socket_sections(p, grow=0.0)
    female = geom.socket_sections(p, grow=p["Plug_Clear"])
    for mb, fb in zip(male, female):
        assert fb[0][0] < mb[0][0] and fb[-1][0] > mb[-1][0]  # longer along the arc
        assert fb[0][1][0][1] == pytest.approx(mb[0][1][0][1] - p["Plug_Clear"])  # floor lower
    o = geom.outline(p["Plug_L"], p["Plug_W"], p["Plug_Key"])
    grown = geom.offset_outline(o, p["Plug_Clear"])
    gaps = [min(math.dist(a, b) for b in o) for a in grown]
    assert min(gaps) == pytest.approx(p["Plug_Clear"], abs=2e-3)
    # the egg is wider at one end, so the horn only fits one way round
    w = geom.halfwidth_fn(o)[0]
    assert w(3.0) > w(-3.0) * 1.2


def test_foot_top_is_the_pod_top(p):
    top = p["Clear"] + p["Wall"]
    foot = geom.socket_sections(p, grow=0.0)[0]
    assert all(sec[2][1] == pytest.approx(top) for _, sec in foot)


def test_fillet_rounds_only_the_named_corners():
    sq = [(0, 0), (10, 0), (10, 10), (0, 10)]
    out = geom.fillet_polygon(sq, {2: 2.0}, n=4)
    assert len(out) == 3 + 5
    assert all(math.hypot(x - 8, y - 8) == pytest.approx(2.0) for x, y in out[2:7])


def test_pod_section_follows_the_rail(p):
    prof = geom.pod_profile(p)
    hw, c, R = p["Frame_Width"] / 2, p["Clear"], p["Frame_EdgeR"]
    # the shell's outer top corner is concentric with the rail's (centre hw - R, -R)
    corner = [q for q in prof if q[0] > hw - R + 0.1 and q[1] > -R + 0.1]
    radii = [r for r in (math.hypot(u - (hw - R), v + R) for u, v in corner) if r > R + c + 0.5]  # outer surface
    assert min(radii) >= R + c + p["Wall"] - 1e-6 and max(radii) <= R + c + p["Insert_Hook_Thick"] + 1e-6
    # the hook tip leaves room for its lead-in before the rail's rounded corner
    tip = min(u for u, v in prof if v < -p["Frame_Thick"] - c - 1e-6 and u > 0)
    assert tip <= hw - R - p["Hook_LeadIn"] - 0.2 + 1e-9


def test_slide_socket_has_lips_over_the_locked_foot(p):
    q = dict(p, Lock_Style=1)
    foot = geom.lock_blocks(q, False)[0]
    pocket = geom.lock_blocks(q, True)[0]
    assert len({len(sec) for _, sec in pocket}) == 1  # one loft, the same point count on every ring
    s_lock = q["Horn_Offset"] + q["Foot_L"] / 2 - q["Slide_Len"] / 2  # middle of the held length
    s_f, f = min(pocket, key=lambda r: abs(r[0] - s_lock))
    w = geom.halfwidth_fn(geom.outline(q["Foot_L"], q["Foot_W"]))[0]
    foot_bottom_half = w(s_f - q["Horn_Offset"]) + q["Dove"]  # the horn's foot at the same station
    top = q["Clear"] + q["Wall"]
    (u4, v4), (u5, v5) = f[4], f[5]  # the pocket's right wall around the pod top
    lip_opening_half = u4 + (u5 - u4) * (top - v4) / (v5 - v4)
    floor_half = f[3][0]
    assert lip_opening_half < foot_bottom_half < floor_half  # undercut: the foot cannot lift out
    for s_b, u_b, _, r, h in geom.slide_bumps(q):  # bumps outside the locked foot, beside the slot
        ds = s_b - q["Horn_Offset"]
        assert (ds / (q["Foot_L"] / 2)) ** 2 + (u_b / (q["Foot_W"] / 2 + q["Dove"])) ** 2 > 1
    lo, hi = geom.pod_span(q)
    assert lo < pocket[0][0] - 3 and hi > foot[-1][0] + 3  # the pocket stays inside the pod


def test_twist_tabs_sit_under_the_lip(p):
    d = geom.twist_dims(dict(p, Lock_Style=2))
    assert d["plug_bot"] < d["tab_z0"] < d["foot_bot"] - p["Tab_H"]
    assert d["rs"] > d["rf"] > d["rp"] + p["Tab_L"]


def test_click_notches_bite_the_plug_and_clear_seated(p):
    q = dict(p, Lock_Style=3)
    c = q["Clear"] + q["Liner"]
    foot_bot = c + q["Wall"] - q["Foot_Depth"]
    notches = geom.click_notches(q)
    assert len(notches) == 2 and notches[0][1] == -notches[1][1]  # one each side, mirrored across the band
    for s, u, v, r, u_w in notches:
        crest = abs(u) - r  # how far in from the centre line the bump reaches
        plug_side = abs(u_w) - q["Plug_Clear"]
        assert crest < plug_side - 0.15  # the plug must spread the bump going in
        assert crest - (abs(u) - r - q["Notch_Extra"]) >= 0.05  # the dimple floor sits clear of the crest
        assert foot_bot - q["Plug_Depth"] < v - r and v + r < foot_bot  # the bump stays on the plug's wall
        assert abs(s - q["Horn_Offset"]) < q["Plug_L"] / 2
    assert not [w for w in geom.pod_checks(q) if "Notch" in w]
