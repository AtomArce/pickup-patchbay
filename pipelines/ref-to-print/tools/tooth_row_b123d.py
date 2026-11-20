"""Parametric tooth row in build123d (exact BREP CAD): the same parameters as tools/tooth_row.py.

Trial (Atom, 2026-11-20): does a CAD kernel make better tooth rows than Blender meshes? What it adds:
  * exact solids and booleans (no mesh-boolean failures), and a true fillet on each tooth tip;
  * the matching glue-seat cutter: the strip grown by `glue_gap` (and sunk `seat_depth` into the plate),
    so the seat's clearance is exact by construction, not measured afterwards.

    python tools/tooth_row_b123d.py --params p.json --out teeth.stl [--seat seat_cutter.stl] [--step teeth.step]

Extra params on top of tools/tooth_row.py: tip_round (fillet radius on the tip edges, mm, default 0.4),
glue_gap (default 0.15), seat_depth (how far the strip sits in the plate's recess, default = strip_height).
Frame: mm, Z up, the mouth faces +X, azimuth round +Z from +X.
"""

from __future__ import annotations

import argparse
import json
import math
from pathlib import Path

from build123d import Axis, Location, Plane, Polygon, Pos, Rot, Solid, export_step, export_stl, extrude, fillet

if __package__:
    from tools.tooth_row import layout, strip_span
else:  # run as a script
    import sys

    sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
    from tools.tooth_row import layout, strip_span


def band(r_in: float, r_out: float, z0: float, z1: float, a0: float, a1: float) -> Solid:
    """Annular sector: radius r_in..r_out, height z0..z1, azimuth a0..a1 (degrees)."""
    h = z1 - z0
    outer = Solid.make_cylinder(r_out, h, Plane.XY.offset(z0), angle=a1 - a0)
    inner = Solid.make_cylinder(r_in, h, Plane.XY.offset(z0), angle=a1 - a0)
    return (outer - inner).rotate(Axis.Z, a0)


def tooth(t: dict, r_in: float, r_out: float, sign: float, tip_round: float) -> Solid:
    """Trapezoid (base -> flat tip) in the tangent plane, extruded radially r_in..r_out, tip edges filleted."""
    hb, ht, h = t["base"] / 2.0, t["tip"] / 2.0, t["height"]
    # profile in the YZ plane at x = r_in: (y tangent, z along the tip direction); sunk 0.5 into the strip
    pts = [(-hb, -0.5 * sign), (hb, -0.5 * sign), (ht, h * sign), (-ht, h * sign)]
    prof = Polygon(*pts, align=None)
    sol = extrude(Plane.YZ.offset(r_in) * prof, amount=r_out - r_in)
    if tip_round > 0:
        tip_z = h * sign
        edges = [e for e in sol.edges() if abs(e.center().Z - tip_z) < 1e-6 or
                 (abs(e.center().Z - tip_z) < h * 0.05 and e.length < t["tip"] * 1.5)]
        r = min(tip_round, t["tip"] / 2.0 - 0.05)
        if edges and r > 0.05:
            sol = fillet(edges, radius=r)
    return sol.rotate(Axis.Z, t["az"])


def build(p: dict) -> tuple[Solid, Solid]:
    """(teeth row solid, glue-seat cutter solid) in mm."""
    sign = -1.0 if p.get("direction", "down") == "down" else 1.0
    r_out, th, zb = float(p["rim_radius"]), float(p["thickness"]), float(p["z_base"])
    r_in = r_out - th
    sh = float(p.get("strip_height", 3.0))
    teeth = layout(p)
    a0, a1 = strip_span(p, teeth)
    z_far = zb - sign * sh  # the strip lies on the side away from the tips
    strip = band(r_in, r_out, min(zb, z_far), max(zb, z_far), a0, a1)
    row = strip
    for t in teeth:
        row = row + tooth(t, r_in, r_out, sign, float(p.get("tip_round", 0.4))).moved(Location((0, 0, zb)))
    gap = float(p.get("glue_gap", 0.15))
    depth = float(p.get("seat_depth", sh))
    g_deg = math.degrees(gap / r_in)
    # cutter: the strip grown by the gap on every side, from the tooth base (zb) back `depth` + gap
    zc0, zc1 = sorted((zb, zb - sign * (depth + gap)))
    seat = band(r_in - gap, r_out + gap, zc0, zc1, a0 - g_deg, a1 + g_deg)
    return row, seat


def main() -> None:
    ap = argparse.ArgumentParser(prog="tooth_row_b123d")
    ap.add_argument("--params", required=True, help="JSON file or inline JSON (same as tools/tooth_row.py)")
    ap.add_argument("--out", required=True, help="teeth STL (mm)")
    ap.add_argument("--seat", help="glue-seat cutter STL (subtract it from the mouth plate)")
    ap.add_argument("--step", help="also write the teeth as STEP (exact CAD)")
    a = ap.parse_args()
    p = json.loads(a.params) if a.params.strip().startswith("{") else json.loads(Path(a.params).read_text())
    row, seat = build(p)
    export_stl(row, a.out, tolerance=0.01, angular_tolerance=0.1)
    if a.seat:
        export_stl(seat, a.seat, tolerance=0.01, angular_tolerance=0.1)
    if a.step:
        export_step(row, a.step)
    print(f"TOOTH_ROW_B123D {p.get('name', 'teeth')} n={p['n']} volume={row.volume:.1f} valid={row.is_valid}")


if __name__ == "__main__":
    main()
