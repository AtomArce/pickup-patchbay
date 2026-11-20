"""tools/tooth_row.py: layout maths, and a real Blender build (skipped without Blender)."""

from __future__ import annotations

import json
import os
import subprocess
from pathlib import Path

import pytest
import trimesh

from tools import tooth_row as tr

BLENDER = "/home/atom/opt/blender-4.2/blender"
TOOL = Path(__file__).resolve().parent.parent / "tools" / "tooth_row.py"


def test_layout_spreads_teeth_evenly_and_staggers():
    up = tr.layout({"n": 4, "arc_deg": [-60, 60], "rim_radius": 44, "heights": 12})
    assert [t["az"] for t in up] == [-60, -20, 20, 60]
    lo = tr.layout({"n": 4, "arc_deg": [-60, 60], "rim_radius": 44, "heights": 12, "stagger": 0.5})
    assert [t["az"] for t in lo] == [-40, 0, 40, 80]


def test_layout_validates_heights_and_printable_tips():
    with pytest.raises(ValueError):
        tr.layout({"n": 3, "arc_deg": [-30, 30], "rim_radius": 44, "heights": [10, 12]})
    t = tr.layout({"n": 6, "arc_deg": [-60, 60], "rim_radius": 43, "heights": 10, "tip_width": 0.2})
    assert t[0]["tip"] == 0.8  # never thinner than a printable tip
    with pytest.raises(ValueError):
        tr.layout({"n": 12, "arc_deg": [-5, 5], "rim_radius": 20, "heights": 5, "tip_width": 3})


@pytest.mark.skipif(not os.access(BLENDER, os.X_OK), reason="needs Blender")
def test_built_row_is_one_watertight_body(tmp_path):
    params = {"name": "CHOMP_teeth_lower", "n": 6, "arc_deg": [-60, 60], "rim_radius": 43, "thickness": 5,
              "z_base": -6, "direction": "up", "heights": [8, 10, 12, 12, 10, 8]}
    out = tmp_path / "lower.stl"
    subprocess.run([BLENDER, "-b", "--factory-startup", "--python", str(TOOL), "--", "--params", json.dumps(params),
                    "--out", str(out)], check=True, capture_output=True, timeout=120)
    m = trimesh.load(out)
    assert m.is_watertight and m.body_count == 1
    assert m.bounds[1][2] == pytest.approx(-6 + 12, abs=0.05)  # tallest tip, pointing up from z_base


@pytest.mark.skipif(not (os.access(BLENDER, os.X_OK) and os.access(tr.CAD_PYTHON, os.X_OK)), reason="needs Blender + b123d venv")
def test_build_cad_imports_the_row_and_its_seat_cutter(tmp_path):
    script = tmp_path / "go.py"
    script.write_text(
        "import json, runpy, bpy\n"
        f"ns = runpy.run_path({str(TOOL)!r})\n"
        "p = {'name': 'CHOMP_teeth_upper', 'n': 4, 'arc_deg': [-55, 55], 'rim_radius': 44, 'thickness': 5,\n"
        "     'z_base': 6, 'direction': 'down', 'heights': [11, 14, 14, 11]}\n"
        f"row, seat = ns['build_cad'](p, {str(tmp_path)!r})\n"
        "print('NAMES', row.name, seat.name)\n")
    r = subprocess.run([BLENDER, "-b", "--factory-startup", "--python", str(script)], capture_output=True, text=True,
                       timeout=300)
    assert "NAMES CHOMP_teeth_upper CHOMP_teeth_upper_seat_cutter" in r.stdout, r.stderr[-800:]
    assert trimesh.load(tmp_path / "CHOMP_teeth_upper.stl").is_watertight
