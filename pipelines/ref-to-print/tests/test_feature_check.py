"""Feature checks on the code-route head, a plain sphere, and single-fault perturbations."""

from __future__ import annotations

import json
import shutil

import numpy as np
import pytest
import trimesh

from checks import feature_check
from checks.report import load_json
from gen.common import save_parts
from gen.head import build_head, HEAD_PREFIXES


@pytest.fixture(scope="module")
def head_dir(tmp_path_factory):
    d = tmp_path_factory.mktemp("features_head")
    parts, mates = build_head()
    save_parts(d, "head", parts, mates, 0.3, 1.2, drop_prefixes=HEAD_PREFIXES)
    return d


def run(job_dir, tmp_path):
    out = tmp_path / "report.json"
    code = feature_check.main(["--job-dir", str(job_dir), "--out", str(out)])
    return code, {r["part"]: r for r in load_json(out)["results"]}


def perturbed(head_dir, tmp_path, part, transform=None, mesh_fn=None):
    """Copy of the head job with one part's STL changed."""
    d = tmp_path / "job"
    shutil.copytree(head_dir, d)
    path = d / "parts" / f"{part}.stl"
    mesh = trimesh.load(path, force="mesh")
    if transform is not None:
        mesh.apply_transform(transform)
    if mesh_fn is not None:
        mesh = mesh_fn(mesh)
    mesh.export(path)
    return d


def failed(results):
    return sorted(n for n, r in results.items() if not r["passed"])


def test_code_route_head_passes_every_feature(head_dir, tmp_path):
    code, results = run(head_dir, tmp_path)
    assert failed(results) == []
    assert code == 0
    assert len(results) == len(load_json(feature_check.DEFAULT_FEATURES)["features"])
    assert all(r["value"] is not None and "measured" in r["note"] for r in results.values())


def test_plain_sphere_fails_the_shape_features_but_has_the_right_diameter(tmp_path):
    parts = []
    for name, keep in (("body_upper", 1), ("jaw_lower", -1)):
        ball = trimesh.creation.icosphere(subdivisions=4, radius=50.0)
        v = ball.vertices[ball.vertices[:, 2] * keep > 1e-6]
        flat = v * [1, 1, 0]                                   # the cut face, as a convex hull
        half = trimesh.convex.convex_hull(np.vstack([v, flat]))
        parts.append({"name": name, "mesh": half, "colour": None, "print_up": None})
    save_parts(tmp_path, "sphere", parts, [], 0.3)
    code, results = run(tmp_path, tmp_path)
    assert code == 1
    assert results["sphere_diameter"]["passed"]
    for name in ("tooth_count_upper", "eye_direction_left", "jaw_rest_angle"):
        assert not results[name]["passed"], name
    assert results["jaw_rest_angle"]["value"] == pytest.approx(0.0, abs=1.0)
    assert "missing" in results["tooth_count_upper"]["note"]


def test_jaw_turned_a_further_10_degrees(head_dir, tmp_path):
    rot = trimesh.transformations.rotation_matrix(np.radians(10), [0, 1, 0])
    code, results = run(perturbed(head_dir, tmp_path, "jaw_lower", rot), tmp_path)
    assert failed(results) == ["jaw_rest_angle"]
    assert results["jaw_rest_angle"]["value"] == pytest.approx(35.3, abs=1.0)
    assert code == 1


def test_one_tooth_removed(head_dir, tmp_path):
    def drop_tooth(mesh):
        v = mesh.vertices
        az = np.degrees(np.arctan2(v[:, 1], v[:, 0]))
        hang = v[:, 2].max() - v[:, 2]
        dead = (np.abs(az) < 5.0) & (hang > 0.3 * hang.max())     # the middle tooth, all but its stub
        keep = ~dead[mesh.faces].any(axis=1)
        return trimesh.Trimesh(mesh.vertices, mesh.faces[keep], process=False)

    code, results = run(perturbed(head_dir, tmp_path, "teeth_upper", mesh_fn=drop_tooth), tmp_path)
    assert failed(results) == ["tooth_count_upper"]
    assert results["tooth_count_upper"]["value"] == 8
    assert code == 1


def test_eye_moved_6mm_up(head_dir, tmp_path):
    up = trimesh.transformations.translation_matrix([0, 0, 6])
    code, results = run(perturbed(head_dir, tmp_path, "eye_left", up), tmp_path)
    # The eye is where it should not be, so its own pupil and radius readings go off too (and only its own).
    assert "eye_direction_left" in failed(results)
    assert all(n.endswith("_left") for n in failed(results))
    assert code == 1


def test_pin_moved_1mm_in_x(head_dir, tmp_path):
    shift = trimesh.transformations.translation_matrix([1, 0, 0])
    code, results = run(perturbed(head_dir, tmp_path, "hinge_pin_left", shift), tmp_path)
    assert failed(results) == ["pin_on_axis_left"]
    assert results["pin_on_axis_left"]["value"] == pytest.approx(1.0, abs=0.05)
    assert code == 1


def test_bad_input_exits_2(tmp_path, head_dir):
    assert feature_check.main(["--job-dir", str(tmp_path)]) == 2                      # no manifest
    bad = tmp_path / "bad.json"
    bad.write_text(json.dumps({"schema": "chomp.features/1", "features": [
        {"name": "x", "parts": ["body_upper"], "measure": "nonsense", "target": 1}]}))
    assert feature_check.main(["--job-dir", str(head_dir), "--features", str(bad)]) == 2
