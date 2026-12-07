"""Lane A: the TPU sleeve with both horn pads (sleeve_print) and the stand-in headband (ref_frame, ref_canopy).

    /Applications/Blender.app/Contents/MacOS/Blender -b --factory-startup --python build/sleeve.py -- \
        [--params params.json] [--job-dir .] [--set Band_Rise=95 ...]

Writes parts/sleeve_print.stl, parts/ref_frame.stl, parts/ref_canopy.stl, form/*.obj, build/*.blend and reports/lane_sleeve.json.

How it is built (the macro's maths from geom.py, Blender in place of FreeCAD's Part workbench):
1. Loft: the macro's C-profile is placed at every ring parameter (geom.sleeve_ts, Arc_Samples
   rings from -t_end to +t_end), quads join the rings and the two ends are capped with one n-gon
   each. That is watertight by construction; no sweep or boolean is involved. The stand-ins are
   lofted the same way on geom.ref_ts, which shares the sleeve's rings: ref_frame is the two rails
   (geom.rail_profiles, two shells in one part) and ref_canopy the mesh's U (geom.canopy_profile).
2. Pad (right, in the macro's local frame): a box, x +-Pad_Len/2, y +-Pad_Width/2, z from
   top_v - Pad_Sink to top_v + Pad_Height. EXACT difference of the female slot (geom.female_profile:
   the male section grown Rail_Clear square to every face), open at the front, closed by Rail_Stop
   at the back. EXACT union of the click bump: a spherical cap with its pole on the slot axis,
   embedded 0.2 mm into the floor. EXACT difference of a keepout grown 0.3 mm outward, so the
   pad's underside ends inside the sleeve wall (no face of the pad lies on the sleeve's inner face).
3. Left pad: the right pad mirrored across X = 0. sleeve_print = sleeve UNION pad_R UNION pad_L.
"""

from __future__ import annotations

import math
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import bmesh  # noqa: E402

import bpyutil  # noqa: E402
import geom  # noqa: E402

KEEPOUT_GROW = 0.3  # the pad cut stops this far outside the sleeve's inner face (inside its wall)
BUMP_SEGMENTS, BUMP_RINGS = 32, 12


def loft(name, profile, ts, a, b):
    """Rings of profile (u, v) at each t, quads between rings, n-gon caps. Watertight, outward normals."""
    return loft_many(name, [profile], ts, a, b)


def loft_many(name, profiles, ts, a, b):
    """One object holding a separate lofted shell per profile (e.g. the two frame rails)."""
    bm = bmesh.new()
    for profile in profiles:
        _loft_into(bm, profile, ts, a, b)
    bmesh.ops.recalc_face_normals(bm, faces=bm.faces[:])
    ob = bpyutil.object_from_bmesh(name, bm)
    bm.free()
    return ob


def _loft_into(bm, profile, ts, a, b):
    rings = [[bm.verts.new(geom.to3d(a, b, t, u, v)) for (u, v) in profile] for t in ts]
    n = len(profile)
    for r0, r1 in zip(rings, rings[1:]):
        for i in range(n):
            j = (i + 1) % n
            bm.faces.new((r0[i], r0[j], r1[j], r1[i]))
    bm.faces.new(rings[0])
    bm.faces.new(list(reversed(rings[-1])))


def local_prism(name, section_xz, y0, y1, frame):
    """Prism of a (x, z) section from y0 to y1 in the pad-local frame, mapped to world."""
    bm = bmesh.new()
    f0 = [bm.verts.new(geom.apply(frame, (x, y0, z))) for x, z in section_xz]
    f1 = [bm.verts.new(geom.apply(frame, (x, y1, z))) for x, z in section_xz]
    n = len(section_xz)
    for i in range(n):
        j = (i + 1) % n
        bm.faces.new((f0[i], f0[j], f1[j], f1[i]))
    bm.faces.new(f0)
    bm.faces.new(list(reversed(f1)))
    bmesh.ops.recalc_face_normals(bm, faces=bm.faces[:])
    ob = bpyutil.object_from_bmesh(name, bm)
    bm.free()
    return ob


