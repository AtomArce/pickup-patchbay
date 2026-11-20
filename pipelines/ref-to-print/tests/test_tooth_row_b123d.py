"""tools/tooth_row_b123d.py (skipped unless build123d is installed; trial, 2026-11-20)."""

from __future__ import annotations

import numpy as np
import pytest

pytest.importorskip("build123d")
trimesh = pytest.importorskip("trimesh")

from build123d import export_stl  # noqa: E402

from tools import tooth_row_b123d as tb  # noqa: E402

UP = {"n": 4, "arc_deg": [-55, 55], "rim_radius": 44, "thickness": 5, "z_base": 6, "direction": "down",
      "heights": [11, 14, 14, 11], "tip_width": 1.0, "tip_round": 0.4, "glue_gap": 0.15}


def test_row_is_valid_and_the_seat_has_the_glue_gap(tmp_path):
    row, seat = tb.build(UP)
    assert row.is_valid and seat.is_valid
    export_stl(row, str(tmp_path / "r.stl"), tolerance=0.01)
    export_stl(seat, str(tmp_path / "s.stl"), tolerance=0.01)
    r, s = trimesh.load(tmp_path / "r.stl"), trimesh.load(tmp_path / "s.stl")
    assert r.is_watertight and r.body_count == 1 and s.is_watertight
    strip_pts = r.sample(3000)
    strip_pts = strip_pts[strip_pts[:, 2] > 6.01]  # the strip (upper row: above the tooth bases)
    _, d, _ = trimesh.proximity.closest_point(s, strip_pts)
    assert np.median(d) == pytest.approx(0.15, abs=0.02)
