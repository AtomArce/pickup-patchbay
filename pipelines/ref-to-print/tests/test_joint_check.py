"""joint_check: glue seats, pins and notch keys are measured on the meshes; schemas accept old and new."""

from __future__ import annotations

import copy
import json

import jsonschema
import pytest
import trimesh

from checks import blender_trial, joint_check
from checks.report import load_json, validate
from gen.head import main as head_main
from test_blender_trial import job as blender_job  # noqa: F401  (fixture)


def box(lo, hi) -> trimesh.Trimesh:
    return trimesh.creation.box(bounds=[lo, hi])


def job(tmp_path, meshes: dict[str, trimesh.Trimesh], mates: list[dict]) -> str:
    (tmp_path / "parts").mkdir()
    parts = []
    for name, mesh in meshes.items():
        mesh.export(tmp_path / "parts" / f"{name}.stl")
        parts.append({"name": name, "stl": f"parts/{name}.stl"})
    manifest = {"schema": "parts.manifest/1", "job": "t", "units": "mm", "up_axis": "Z", "clearance_mm": 0.3,
                "parts": parts, "mates": mates}
    validate(manifest, "parts.manifest")
    (tmp_path / "parts.manifest.json").write_text(json.dumps(manifest))
    return str(tmp_path)


def run(d: str) -> dict:
    return joint_check.run(__import__("pathlib").Path(d))


def rules(report: dict) -> dict[str, bool]:
    return {r["rule"]: r["passed"] for r in report["results"]}


# ---------------------------------------------------------------- the code-route head

@pytest.fixture(scope="module")
def head(tmp_path_factory):
    d = tmp_path_factory.mktemp("head")
    assert head_main(["--job-dir", str(d)]) == 0
    return d


def test_head_declares_and_passes_its_joints(head):
    manifest = load_json(head / "parts.manifest.json", "parts.manifest")
    joints = {m["name"]: m["joint"] for m in manifest["mates"] if "joint" in m}
    assert set(joints) >= {"teeth_upper_seat", "teeth_lower_seat", "pupil_left_seat", "pupil_right_seat",
                           "eye_left_seat", "eye_right_seat", "pin_left_in_jaw", "pin_right_in_jaw"}
    assert joints["eye_left_seat"]["locating"] == "lip"
    assert joints["pin_left_in_jaw"]["fixed_end"] == "a"
    assert joints["pin_left_in_jaw"]["pin_d_mm"] == 5
    report = joint_check.run(head)
    assert report["passed"], [r for r in report["results"] if not r["passed"]]
    assert joint_check.main(["--job-dir", str(head)]) == 0


def test_blender_trial_runs_g2_joints_only_when_declared(blender_job, capsys):
    assert blender_trial.main(["--job-dir", str(blender_job)]) == 0
    doc = json.loads((blender_job / "reports" / "trial.json").read_text())
    assert "G2.joints" not in doc["stages"]
    manifest = json.loads((blender_job / "parts.manifest.json").read_text())
    manifest["mates"][0]["joint"] = {"method": "glue_seat", "seat_depth_mm": 1.0, "glue_gap_mm": 0.1, "locating": "lip"}
    (blender_job / "parts.manifest.json").write_text(json.dumps(manifest))
    blender_trial.main(["--job-dir", str(blender_job)])
    doc = json.loads((blender_job / "reports" / "trial.json").read_text())
    stage = doc["stages"]["G2.joints"]
    assert {r["rule"] for r in stage["results"]} == {"seat_gap", "seat_depth"} or stage["results"][0]["rule"] == "seat_contact"
    assert (blender_job / "reports" / "trial.G2.joints.json").is_file()


# ---------------------------------------------------------------- glue_seat

def _seat_fixture(tmp_path, lift: float = 0.0):
    pocket = box((5, 5, 3), (25, 25, 6.5))
    a = trimesh.boolean.difference([box((0, 0, 0), (30, 30, 6)), pocket], engine="manifold")
    b = box((5.1, 5.1, 3.1 + lift), (24.9, 24.9, 6.0 + lift))
    mate = {"name": "seat", "type": "fixed", "a": "a", "b": "b",
            "joint": {"method": "glue_seat", "seat_depth_mm": 2.9, "glue_gap_mm": 0.1, "locating": "recess"}}
    return job(tmp_path, {"a": a, "b": b}, [mate])


