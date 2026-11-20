"""Tests for checks/blender_trial.py: all-pass, a bad form part, a wrong reference, missing input."""

from __future__ import annotations

import json
import shutil
import subprocess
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
    assert set(doc["stages"]) == {"G1.mesh", "G2.fit", "G2.mate", "G2.iou"} | (
        {"G3.features"} if "G3.features" in doc["stages"] else set())
    assert doc["stages"]["G2.iou"]["advisory"] is True
    assert doc["iou"] > 0.95
    assert (job / "views" / "trial" / "silhouette_side.png").exists()
    out = capsys.readouterr().out
    assert "PASS" in out and "G2.iou advisory" in out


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
    assert trial(job, "--min-iou", "0.6", "--out", str(job / "out.json")) == 1
    doc = json.loads((job / "out.json").read_text())
    assert "advisory" not in doc["stages"]["G2.iou"]
    assert doc["iou"] < 0.6
    assert [n for n, s in doc["stages"].items() if not s["passed"]] == ["G2.iou"]
    last = capsys.readouterr().out.splitlines()[-1]
    assert "silhouette_iou" in last and "limit 0.6" in last


def test_low_iou_is_advisory_unless_min_iou_given(job, capsys):
    bar = Image.new("RGB", (200, 200), "white")
    ImageDraw.Draw(bar).rectangle((10, 95, 190, 105), fill="black")
    bar.save(job / "refs" / "ref-side.png")
    assert trial(job, "--no-features") == 0
    doc = json.loads((job / "reports" / "trial.json").read_text())
    assert doc["passed"] is True and doc["iou"] < 0.6 and doc["stages"]["G2.iou"]["advisory"] is True
    assert doc["failures"] == []
    assert trial(job, "--min-iou", "0.99") == 1


def test_features_flag_without_module_or_file_is_skipped_or_run(job):
    assert trial(job, "--no-features") == 0
    doc = json.loads((job / "reports" / "trial.json").read_text())
    assert "G3.features" not in doc["stages"]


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


# ---- G0.modular -------------------------------------------------------------------------------

BLENDER = "/home/atom/opt/blender-4.2/blender"
NO_BLENDER = "/nonexistent/blender"

CUBE = '''import argparse, json, sys, bpy
argv = sys.argv[sys.argv.index("--") + 1:]
ap = argparse.ArgumentParser()
ap.add_argument("--interface"); ap.add_argument("--out")
a = ap.parse_args(argv)
size = json.load(open(a.interface))["{key}"]
bpy.ops.wm.read_factory_settings(use_empty=True)
bpy.ops.mesh.primitive_cube_add(size=size)
bpy.ops.wm.stl_export(filepath=a.out + "/{name}.stl")
'''


def modular_job(tmp_path: Path, scripts: dict[str, str]) -> Path:
    """A job folder with a parts manifest naming `scripts`, an interface.json and build/<name>.py each."""
    (tmp_path / "build").mkdir()
    (tmp_path / "build" / "interface.json").write_text(json.dumps({"big": 10, "small": 6}))
    for name, text in scripts.items():
        (tmp_path / "build" / f"{name}.py").write_text(text)
    (tmp_path / "parts.manifest.json").write_text(json.dumps(
        {"schema": "parts.manifest/1", "job": "mod", "parts": [{"name": n} for n in scripts]}))
    return tmp_path


def messages(stage: dict) -> list[str]:
    return [f"{r['part']}: {r['rule']}: {r['note']}" for r in stage["results"] if not r["passed"]]


def test_static_rules_catch_sibling_import_file_name_and_missing_script(tmp_path):
    job = modular_job(tmp_path, {"a": "import b\n", "b": "x = open('a.stl')\n", "c": "import bpy\n"})
    stage = blender_trial.modular_stage(job, NO_BLENDER, ["a", "b", "c", "d"])
    bad = messages(stage)
    assert stage["passed"] is False
    assert any(m.startswith("a: independent: imports sibling script b") for m in bad)
    assert any(m.startswith("b: independent: mentions another part's file a.stl") for m in bad)
    assert any(m.startswith("d: build_script: missing build/d.py") for m in bad)
    assert not any(m.startswith("c: independent") for m in bad)
    # c passed the static rules, so the missing Blender is what is reported for it
    assert any("blender not found at /nonexistent/blender" in m for m in bad)