def spherical_cap(name, centre, r, zmin, frame):
    """Sphere of radius r cut flat at local z = zmin, pole exactly at centre + (0, 0, r)."""
    cx, cy, cz = centre
    th_max = math.acos(max(-1.0, min(1.0, (zmin - cz) / r)))
    bm = bmesh.new()
    apex = bm.verts.new(geom.apply(frame, (cx, cy, cz + r)))
    rings = []
    for k in range(1, BUMP_RINGS + 1):
        th = th_max * k / BUMP_RINGS
        z = cz + r * math.cos(th)
        rr = r * math.sin(th)
        rings.append([bm.verts.new(geom.apply(frame, (cx + rr * math.cos(2 * math.pi * s / BUMP_SEGMENTS),
                                                      cy + rr * math.sin(2 * math.pi * s / BUMP_SEGMENTS), z)))
                      for s in range(BUMP_SEGMENTS)])
    S = BUMP_SEGMENTS
    for s in range(S):
        bm.faces.new((apex, rings[0][s], rings[0][(s + 1) % S]))
    for r0, r1 in zip(rings, rings[1:]):
        for s in range(S):
            bm.faces.new((r0[s], r1[s], r1[(s + 1) % S], r0[(s + 1) % S]))
    bm.faces.new(list(reversed(rings[-1])))
    bmesh.ops.recalc_face_normals(bm, faces=bm.faces[:])
    ob = bpyutil.object_from_bmesh(name, bm)
    bm.free()
    return ob


def build_pad(p, D, frame):
    px, py = D["pad_x"], D["pad_y"]
    box = [(-px, D["pad_base"]), (px, D["pad_base"]), (px, D["pad_top"]), (-px, D["pad_top"])]
    pad = local_prism("pad_R", box, -py, py, frame)
    slot = local_prism("slot", geom.female_profile(p), D["slot_y0"], D["stop_y"], frame)
    bpyutil.boolean(pad, slot, "DIFFERENCE")
    bump = spherical_cap("bump", D["bump_centre"], D["bump_r"], D["bump_zmin"], frame)
    bpyutil.boolean(pad, bump, "UNION")
    return pad


def ts_between(p, s0, s1, n):
    """n ring parameters from arc length s0 to s1 (signed, from the top)."""
    a, b = p["Band_HalfSpan"], p["Band_Rise"]
    sgn = lambda s: geom.t_at_length(a, b, abs(s)) * (1 if s >= 0 else -1)  # noqa: E731
    return [sgn(s0 + (s1 - s0) * i / (n - 1)) for i in range(n)]


def build_insert_body(p, D):
    """Mount style 1: loft the insert section, hollow the body, and remove the hooks over the last
    Hook_EndRelief of arc at each end (an end can then be lifted to peel the insert off)."""
    body = loft("sleeve", geom.insert_profile(p), geom.sleeve_ts(p), D["a"], D["b"])
    inner = p["Cover_HalfLen"] - p["Insert_Wall"]
    n = max(12, int(p["Arc_Samples"]))
    cavity = loft("cavity", geom.insert_cavity_profile(p), ts_between(p, -inner, inner, n), D["a"], D["b"])
    bpyutil.boolean(body, cavity, "DIFFERENCE")
    hw, c = p["Frame_Width"] / 2.0, p["Clear"] + p["Liner"]
    o = hw + c + p["Wall"]
    v_top = -p["Frame_Thick"] - c + 0.2  # 0.2 above the hooks' top face: no coplanar cut
    v_bot = -p["Frame_Thick"] - c - p["Insert_Hook_Thick"] - 0.5
    u0 = hw - p["Hook_In"] - 0.5
    sides = [[(u0, v_bot), (o + 0.5, v_bot), (o + 0.5, v_top), (u0, v_top)],
             [(-o - 0.5, v_bot), (-u0, v_bot), (-u0, v_top), (-o - 0.5, v_top)]]
    L, R = p["Cover_HalfLen"], p["Hook_EndRelief"]
    if R > 0:
        for s0, s1 in ((L - R, L + 3.0), (-L - 3.0, -L + R)):
            cut = loft_many("relief", sides, ts_between(p, s0, s1, 8), D["a"], D["b"])
            bpyutil.boolean(body, cut, "DIFFERENCE")
    return body


arc_rings = bpyutil.arc_rings


