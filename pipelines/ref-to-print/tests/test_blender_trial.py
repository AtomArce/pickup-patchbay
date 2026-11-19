"""Tests for checks/blender_trial.py: all-pass, a bad form part, a wrong reference, missing input."""

from __future__ import annotations

import json
import shutil
from pathlib import Path

import pytest
import trimesh
from PIL import Image, ImageDraw

from checks import blender_trial
from gen.common import part, save_parts
from viz import render


def box(extents, at) -> trimesh.Trimesh:
    return trimesh.creation.box(extents=extents, transform=trimesh.transformations.translation_matrix(at))


@pytest.fixture
def job(tmp_path) -> Path:
    """Two separate watertight boxes with a form manifest, a parts manifest and a reference
    made by rendering the parts themselves (so the IoU is about 1)."""
    big, small = box((30, 20, 20), (0, 0, 0)), box((10, 10, 40), (30, 0, 10))
    save_parts(tmp_path, "trial", [part("big", big, "black"), part("small", small, "white")],
               [{"name": "seat", "type": "fixed", "a": "big", "b": "small", "clearance_mm": 0}],
               clearance_mm=0.3)
    forms = []
    for name, mesh in (("big", big), ("small", small)):
        (tmp_path / "form").mkdir(exist_ok=True)
        mesh.export(tmp_path / "form" / f"{name}.obj")
        forms.append({"name": name, "file": f"form/{name}.obj", "triangles": len(mesh.faces),
                      "bbox_mm": {"min": mesh.bounds[0].tolist(), "max": mesh.bounds[1].tolist()}})
    (tmp_path / "form.manifest.json").write_text(json.dumps(
        {"schema": "form.manifest/1", "job": "trial", "units": "mm", "up_axis": "Z",
         "parts": forms, "locators": []}))
    assert render.main(["--job-dir", str(tmp_path), "--views", "side", "--out-dir", str(tmp_path / "ref_views"),
                        "--size", "128"]) == 0
    (tmp_path / "refs").mkdir()
    shutil.copy(tmp_path / "ref_views" / "side.png", tmp_path / "refs" / "ref-side.png")
    return tmp_path


def trial(job: Path, *extra: str) -> int:
    return blender_trial.main(["--job-dir", str(job), *extra])


def test_all_pass(job, capsys):
    assert trial(job) == 0
    doc = json.loads((job / "reports" / "trial.json").read_text())
    assert doc["passed"] is True and doc["failures"] == []
    assert set(doc["stages"]) == {"G1.mesh", "G2.fit", "G2.mate", "G2.iou"}
    assert doc["iou"] > 0.95
    assert (job / "views" / "trial" / "silhouette_side.png").exists()
    assert "PASS" in capsys.readouterr().out


def test_open_form_part_names_the_part(job, open_cube, capsys):
    open_cube.export(job / "form" / "small.obj")
    assert trial(job) == 1
    doc = json.loads((job / "reports" / "trial.json").read_text())
    assert doc["stages"]["G1.mesh"]["passed"] is False
    assert doc["stages"]["G2.mate"]["passed"] is True  # later stages still ran
    assert any("small: watertight" in f for f in doc["failures"])
    lines = capsys.readouterr().out.splitlines()
    assert lines[-1].startswith("FAILED G1.mesh: small: ")  # the summary ends on the failures
    assert any(l.startswith("FAILED G1.mesh: small: watertight") for l in lines)


def test_different_reference_fails_iou(job, capsys):
    bar = Image.new("RGB", (200, 200), "white")
    ImageDraw.Draw(bar).rectangle((10, 95, 190, 105), fill="black")
    bar.save(job / "refs" / "ref-side.png")
    assert trial(job, "--out", str(job / "out.json")) == 1
    doc = json.loads((job / "out.json").read_text())
    assert doc["iou"] < 0.6
    assert [n for n, s in doc["stages"].items() if not s["passed"]] == ["G2.iou"]
    last = capsys.readouterr().out.splitlines()[-1]
    assert "silhouette_iou" in last and "limit 0.6" in last


def test_missing_parts_manifest_is_bad_input(job, capsys):
    (job / "parts.manifest.json").unlink()
    assert trial(job) == 2
    assert "no parts.manifest.json" in capsys.readouterr().err
    assert not (job / "reports" / "trial.json").exists()


def test_missing_form_manifest_and_ref(job, capsys):
    (job / "refs" / "ref-side.png").unlink()
    assert trial(job) == 2
    assert "no reference image" in capsys.readouterr().err
    (job / "form.manifest.json").unlink()
    assert trial(job) == 2
    assert "no form.manifest.json" in capsys.readouterr().err
