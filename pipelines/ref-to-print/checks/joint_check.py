"""Joint check: does each declared joint in parts.manifest.json hold on the meshes?

One or more results per mate that has a `joint` object (docs/design-process.md, "Joints").

Methods, all lengths in mm, on the assembled meshes:

glue_seat  b sits in a recess or lip of a with a glue gap.
  Points: every vertex of b plus SEAT_SAMPLES random surface points of b.
  "Near" = points of b whose exact distance to the surface of a is at most NEAR_MM (0.6).
  gap   = median distance of the near points to a; must be within glue_gap_mm +- 0.05.
  depth = extent of the near points along the seat normal, the least-variance axis of the
          near points (the normal of a flat seat floor). A recess or lip makes b's contact
          region span the wall height along that axis, so the extent is how far b sits into a.
          Must be at least seat_depth_mm - 0.2. If nothing is near, the seat is lost: fail.
  Limits: sampling noise about 0.01 mm on the median; a faceted curved wall moves a gap by its
  chord error (0.05 to 0.1 mm on a 50 mm sphere at 4 subdivisions).

pin  a cylinder along axis_direction, in a hole of the other part.
  The pin part is the one at fixed_end (a or b); for "none" the smaller-volume part.
  Axis: a least-squares circle through the pin's vertices projected on the plane normal to
        axis_direction gives the pin's centre line and diameter. The centre line must pass
        within 0.2 of axis_origin/axis_direction, and the diameter within 0.1 of pin_d_mm.
  Clearance: surface points of the pin's cylindrical side (face normal within 17 degrees of
        perpendicular to the axis), exact distance to the hole part; min x 2 is the diametral
        clearance, within hole_clearance_mm +- 0.1.

notch_key  a key on b fits a notch in a.
  b overlaps no part of a (mate_check.overlap_volume <= 0.01 mm3); the min gap (mate_check.min_gap)
  is within clearance_mm +- 0.1. If asymmetric: rotate b 180 degrees about the insertion axis
  (through b's centroid, towards the nearest point of a); the key must then collide, overlap
  volume > 1 mm3. A symmetric key that fits both ways fails.
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path
from typing import Any

import jsonschema
import numpy as np
import trimesh

from checks.mate_check import MAX_OVERLAP_MM3, min_gap, overlap_volume
from checks.report import EXIT_ERROR, finish, load_json, make_report, result

NEAR_MM = 0.6
SEAT_SAMPLES = 4000
GAP_TOL = 0.05
DEPTH_TOL = 0.2
PIN_AXIS_TOL = 0.2
PIN_D_TOL = 0.1
PIN_CLEARANCE_TOL = 0.1
NOTCH_TOL = 0.1
WRONG_WAY_MM3 = 1.0


def _load(path: Path) -> trimesh.Trimesh:
    return trimesh.load(path, force="mesh")


def _unit(v: Any) -> np.ndarray:
    v = np.asarray(v, dtype=float)
    n = float(np.linalg.norm(v))
    if n == 0:
        raise ValueError("axis_direction is the zero vector")
    return v / n


def glue_seat_results(name: str, a: trimesh.Trimesh, b: trimesh.Trimesh, joint: dict[str, Any]) -> list[dict[str, Any]]:
    rng = np.random.default_rng(0)
    pts = np.vstack([b.vertices, trimesh.sample.sample_surface(b, SEAT_SAMPLES, seed=rng)[0]])
    _, dist, _ = trimesh.proximity.closest_point(a, pts)
    near = dist <= NEAR_MM
    if int(near.sum()) < 4:
        return [result(name, "seat_contact", False, int(near.sum()), 4, "points",
                       f"no part of b lies within {NEAR_MM} mm of a: the seat is lost")]
    gaps, sel = dist[near], pts[near]
    gap = float(np.median(gaps))
    want = float(joint["glue_gap_mm"])
    centred = sel - sel.mean(axis=0)
    normal = np.linalg.svd(centred, full_matrices=False)[2][2]
    along = centred @ normal
    depth = float(along.max() - along.min())
    need = float(joint["seat_depth_mm"]) - DEPTH_TOL
    return [
        result(name, "seat_gap", abs(gap - want) <= GAP_TOL, gap, want, "mm",
               f"median of {int(near.sum())} near points (within {NEAR_MM} mm of a); must be within {want} +- {GAP_TOL}"),
        result(name, "seat_depth", depth >= need, depth, need, "mm",
               f"extent of the near points along the seat normal ({joint['locating']}); "
               f"declared {joint['seat_depth_mm']} minus {DEPTH_TOL}"),
    ]


def _fit_circle(xy: np.ndarray) -> tuple[np.ndarray, float]:
    """Least-squares circle (algebraic): centre and radius."""
    A = np.c_[2 * xy, np.ones(len(xy))]
    sol = np.linalg.lstsq(A, (xy ** 2).sum(axis=1), rcond=None)[0]
    centre = sol[:2]
    return centre, float(np.sqrt(max(sol[2] + centre @ centre, 0.0)))


def pin_results(name: str, mate: dict[str, Any], a: trimesh.Trimesh, b: trimesh.Trimesh, joint: dict[str, Any]) -> list[dict[str, Any]]:
    fixed = joint["fixed_end"]
    if fixed == "a":
        pin, hole = a, b
    elif fixed == "b":
        pin, hole = b, a
    else:
        pin, hole = (a, b) if a.volume <= b.volume else (b, a)
    axis = _unit(joint["axis_direction"])
    origin = np.asarray(joint["axis_origin"], dtype=float)
    # basis of the plane normal to the axis
    helper = np.array([1.0, 0, 0]) if abs(axis[0]) < 0.9 else np.array([0, 1.0, 0])
    u = _unit(np.cross(axis, helper))
    v = np.cross(axis, u)
    centre2, radius = _fit_circle(np.c_[pin.vertices @ u, pin.vertices @ v])
    # point on the fitted centre line, nearest to origin; distance from the declared line
    on_line = centre2[0] * u + centre2[1] * v
    off = on_line - origin
    off_axis = float(np.linalg.norm(off - (off @ axis) * axis))
    want_d = float(joint["pin_d_mm"])
    side = np.abs(pin.face_normals @ axis) < 0.3
    pts = trimesh.sample.sample_surface(pin, 3000, seed=np.random.default_rng(0), face_weight=side.astype(float) * pin.area_faces)[0]
    clearance = float(trimesh.proximity.closest_point(hole, pts)[1].min()) * 2
    want_c = float(joint["hole_clearance_mm"])
    return [
        result(name, "pin_axis", off_axis <= PIN_AXIS_TOL, off_axis, PIN_AXIS_TOL, "mm",
               "distance of the pin's fitted centre line from the declared axis"),
        result(name, "pin_diameter", abs(2 * radius - want_d) <= PIN_D_TOL, 2 * radius, want_d, "mm",
               f"least-squares circle through the pin's vertices; within +- {PIN_D_TOL}"),
        result(name, "hole_clearance", abs(clearance - want_c) <= PIN_CLEARANCE_TOL, clearance, want_c, "mm",
               f"2 x min distance from the pin's side to the hole part; within +- {PIN_CLEARANCE_TOL}"),
    ]


def notch_key_results(name: str, a: trimesh.Trimesh, b: trimesh.Trimesh, joint: dict[str, Any]) -> list[dict[str, Any]]:
    out = []
    vol = overlap_volume(a, b)
    out.append(result(name, "key_no_overlap", vol <= MAX_OVERLAP_MM3, vol, MAX_OVERLAP_MM3, "mm3"))
    gap = min_gap(a, b)
    want = float(joint["clearance_mm"])
    out.append(result(name, "key_clearance", abs(gap - want) <= NOTCH_TOL, gap, want, "mm",
                      f"min gap between a and b; within +- {NOTCH_TOL}"))
    if joint["asymmetric"]:
        centroid = b.centroid
        nearest = trimesh.proximity.closest_point(a, [centroid])[0][0]
        direction = nearest - centroid
        if float(np.linalg.norm(direction)) < 1e-9:
            out.append(result(name, "key_one_way", False, note="b's centroid lies on a: no insertion axis"))
            return out
        turned = b.copy()
        turned.apply_transform(trimesh.transformations.rotation_matrix(np.pi, _unit(direction), centroid))
        wrong = overlap_volume(a, turned)
        out.append(result(name, "key_one_way", wrong > WRONG_WAY_MM3, wrong, WRONG_WAY_MM3, "mm3",
                          "overlap of b turned 180 degrees about the insertion axis; a wrong-way fit must collide"))
    return out


def check_joint(mate: dict[str, Any], meshes: dict[str, trimesh.Trimesh]) -> list[dict[str, Any]]:
    joint, name = mate["joint"], mate["name"]
    a, b = meshes[mate["a"]], meshes[mate["b"]]
    method = joint["method"]
    if method == "glue_seat":
        return glue_seat_results(name, a, b, joint)
    if method == "pin":
        return pin_results(name, mate, a, b, joint)
    if method == "notch_key":
        if not (a.is_watertight and b.is_watertight):
            return [result(name, "key_no_overlap", False, note="a mesh is not watertight; overlap not measured")]
        return notch_key_results(name, a, b, joint)
    raise ValueError(f"mate {name}: unknown joint method {method}")


def run(job_dir: Path, job: str | None = None) -> dict[str, Any]:
    """Build the report; raises ValueError for an unusable manifest."""
    manifest = load_json(job_dir / "parts.manifest.json", "parts.manifest")
    parts = {p["name"]: p for p in manifest["parts"]}
    results: list[dict[str, Any]] = []
    meshes: dict[str, trimesh.Trimesh] = {}
    for mate in manifest["mates"]:
        if "joint" not in mate:
            continue
        for key in ("a", "b"):
            if mate[key] not in parts:
                raise ValueError(f"mate {mate['name']} names unknown part {mate[key]}")
            if mate[key] not in meshes:
                meshes[mate[key]] = _load(job_dir / parts[mate[key]]["stl"])
        results += check_joint(mate, meshes)
    if not results:
        results = [result("joints", "joints_declared", True, 0, note="no mate declares a joint")]
    return make_report("gate", results, job or manifest["job"])


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="joint_check", description="Check the declared joints of a parts manifest.")
    parser.add_argument("--job-dir", required=True)
    parser.add_argument("--job")
    parser.add_argument("--out")
    try:
        args = parser.parse_args(argv)
    except SystemExit as exc:
        return EXIT_ERROR if exc.code else 0
    try:
        report = run(Path(args.job_dir), args.job)
    except (OSError, ValueError, KeyError, jsonschema.ValidationError) as exc:
        print(f"joint_check: {exc}", file=sys.stderr)
        return EXIT_ERROR
    return finish(report, args.out)


if __name__ == "__main__":
    sys.exit(main())