def build_pod(p, D):
    """Style 2: the right pod. Loft the filleted pod section along Mount_Len of arc centred on
    Horn_Offset, round its end edges, remove the hooks over Hook_EndRelief at each end, and cut the
    socket (foot pocket + keyed plug hole, both grown by Plug_Clear, run out through the top)."""
    s_lo, s_hi = geom.pod_span(p)
    L = s_hi - s_lo
    n = max(24, int(L / 1.0))
    ss = [s_lo + L * i / (n - 1) for i in range(n)]
    prof = geom.pod_profile(p)
    pod = bpyutil.loft_rings("mount_r", arc_rings(p, lambda s: prof, ss), end_bevel=p["Mount_EndRound"])
    hw, c = p["Frame_Width"] / 2.0, p["Clear"] + p["Liner"]
    o = hw + c + p["Wall"]
    v_top = -p["Frame_Thick"] - c + 0.2
    v_bot = -p["Frame_Thick"] - c - p["Insert_Hook_Thick"] - 0.5
    u0 = geom.pod_hook_tip(p) - 0.5  # the rail-shaped hook's tip sits further in than Hook_In
    R_rail = max(0.0, min(p["Frame_EdgeR"], geom.rail_width(p) / 2 - 1e-3, p["Frame_Thick"] / 2 - 1e-3))
    v_top = -p["Frame_Thick"] + R_rail - 0.5  # crosses the shell's rounded inside steeply (about 77 deg). A cut
    # level with the hook top (as for style 1) grazed it and left a 0.004 mm skin; one at the corner's centre
    # height lands on the row of vertices where the arc meets the straight wall
    sides = [[(u0, v_bot), (o + 0.5, v_bot), (o + 0.5, v_top), (u0, v_top)],
             [(-o - 0.5, v_bot), (-u0, v_bot), (-u0, v_top), (-o - 0.5, v_top)]]
    R = p["Hook_EndRelief"]
    for a0, a1 in ((s_hi - R, s_hi + 3), (s_lo - 3, s_lo + R)):
        rs = [a0 + (a1 - a0) * i / 5 for i in range(6)]
        for k, sec in enumerate(sides):
            cut = bpyutil.loft_rings(f"relief{k}", arc_rings(p, lambda s, sec=sec: sec, rs))
            bpyutil.boolean(pod, cut, "DIFFERENCE")
    lock = int(p.get("Lock_Style", 0))
    if lock == 2:
        cut_twist(p, pod)
        return pod
    for k, block in enumerate(geom.lock_blocks(p, female=True, avoid=ss)):
        secs = dict(block)
        cut = bpyutil.loft_rings(f"socket{k}", arc_rings(p, lambda s, secs=secs: secs[s], [s for s, _ in block]))
        if lock == 3 and k == 1:  # click bumps: taken out of the plug cutter, so the pod still gets one cut per
            # block. Unioning spheres onto the cut pod re-meshed a near-degenerate pocket-floor edge into a 4-face edge
            for j, (sn, u, v, r, _) in enumerate(geom.click_notches(p)):
                sph = bpyutil.sphere_local(f"notch{j}", (0.0, u, v), r, geom.arc_frame(p, geom.s_to_t(p, sn)))
                bpyutil.boolean(cut, sph, "DIFFERENCE")
        bpyutil.boolean(pod, cut, "DIFFERENCE")
    if lock == 1:  # floor bumps either side of the slot, just behind the locked foot's edge
        for k, (sb, u, vf, r, h) in enumerate(geom.slide_bumps(p)):
            fr = geom.arc_frame(p, geom.s_to_t(p, sb))
            bump = spherical_cap(f"bump{k}", (0.0, u, vf - (r - h)), r, vf - 0.2, fr)
            bpyutil.boolean(pod, bump, "UNION")
    return pod


def cut_twist(p, pod):
    """Lock 2, straight along the horn's normal: a flat round seat (raised where the pod top curves
    away), the foot pocket, the plug hole, two entry slots and two lock channels Twist_Deg long."""
    fr = geom.pad_frame(p, "R")
    d = geom.twist_dims(p)
    g = p["Plug_Clear"]
    seat = bpyutil.cylinder_local("seat", d["rs"], d["top"] - 1.5, d["top"], fr)
    bpyutil.boolean(pod, seat, "UNION")
    cutters = [bpyutil.cylinder_local("pocket", d["rf"] + g, d["foot_bot"] - g, d["top"] + 0.6, fr),
               bpyutil.cylinder_local("plughole", d["rp"] + g, d["plug_bot"] - g, d["foot_bot"] + 0.3, fr)]
    half = math.degrees(math.asin((p["Tab_W"] / 2.0 + g) / d["rp"]))
    z0 = d["tab_z0"]
    for a in (0.0, 180.0):
        # the slot overlaps the channel by half a tab and is 0.1 mm / 0.5 deg bigger, so no faces coincide
        cutters.append(bpyutil.sector_local(f"slot{a:.0f}", d["rp"] - 0.5, d["rp"] + p["Tab_L"] + g + 0.1,
                                            z0 + p["Tab_H"] / 2, d["foot_bot"] + 0.3, a - half - 0.5, a + half + 0.5, fr))
        cutters.append(bpyutil.sector_local(f"chan{a:.0f}", d["rp"] - 0.5, d["rp"] + p["Tab_L"] + g,
                                            z0 - g, z0 + p["Tab_H"] + g, a - half, a + p["Twist_Deg"] + half, fr))
    for cut in cutters:
        bpyutil.boolean(pod, cut, "DIFFERENCE")


