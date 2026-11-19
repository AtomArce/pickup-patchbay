"""Tests for viz/progress.py: sheet, counter, notify hook, notify failure, missing trial.json."""

from __future__ import annotations

import json
import shutil
import stat
from pathlib import Path

import pytest
import trimesh
from PIL import Image

from checks import blender_trial
from gen.common import part, save_parts
from viz import progress, render


def box(extents, at) -> trimesh.Trimesh:
    return trimesh.creation.box(extents=extents, transform=trimesh.transformations.translation_matrix(at))


@pytest.fixture
def job(tmp_path) -> Path:
    job = tmp_path / "job"
    big, small = box((30, 20, 20), (0, 0, 0)), box((10, 10, 40), (30, 0, 10))
    save_parts(job, "trial", [part("big", big, "black"), part("small", small, "white")],
               [{"name": "seat", "type": "fixed", "a": "big", "b": "small", "clearance_mm": 0}],
               clearance_mm=0.3)
    forms = []
    for name, mesh in (("big", big), ("small", small)):
        (job / "form").mkdir(exist_ok=True)
        mesh.export(job / "form" / f"{name}.obj")
        forms.append({"name": name, "file": f"form/{name}.obj", "triangles": len(mesh.faces),
                      "bbox_mm": {"min": mesh.bounds[0].tolist(), "max": mesh.bounds[1].tolist()}})
    (job / "form.manifest.json").write_text(json.dumps(
        {"schema": "form.manifest/1", "job": "trial", "units": "mm", "up_axis": "Z",
         "parts": forms, "locators": []}))
    assert render.main(["--job-dir", str(job), "--views", "side", "--out-dir", str(job / "ref_views"),
                        "--size", "128"]) == 0
    (job / "refs").mkdir()
    shutil.copy(job / "ref_views" / "side.png", job / "refs" / "ref-side.png")
    assert blender_trial.main(["--job-dir", str(job)]) == 0
    return job


@pytest.fixture
def fake_notify(tmp_path, monkeypatch):
    log = tmp_path / "argv.txt"
    script = tmp_path / "fake-notify"
    script.write_text(f"#!/bin/sh\nprintf '%s\\n' \"$@\" > {log}\n")
    script.chmod(script.stat().st_mode | stat.S_IEXEC)
    monkeypatch.setenv("R2P_NOTIFY_CMD", str(script))
    return log


def run(job: Path, tmp_path: Path, *extra: str) -> int:
    return progress.main(["--job-dir", str(job), "--out-root", str(tmp_path / "out"), *extra])


def test_sheet_and_counter(job, tmp_path, capsys):
    assert run(job, tmp_path, "--label", "demo") == 0
    path = Path(capsys.readouterr().out.strip())
    assert path == tmp_path / "out" / "demo" / "iter-01.png"
    img = Image.open(path)
    assert img.width == 1080 and 600 < img.height < 1600
    assert (job / "reports" / "progress.n").read_text().strip() == "1"
    assert run(job, tmp_path, "--label", "demo") == 0
    assert (tmp_path / "out" / "demo" / "iter-02.png").is_file()
    assert (job / "reports" / "progress.n").read_text().strip() == "2"


def test_notify_runs_command(job, tmp_path, fake_notify):
    assert run(job, tmp_path, "--notify", "--viewer-url", "http://x/v") == 0
    argv = fake_notify.read_text().splitlines()
    assert argv[0] == "--photo" and argv[1].endswith("iter-01.png")
    assert argv[2] == "--caption"
    caption = "\n".join(argv[3:])
    assert "iter 1" in caption and "PASS" in caption and "http://x/v" in caption


def test_notify_failure_still_exits_0(job, tmp_path, monkeypatch, capsys):
    monkeypatch.setenv("R2P_NOTIFY_CMD", str(tmp_path / "does-not-exist"))
    assert run(job, tmp_path, "--notify") == 0
    assert "warning" in capsys.readouterr().err
    monkeypatch.setenv("R2P_NOTIFY_CMD", "false")
    assert run(job, tmp_path, "--notify") == 0


def test_failing_trial_without_views(job, tmp_path):
    doc = json.loads((job / "reports" / "trial.json").read_text())
    doc.update(passed=False, failures=["G2.fit: a: clearance = 0.1 (limit 0.3) mm"])
    doc["stages"]["G2.fit"]["passed"] = False
    (job / "reports" / "trial.json").write_text(json.dumps(doc))
    shutil.rmtree(job / "views" / "trial")
    assert run(job, tmp_path) == 0
    assert (tmp_path / "out" / "trial" / "iter-01.png").is_file()


def test_missing_trial_json(tmp_path):
    (tmp_path / "empty").mkdir()
    assert run(tmp_path / "empty", tmp_path) == 2