@pytest.mark.parametrize("body, text", [
    ("from importlib import import_module\n", "importlib"),
    ("exec(open('b.py').read())\n", "exec(open("),
    ("p = 'parts/b'\n", "parts/"),
    ("p = 'form/x'\n", "form/"),
])
def test_static_rules_other_loaders(tmp_path, body, text):
    job = modular_job(tmp_path, {"a": body, "b": "pass\n"})
    bad = messages(blender_trial.modular_stage(job, NO_BLENDER, ["a", "b"]))
    assert any(m.startswith("a: independent") and text in m for m in bad)


def test_missing_build_and_interface_fail_not_exit_2(job, tmp_path, capsys):
    stage = blender_trial.modular_stage(tmp_path, NO_BLENDER, ["a"])
    assert messages(stage) == [f"build: build_folder: {blender_trial.NO_BUILD}"]
    assert trial(job, "--require-modular") == 1
    doc = json.loads((job / "reports" / "trial.json").read_text())
    assert doc["stages"]["G0.modular"]["passed"] is False
    assert any("G0.modular: build: build_folder - no build/ folder" in f for f in doc["failures"])
    assert "#modular-build" in capsys.readouterr().out
    (job / "build").mkdir()
    assert trial(job) == 1  # build/ exists, so the stage runs without the flag
    failures = json.loads((job / "reports" / "trial.json").read_text())["failures"]
    assert any("missing build/interface.json" in f for f in failures)



def test_interface_json_holding_geometry_fails(tmp_path):
    build = tmp_path / "build"
    build.mkdir()
    (build / "a.py").write_text("import bpy\n")
    (build / "interface.json").write_text(json.dumps({"verts": [[i, i, i] for i in range(2000)]}))
    stage = blender_trial.modular_stage(tmp_path, NO_BLENDER, ["a"])
    assert stage["passed"] is False
    assert any("too big" in m for m in messages(stage))

@pytest.mark.skipif(not Path(BLENDER).exists(), reason="Blender 4.2 not installed here")
def test_isolated_build_with_real_blender(tmp_path):
    scripts = {"big": CUBE.format(key="big", name="big"), "small": CUBE.format(key="small", name="small")}
    job = modular_job(tmp_path, scripts)
    (job / "parts").mkdir()
    for name in scripts:  # fixture parts: the same scripts, run in place
        subprocess.run([BLENDER, "-b", "--factory-startup", "--python", str(job / "build" / f"{name}.py"), "--",
                        "--interface", str(job / "build" / "interface.json"), "--out", str(job / "parts")],
                       check=True, capture_output=True, timeout=120)
    stage = blender_trial.modular_stage(job, BLENDER, ["big", "small"])
    assert stage["passed"] is True, messages(stage)
    assert {r["part"] for r in stage["results"]} == {"big", "small"}

    box((10, 10, 10.5), (0, 0, 0)).export(job / "parts" / "big.stl")  # alter one fixture STL
    stage = blender_trial.modular_stage(job, BLENDER, ["big", "small"])
    bad = messages(stage)
    assert stage["passed"] is False
    assert bad and all(m.startswith("big:") for m in bad)
    assert any("isolated_bbox_Z" in m for m in bad)


def spec_for(job: Path, **over) -> Path:
    """A spec that matches the fixture's two boxes exactly."""
    parts = {}
    for name in ("big", "small"):
        m = trimesh.load(job / "parts" / f"{name}.stl", force="mesh")
        parts[name] = {"bbox_mm": {"min": m.bounds[0].tolist(), "max": m.bounds[1].tolist()},
                       "volume_mm3": float(m.volume)}
    doc = {"bbox_tol_mm": 1.0, "volume_tol": 0.1, "max_triangles": 20000, "parts": parts, **over}
    path = job / "spec.json"
    path.write_text(json.dumps(doc))
    return path


def test_spec_stage_passes_on_matching_parts(job):
    assert trial(job, "--spec", str(spec_for(job))) == 0
    doc = json.loads((job / "reports" / "trial.json").read_text())
    assert doc["stages"]["G0.spec"]["passed"] is True


def test_spec_stage_names_wrong_size_missing_and_extra_parts(job, capsys):
    path = spec_for(job)
    doc = json.loads(path.read_text())
    doc["parts"]["big"]["bbox_mm"]["max"][0] += 5          # big is now 5 mm too short in x
    doc["parts"]["big"]["volume_mm3"] *= 2                 # and half the volume
    doc["parts"]["eye"] = doc["parts"].pop("small")        # small is not in the spec, eye is not built
    path.write_text(json.dumps(doc))
    assert trial(job, "--spec", str(path)) == 1
    out = capsys.readouterr().out
    assert "G0.spec: big: spec_bbox" in out and "G0.spec: big: spec_volume" in out
    assert "G0.spec: eye: listed" in out and "not in the spec: small" in out