def main_pods(a, p, D, warn):
    warn = warn + geom.pod_checks(p)
    for w in warn:
        print("POD WARNING:", w)
    pod = build_pod(p, D)
    vr, tr = bpyutil.triangles(pod)
    vl, tl = bpyutil.mirror_x(vr, tr)
    ref = loft_many("ref_frame", geom.rail_profiles(p), geom.ref_ts(p), D["a"], D["b"])
    rv, rt = bpyutil.triangles(ref)
    canopy = loft("ref_canopy", geom.canopy_profile(p), geom.ref_ts(p), D["a"], D["b"])
    cv, ct = bpyutil.triangles(canopy)
    worn = loft("ref_canopy_worn", geom.canopy_profile(geom.worn_params(p)), geom.ref_ts(p), D["a"], D["b"])
    wv, wt = bpyutil.triangles(worn)
    parts = {
        "mount_r": bpyutil.write_part(a.job_dir, "mount_r", vr, tr, print_up=(0.0, 1.0, 0.0)),
        "mount_l": bpyutil.write_part(a.job_dir, "mount_l", vl, tl, print_up=(0.0, 1.0, 0.0)),
        "ref_frame": bpyutil.write_part(a.job_dir, "ref_frame", rv, rt),
        "ref_canopy": bpyutil.write_part(a.job_dir, "ref_canopy", cv, ct),
        "ref_canopy_worn": bpyutil.write_part(a.job_dir, "ref_canopy_worn", wv, wt),
    }
    notes = ["Mount_Style 2: two mirrored pods, socket for a plug-in horn",
             "mount print_up +Y: on its side, front edge down",
             "ref_* are stand-ins, not for print"] + [f"warning: {w}" for w in warn]
    bpyutil.write_lane_report(a.job_dir, "sleeve", parts, p, notes)


def grown_keepout(p, D):
    hw, c, t = p["Frame_Width"] / 2.0, D["clear"], p["Frame_Thick"]
    prof = [(-hw - c, c + KEEPOUT_GROW), (hw + c, c + KEEPOUT_GROW), (hw + c, -t - c - 1.0), (-hw - c, -t - c - 1.0)]
    ts = [t_ for t_ in geom.sleeve_ts(p) if t_ > 0]
    return loft("keepout", prof, ts, D["a"], D["b"])


def main():
    a = bpyutil.args()
    p = a.p
    D = geom.derived(p)
    bpyutil.empty_scene()
    warn = geom.checks(p)[0] + geom.extra_checks(p)
    for w in warn:
        print("SLEEVE WARNING:", w)

    style = int(p["Mount_Style"])
    if style == 2:
        return main_pods(a, p, D, warn)
    if style == 1:
        sleeve = build_insert_body(p, D)
        pad_r = build_pad(p, D, geom.pad_frame(p, "R"))  # sits on the deck; no rails under it
    else:
        sleeve = loft("sleeve", geom.sleeve_profile(p), geom.sleeve_ts(p), D["a"], D["b"])
        pad_r = build_pad(p, D, geom.pad_frame(p, "R"))
        bpyutil.boolean(pad_r, grown_keepout(p, D), "DIFFERENCE")
    vr, tr = bpyutil.triangles(pad_r)
    vl, tl = bpyutil.mirror_x(vr, tr)
    pad_l = bpyutil.object_from_pydata("pad_L", vl, tl)
    bpyutil.boolean(sleeve, pad_r, "UNION")
    bpyutil.boolean(sleeve, pad_l, "UNION")
    sv, st = bpyutil.triangles(sleeve)

    ref = loft_many("ref_frame", geom.rail_profiles(p), geom.ref_ts(p), D["a"], D["b"])
    rv, rt = bpyutil.triangles(ref)
    canopy = loft("ref_canopy", geom.canopy_profile(p), geom.ref_ts(p), D["a"], D["b"])
    cv, ct = bpyutil.triangles(canopy)
    worn = loft("ref_canopy_worn", geom.canopy_profile(geom.worn_params(p)), geom.ref_ts(p), D["a"], D["b"])
    wv, wt = bpyutil.triangles(worn)

    parts = {
        "sleeve_print": bpyutil.write_part(a.job_dir, "sleeve_print", sv, st, print_up=(0.0, 1.0, 0.0)),
        "ref_frame": bpyutil.write_part(a.job_dir, "ref_frame", rv, rt),
        "ref_canopy": bpyutil.write_part(a.job_dir, "ref_canopy", cv, ct),
        "ref_canopy_worn": bpyutil.write_part(a.job_dir, "ref_canopy_worn", wv, wt),
    }
    notes = [f"Mount_Style {style}: " + ("insert (body between the rails, caps, outer hooks)" if style == 1
                                          else "spec v0.2 sleeve around the frame"),
             "ref_canopy_worn: the canopy risen Canopy_Travel (EST guess) as when worn",
             "sleeve_print print_up +Y: flat, arc on the bed, front edge (-Y) down (spec v0.2, Printing)",
             "ref_frame (two rails) and ref_canopy (mesh U) are stand-ins, not for print"] + [f"warning: {w}" for w in warn]
    bpyutil.write_lane_report(a.job_dir, "sleeve", parts, p, notes)


if __name__ == "__main__":
    main()