def test_glue_seat_passes(tmp_path):
    report = run(_seat_fixture(tmp_path))
    assert report["passed"], report["results"]
    gap = next(r for r in report["results"] if r["rule"] == "seat_gap")
    assert gap["value"] == pytest.approx(0.1, abs=0.03)


def test_glue_seat_fails_when_b_moved_1mm_out(tmp_path):
    report = run(_seat_fixture(tmp_path, lift=1.0))
    assert not report["passed"]
    assert joint_check.main(["--job-dir", str(tmp_path)]) == 1


def test_glue_seat_fails_when_far_away(tmp_path):
    report = run(_seat_fixture(tmp_path, lift=10.0))
    assert rules(report) == {"seat_contact": False}


# ---------------------------------------------------------------- pin

def _pin_fixture(tmp_path, hole_r: float, claimed: float = 0.8):
    block = box((-10, -10, -10), (10, 10, 10))
    hole = trimesh.creation.cylinder(radius=hole_r, segment=[[0, -11, 0], [0, 11, 0]], sections=64)
    a = trimesh.boolean.difference([block, hole], engine="manifold")
    pin = trimesh.creation.cylinder(radius=2.5, segment=[[0, -12, 0], [0, 12, 0]], sections=64)
    mate = {"name": "pin", "type": "link", "a": "pin", "b": "block",
            "joint": {"method": "pin", "pin_d_mm": 5, "hole_clearance_mm": claimed, "fixed_end": "a",
                      "axis_origin": [0, 0, 0], "axis_direction": [0, 1, 0]}}
    return job(tmp_path, {"pin": pin, "block": a}, [mate])


def test_pin_passes(tmp_path):
    report = run(_pin_fixture(tmp_path, 2.9))
    assert report["passed"], report["results"]
    c = next(r for r in report["results"] if r["rule"] == "hole_clearance")
    assert c["value"] == pytest.approx(0.8, abs=0.02)


def test_pin_fails_when_hole_shrunk(tmp_path):
    report = run(_pin_fixture(tmp_path, 2.6))  # 0.2 diametral, 0.8 claimed
    assert rules(report)["hole_clearance"] is False
    assert rules(report)["pin_axis"] is True


def test_pin_fails_when_axis_is_off(tmp_path):
    d = _pin_fixture(tmp_path, 2.9)
    m = json.loads((tmp_path / "parts.manifest.json").read_text())
    m["mates"][0]["joint"]["axis_origin"] = [1.0, 0, 0]
    (tmp_path / "parts.manifest.json").write_text(json.dumps(m))
    assert rules(run(d))["pin_axis"] is False


# ---------------------------------------------------------------- notch_key

def _key_fixture(tmp_path, asymmetric_shape: bool, declared_asymmetric: bool = True):
    wall = box((0, 0, 0), (30, 30, 10))
    pocket = [box((10, 10, 2), (20, 20, 11))]
    if asymmetric_shape:
        pocket.append(box((19.9, 12.8, 2), (23.2, 17.2, 11)))     # notch for the key, to the +X side only
    a = trimesh.boolean.difference([wall, *pocket], engine="manifold")
    parts = [box((10.2, 10.2, 2.2), (19.8, 19.8, 9.8))]
    if asymmetric_shape:
        parts.append(box((19.7, 13.0, 2.2), (23.0, 17.0, 9.8)))
    b = trimesh.boolean.union(parts, engine="manifold") if len(parts) > 1 else parts[0]
    mate = {"name": "key", "type": "fixed", "a": "a", "b": "b",
            "joint": {"method": "notch_key", "key_w_mm": 4.0, "key_depth_mm": 3.3, "clearance_mm": 0.2,
                      "asymmetric": declared_asymmetric, "glue": False}}
    return job(tmp_path, {"a": a, "b": b}, [mate])