# ---- G0.modular, .blend mode (real Blender) --------------------------------------------------

needs_blender = pytest.mark.skipif(not Path(BLENDER).exists(), reason="Blender 4.2 not installed here")

MAKE_BLEND = """
import bpy
bpy.ops.wm.read_factory_settings(use_empty=True)
us = bpy.context.scene.unit_settings
us.system, us.scale_length, us.length_unit = 'METRIC', {scale}, 'MILLIMETERS'
bpy.ops.mesh.primitive_cube_add(size={size})
bpy.context.object.name = 'CHOMP_{name}'
{extra}
bpy.ops.wm.save_as_mainfile(filepath={path!r})
"""


def make_blend(path: Path, name: str, size: float = 10, scale: float = 0.001, extra: str = "") -> None:
    code = MAKE_BLEND.format(name=name, size=size, scale=scale, extra=extra, path=str(path))
    subprocess.run([BLENDER, "-b", "--factory-startup", "--python-expr", code],
                   check=True, capture_output=True, timeout=120)


@pytest.fixture
def blend_job(tmp_path, monkeypatch) -> Path:
    monkeypatch.setenv("R2P_NO_SCOPE", "1")
    (tmp_path / "build").mkdir()
    (tmp_path / "parts").mkdir()
    (tmp_path / "build" / "interface.json").write_text("{}")
    (tmp_path / "parts.manifest.json").write_text(json.dumps(
        {"schema": "parts.manifest/1", "job": "mod", "parts": [{"name": "cube"}]}))
    box((10, 10, 10), (0, 0, 0)).export(tmp_path / "parts" / "cube.stl")
    return tmp_path


def judge(job: Path) -> dict:
    return blender_trial.modular_stage(job, BLENDER, ["cube"])


@needs_blender
def test_blend_part_matching_stl_passes(blend_job):
    make_blend(blend_job / "build" / "cube.blend", "cube")
    stage = judge(blend_job)
    assert stage["passed"] is True, messages(stage)
    assert any(r["rule"] == "blend_units" and r["passed"] for r in stage["results"])


@needs_blender
def test_blend_part_not_matching_stl_fails(blend_job):
    make_blend(blend_job / "build" / "cube.blend", "cube", size=12)
    bad = messages(judge(blend_job))
    assert any("isolated_bbox_X" in m for m in bad)


@needs_blender
def test_blend_second_visible_mesh_fails(blend_job):
    make_blend(blend_job / "build" / "cube.blend", "cube",
               extra="bpy.ops.mesh.primitive_cube_add(size=2)")
    stage = judge(blend_job)
    assert stage["passed"] is False
    assert any("blend_visible_meshes" in m for m in messages(stage))


@needs_blender
def test_blend_hidden_cutter_collection_is_allowed(blend_job):
    extra = """
bpy.ops.mesh.primitive_cube_add(size=2)
cut = bpy.context.object
cutters = bpy.data.collections.new('cutters')
bpy.context.scene.collection.children.link(cutters)
for c in list(cut.users_collection):
    c.objects.unlink(cut)
cutters.objects.link(cut)
cutters.hide_viewport = True
"""
    make_blend(blend_job / "build" / "cube.blend", "cube", extra=extra)
    stage = judge(blend_job)
    assert stage["passed"] is True, messages(stage)


@needs_blender
def test_blend_linked_library_fails(blend_job, tmp_path_factory):
    other = tmp_path_factory.mktemp("lib") / "other.blend"
    make_blend(other, "other")
    extra = f"""
with bpy.data.libraries.load({str(other)!r}, link=True) as (src, dst):
    dst.objects = ['CHOMP_other']
bpy.context.scene.collection.objects.link(dst.objects[0])
"""
    make_blend(blend_job / "build" / "cube.blend", "cube", extra=extra)
    stage = judge(blend_job)
    assert stage["passed"] is False
    assert any("blend_libraries" in m for m in messages(stage))


@needs_blender
def test_blend_wrong_units_fail(blend_job):
    make_blend(blend_job / "build" / "cube.blend", "cube", scale=1.0)
    assert any("blend_units" in m for m in messages(judge(blend_job)))


@needs_blender
def test_blend_flagged_text_block_fails(blend_job):
    make_blend(blend_job / "build" / "cube.blend", "cube",
               extra="bpy.data.texts.new('t').write('import os')")
    assert any("blend_text_blocks" in m for m in messages(judge(blend_job)))


@needs_blender
def test_blend_missing_object_fails(blend_job):
    make_blend(blend_job / "build" / "cube.blend", "other")
    assert judge(blend_job)["passed"] is False
