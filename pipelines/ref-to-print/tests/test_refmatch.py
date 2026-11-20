"""tools/refmatch.py geometry (pure numpy; Blender only for I/O, tested by hand)."""

from __future__ import annotations

import math

import numpy as np
import pytest

from tools import refmatch as rm


def test_matched_camera_puts_the_ball_on_the_head_circle():
    head = {"center_px": [300.0, 260.0], "radius_px": 200.0}
    for cam in ({"az_deg": 35, "el_deg": 10, "lens_mm": 50, "radius_mm": 48},
                {"az_deg": -90, "el_deg": 0, "ortho": True, "radius_mm": 48}):
        c = rm.camera_for(cam, 640, 480, head)
        assert np.allclose(rm.project(c, np.zeros((1, 3)))[0], [300, 260], atol=1e-6)
        # the silhouette radius: a point on the ball's limb, perpendicular to the view
        d = rm.view_dir(cam["az_deg"], cam["el_deg"])
        side = np.cross(d, [0, 0, 1.0])
        side /= np.linalg.norm(side)
        if cam.get("ortho"):
            limb = side * 48
        else:
            dist = c["dist"]
            limb = side * 48 * math.cos(math.asin(48 / dist)) + d * 48 * (48 / dist)
        r = np.linalg.norm(rm.project(c, limb[None])[0] - [300, 260])
        assert r == pytest.approx(200, rel=0.01)


def test_view_direction_conventions():
    assert np.allclose(rm.view_dir(0, 0), [1, 0, 0])  # az 0: camera in front of the face (+X)
    assert np.allclose(rm.view_dir(90, 0), [0, 1, 0])  # az 90: from the left (+Y)
    assert rm.view_dir(0, 30)[2] > 0  # el > 0: from above


def test_raster_and_outline():
    tri = np.array([[[10, 10], [50, 10], [10, 50]]], dtype=float)
    m = rm.raster(tri, 64, 64)
    assert 700 < m.sum() < 900  # about 40*40/2
    e = rm.outline(m, 1)
    assert e.sum() < m.sum() and (e & ~m).sum() == 0


def test_auto_head_ignores_a_chain_on_one_side():
    h, w = 200, 300
    yy, xx = np.mgrid[0:h, 0:w]
    fg = (xx - 100) ** 2 + (yy - 100) ** 2 <= 80 ** 2
    fg |= (yy > 95) & (yy < 105) & (xx > 180) & (xx < 290)  # a chain sticking out to the right
    head = rm.auto_head(fg)
    assert head["radius_px"] == pytest.approx(80, abs=1.5)
    assert head["center_px"][1] == pytest.approx(100, abs=1.5)