def test_notch_key_asymmetric_passes(tmp_path):
    report = run(_key_fixture(tmp_path, True))
    assert report["passed"], report["results"]
    assert rules(report) == {"key_no_overlap": True, "key_clearance": True, "key_one_way": True}


def test_notch_key_symmetric_key_fails_asymmetry_test(tmp_path):
    report = run(_key_fixture(tmp_path, False))
    got = rules(report)
    assert got["key_no_overlap"] and got["key_clearance"]
    assert got["key_one_way"] is False
    assert not report["passed"]


def test_notch_key_symmetric_is_fine_when_not_declared_asymmetric(tmp_path):
    assert run(_key_fixture(tmp_path, False, declared_asymmetric=False))["passed"]


def test_no_joints_is_a_pass_and_missing_dir_is_exit_2(tmp_path):
    d = job(tmp_path, {"a": box((0, 0, 0), (1, 1, 1)), "b": box((2, 0, 0), (3, 1, 1))},
            [{"name": "m", "type": "fixed", "a": "a", "b": "b"}])
    assert joint_check.main(["--job-dir", d]) == 0
    assert joint_check.main(["--job-dir", str(tmp_path / "nope")]) == 2


# ---------------------------------------------------------------- schemas

GLUE = {"method": "glue_seat", "seat_depth_mm": 1.0, "glue_gap_mm": 0.15, "locating": "lip"}
PIN = {"method": "pin", "pin_d_mm": 5, "hole_clearance_mm": 0.3, "fixed_end": "a",
       "axis_origin": [0, 0, 0], "axis_direction": [0, 1, 0]}
KEY = {"method": "notch_key", "key_w_mm": 3, "key_depth_mm": 2, "clearance_mm": 0.2, "asymmetric": True, "glue": False}


def _manifest(joint=None):
    mate = {"name": "m", "type": "fixed", "a": "a", "b": "b"}
    if joint is not None:
        mate["joint"] = joint
    return {"schema": "parts.manifest/1", "job": "t", "units": "mm", "up_axis": "Z", "clearance_mm": 0.3,
            "parts": [{"name": "a", "stl": "a.stl"}, {"name": "b", "stl": "b.stl"}], "mates": [mate]}


@pytest.mark.parametrize("joint", [None, GLUE, PIN, KEY])
def test_manifest_schema_accepts_old_and_new(joint):
    validate(_manifest(joint), "parts.manifest")


@pytest.mark.parametrize("bad", [
    {**GLUE, "extra": 1},
    {**GLUE, "seat_depth_mm": 0.5},
    {**GLUE, "glue_gap_mm": 0.5},
    {**GLUE, "locating": "side"},
    {k: v for k, v in PIN.items() if k != "axis_origin"},
    {**PIN, "fixed_end": "c"},
    {**KEY, "clearance_mm": 0.9},
    {**KEY, "pin_d_mm": 5},
    {"method": "weld"},
])
def test_manifest_schema_rejects_bad_joints(bad):
    with pytest.raises(jsonschema.ValidationError):
        validate(_manifest(bad), "parts.manifest")


def test_brief_schema_joints_and_assembly_order():
    brief = load_json(__import__("pathlib").Path(__file__).resolve().parents[1] / "jobs" / "chain-chomp" / "brief.json", "brief")
    validate(brief, "brief")  # old brief still valid
    new = copy.deepcopy(brief)
    new["joints"] = [{"mate": "jaw_hinge", "method": "pin", "why": "the jaw must turn"}]
    new["assembly_order"] = ["glue teeth into the plates", "snap the jaw over the caps"]
    validate(new, "brief")
    for bad in ({"mate": "m", "method": "weld", "why": "x"}, {"mate": "m", "method": "pin"}):
        broken = copy.deepcopy(brief)
        broken["joints"] = [bad]
        with pytest.raises(jsonschema.ValidationError):
            validate(broken, "brief")
    broken = copy.deepcopy(brief)
    broken["assembly_order"] = [1]
    with pytest.raises(jsonschema.ValidationError):
        validate(broken, "brief")
