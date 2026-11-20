"""Feature check: measurable features of the Chain Chomp head, each one naming what is wrong.

    python -m checks.feature_check --job-dir DIR [--features FILE] [--out FILE]

Reads DIR/parts.manifest.json, loads each part's STL and measures every feature in the features
file (default: chomp_features.json next to this module). Exit 0 when all pass, 1 when any fails,
2 on bad input (no manifest, bad features file, unknown measure). A missing part fails its feature.

Frame: ball centre at the origin, +X the face, +Z up, mm. The hinge axis is Y through the origin.
Alpha is the angle in the XZ plane from +X towards +Z. The jaw is built opened by REST_DEG about +Y
(a point at alpha goes to alpha - REST_DEG).

How each measure works (all of it is mesh vertices, numpy and trimesh; no CAD kernel):
- sphere_diameter: take the vertices above the 80th percentile of radius, find the most common
  radius among them (histogram mode, so the chain ring or an eye dome cannot pull the fit), keep
  vertices within 1 mm of it and fit a sphere by linear least squares. Reports the worst part.
- jaw_rest_angle: the jaw's lip is its edge at the greatest alpha. Take outer-shell vertices (radius
  within 1 mm of the fitted ball, |y| < 40 so the pole caps are out), find the greatest alpha, and
  take the median alpha of the vertices within 0.5 deg of it. The closed jaw has its lip at alpha 0
  (a 0.2 mm moving gap puts it a hair under), so the opening is minus that alpha.
- tooth_count: distance from the strip's base plane is d (upper teeth hang towards -Z from the
  roof, so d = zmax - z; lower teeth are turned back by -REST_DEG about Y, then d = z - zmin). The
  vertices with d above 60 % of the maximum are the tips. Sort them by azimuth about Z and split at
  gaps above 3 deg: one cluster per tooth.
- tooth_reach_deg: per tooth, the angle about the hinge axis between the tooth's base vertices
  (d below 20 % of max, within the tooth's azimuth window) and its tip cluster, from the
  centroids' alpha. Median over teeth.
- tip_width_min: per tooth, the vertices within 1 mm of the tooth's tip (d from its own maximum),
  extent along the tangent of the azimuth circle. Minimum over teeth.
- eye_direction: centroid of the outermost 20 % of vertices (by radius), elevation and azimuth of
  that direction. Reports the axis that is furthest from its target.
- eye_radius: the eye's axis is the direction of the centroid of its dome rim ring (the dome
  vertices of lowest radius, a ring symmetric about the axis). Dome vertices are those further than
  BALL_R - 0.5 from the origin, so the flange (about 12.5 mm) is left out. Reports the largest
  distance of a dome vertex from the axis line through the origin.
- pupil_proud: fit a sphere to the eye's dome vertices, then the pupil's farthest vertex from that
  sphere's centre, minus the dome radius (along the dome normal where the pupil stands).
- min_wall: 400 points sampled on the outer surface (radius within 0.6 mm of BALL_R); a ray goes
  inward along minus the normal and the first hit distance is the wall there. Reports the 2nd
  percentile. Seeded, so a rerun gives the same number.
- pin_on_axis: principal axis of the pin's vertices (largest-variance direction). Offset is the
  centroid's distance from the Y axis (x, z); the axis must also be within 1 deg of Y.
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path
from typing import Any, Callable

import numpy as np
import trimesh

from checks.report import EXIT_ERROR, finish, load_json, make_report, result

DEFAULT_FEATURES = Path(__file__).with_name("chomp_features.json")
BALL_R = 50.0          # interface.json ball.R
REST_DEG = 25.0        # interface.json hinge.rest_deg
PIN_ANGLE_TOL = 1.0    # degrees off Y
TOOTH_GAP_DEG = 3.0    # azimuth gap that separates two teeth
WALL_SAMPLES = 400

Measure = Callable[[dict[str, trimesh.Trimesh], dict[str, Any]], tuple[bool, float, float, str]]


# ---------------------------------------------------------------- helpers

def _rot_y(deg: float) -> np.ndarray:
    return trimesh.transformations.rotation_matrix(np.radians(deg), [0, 1, 0])


def _fit_sphere(pts: np.ndarray) -> tuple[np.ndarray, float]:
    """Linear least-squares sphere through points: |p|^2 = 2 c.p + (r^2 - |c|^2)."""
    a = np.hstack([2 * pts, np.ones((len(pts), 1))])
    sol, *_ = np.linalg.lstsq(a, (pts ** 2).sum(axis=1), rcond=None)
    centre = sol[:3]
    return centre, float(np.sqrt(max(sol[3] + centre @ centre, 0.0)))


def _outer_shell(mesh: trimesh.Trimesh) -> tuple[np.ndarray, np.ndarray, float]:
    """(outer-sphere vertices, centre, radius): the robust sphere fit described in the docstring."""
    v = np.asarray(mesh.vertices, dtype=float)
    r = np.linalg.norm(v, axis=1)
    top = r[r > np.percentile(r, 80)]
    if len(top) < 4:
        top = r
    counts, edges = np.histogram(top, bins=max(int(np.ptp(top) / 0.25), 1))
    k = int(np.argmax(counts))
    mode = (edges[k] + edges[k + 1]) / 2
    pts = v[np.abs(r - mode) < 1.0]
    centre, radius = _fit_sphere(pts)
    resid = np.abs(np.linalg.norm(pts - centre, axis=1) - radius)
    pts = pts[resid < max(0.5, 3 * float(np.median(resid)))]
    centre, radius = _fit_sphere(pts)
    return pts, centre, radius


def _alpha(p: np.ndarray) -> np.ndarray:
    return np.degrees(np.arctan2(p[..., 2], p[..., 0]))


def _azimuth(p: np.ndarray) -> np.ndarray:
    return np.degrees(np.arctan2(p[..., 1], p[..., 0]))


def _within(value: float, target: float, tol: float | None, is_min: bool) -> bool:
    if is_min:
        return value >= target
    return abs(value - target) <= (tol or 0.0) + 1e-9


def _fmt(feat: dict[str, Any]) -> str:
    if feat.get("min"):
        return f"min {feat['target']:g}"
    return f"target {feat['target']:g} +/- {feat.get('tol') or 0:g}"


# ---------------------------------------------------------------- measures

def sphere_diameter(meshes, feat):
    worst, notes = None, []
    for name, mesh in meshes.items():
        _, centre, radius = _outer_shell(mesh)
        d = 2 * radius
        notes.append(f"{name} {d:.2f} (centre off {np.linalg.norm(centre):.2f})")
        if worst is None or abs(d - feat["target"]) > abs(worst - feat["target"]):
            worst = d
    ok = all(abs(2 * _outer_shell(m)[2] - feat["target"]) <= feat["tol"] + 1e-9 for m in meshes.values())
    return ok, worst, feat["target"], "least-squares sphere fit to the outer vertices: " + "; ".join(notes)


def jaw_rest_angle(meshes, feat):
    mesh = meshes[feat["parts"][0]]
    _, centre, radius = _outer_shell(mesh)
    v = np.asarray(mesh.vertices, dtype=float)
    r = np.linalg.norm(v, axis=1)
    shell = v[(np.abs(r - radius) < 1.0) & (np.abs(v[:, 1]) < 40.0)]
    if len(shell) < 3:
        return False, float("nan"), feat["target"], "no outer shell vertices found"
    a = _alpha(shell)
    lip = float(np.median(a[a > a.max() - 0.5]))
    return None, -lip, feat["target"], "rotation about Y of the lip edge (outer shell vertices at greatest alpha)"


def _teeth_frame(mesh: trimesh.Trimesh, upper: bool) -> tuple[np.ndarray, np.ndarray]:
    """Vertices in the closed frame and their distance d from the strip's base plane."""
    v = np.asarray(mesh.vertices, dtype=float)
    if upper:
        return v, v[:, 2].max() - v[:, 2]
    v = trimesh.transformations.transform_points(v, _rot_y(-REST_DEG))
    return v, v[:, 2] - v[:, 2].min()


def _tooth_clusters(v: np.ndarray, d: np.ndarray) -> list[np.ndarray]:
    """Index arrays, one per tooth tip, sorted by azimuth."""
    idx = np.where(d > 0.6 * d.max())[0]
    az = _azimuth(v[idx])
    order = np.argsort(az)
    idx, az = idx[order], az[order]
    cuts = np.where(np.diff(az) > TOOTH_GAP_DEG)[0] + 1
    return [c for c in np.split(idx, cuts) if len(c)]


def tooth_count(meshes, feat):
    name = feat["parts"][0]
    v, d = _teeth_frame(meshes[name], name.endswith("upper"))
    n = len(_tooth_clusters(v, d))
    return n == int(feat["target"]), float(n), feat["target"], "tip clusters by azimuth (gap > 3 deg, tips above 60 % of tooth height)"


def tooth_reach_deg(meshes, feat):
    name = feat["parts"][0]
    upper = name.endswith("upper")
    v, d = _teeth_frame(meshes[name], upper)
    clusters = _tooth_clusters(v, d)
    centres = np.array([_azimuth(v[c]).mean() for c in clusters])
    half = 0.4 * float(np.median(np.diff(centres))) if len(centres) > 1 else 5.0
    az = _azimuth(v)
    base_sel = d < 0.2 * d.max()
    reaches = []
    for c, ac in zip(clusters, centres):
        base = v[base_sel & (np.abs(az - ac) < half)]
        if not len(base):
            continue
        a_tip, a_base = _alpha(v[c].mean(axis=0)), _alpha(base.mean(axis=0))
        reaches.append(float(a_base - a_tip if upper else a_tip - a_base))
    if not reaches:
        return False, float("nan"), feat["target"], "no teeth found"
    return None, float(np.median(reaches)), feat["target"], f"median over {len(reaches)} teeth of tip-to-base alpha about the hinge axis"


def tip_width_min(meshes, feat):
    name = feat["parts"][0]
    v, d = _teeth_frame(meshes[name], name.endswith("upper"))
    widths = []
    for c in _tooth_clusters(v, d):
        ac = np.radians(_azimuth(v[c]).mean())
        window = np.abs(np.degrees(np.arctan2(np.sin(np.radians(_azimuth(v)) - ac), np.cos(np.radians(_azimuth(v)) - ac)))) < 4.0
        dm = d[window].max()
        tip = v[window & (d > dm - 1.0)]
        tangent = -tip[:, 0] * np.sin(ac) + tip[:, 1] * np.cos(ac)
        widths.append(float(np.ptp(tangent)))
    if not widths:
        return False, 0.0, feat["target"], "no teeth found"
    return None, min(widths), feat["target"], f"extent of the top 1 mm of each tip along the tangent, {len(widths)} teeth"


def eye_direction(meshes, feat):
    v = np.asarray(meshes[feat["parts"][0]].vertices, dtype=float)
    r = np.linalg.norm(v, axis=1)
    c = v[r >= np.percentile(r, 80)].mean(axis=0)
    el = float(np.degrees(np.arcsin(c[2] / np.linalg.norm(c))))
    az = float(np.degrees(np.arctan2(c[1], c[0])))
    t_el, t_az = feat["target"], feat["target_az"]
    d_el, d_az = el - t_el, (az - t_az + 180) % 360 - 180
    ok = abs(d_el) <= feat["tol"] + 1e-9 and abs(d_az) <= feat["tol"] + 1e-9
    note = f"elevation {el:.1f} (target {t_el:g}), azimuth {az:.1f} (target {t_az:g}); centroid of outermost 20 % vertices"
    if abs(d_el) >= abs(d_az):
        return ok, el, t_el, note + "; worst axis elevation"
    return ok, az, t_az, note + "; worst axis azimuth"


def _eye_dome(mesh: trimesh.Trimesh) -> tuple[np.ndarray, np.ndarray]:
    """(dome vertices, unit eye axis from the dome rim ring)."""
    v = np.asarray(mesh.vertices, dtype=float)
    r = np.linalg.norm(v, axis=1)
    dome, rd = v[r > BALL_R - 0.5], r[r > BALL_R - 0.5]
    rim = dome[rd < rd.min() + 0.3]
    axis = rim.mean(axis=0)
    return dome, axis / np.linalg.norm(axis)


def eye_radius(meshes, feat):
    dome, axis = _eye_dome(meshes[feat["parts"][0]])
    off = dome - np.outer(dome @ axis, axis)
    return None, float(np.linalg.norm(off, axis=1).max()), feat["target"], "max distance of dome vertices from the eye axis"


def pupil_proud(meshes, feat):
    pupil, eye = meshes[feat["parts"][0]], meshes[feat["parts"][1]]
    dome, _ = _eye_dome(eye)
    centre, rho = _fit_sphere(dome)
    dist = np.linalg.norm(np.asarray(pupil.vertices, dtype=float) - centre, axis=1)
    return None, float(dist.max() - rho), feat["target"], f"pupil's farthest vertex beyond the eye dome sphere (radius {rho:.1f})"


def min_wall(meshes, feat):
    worst, notes = None, []
    for name, mesh in meshes.items():
        pts, centre, radius = _outer_shell(mesh)
        samples, faces = trimesh.sample.sample_surface(mesh, 8000, seed=np.random.default_rng(0))
        keep = np.abs(np.linalg.norm(samples, axis=1) - radius) < 0.6
        samples, faces = samples[keep][:WALL_SAMPLES], faces[keep][:WALL_SAMPLES]
        if not len(samples):
            return False, 0.0, feat["target"], f"{name}: no outer surface samples"
        normals = mesh.face_normals[faces]
        origins = samples - normals * 1e-3
        loc, ray, _ = mesh.ray.intersects_location(origins, -normals, multiple_hits=False)
        dist = np.full(len(samples), np.inf)
        dist[ray] = np.linalg.norm(loc - origins[ray], axis=1)
        w = float(np.percentile(dist[np.isfinite(dist)], 2)) if np.isfinite(dist).any() else float("inf")
        notes.append(f"{name} {w:.2f}")
        worst = w if worst is None else min(worst, w)
    return None, worst, feat["target"], "2nd percentile of inward ray hit distances over outer surface samples: " + "; ".join(notes)


def pin_on_axis(meshes, feat):
    v = np.asarray(meshes[feat["parts"][0]].vertices, dtype=float)
    c = v.mean(axis=0)
    axis = np.linalg.svd(v - c, full_matrices=False)[2][0]
    offset = float(np.hypot(c[0], c[2]))
    angle = float(np.degrees(np.arccos(min(abs(axis[1]), 1.0))))
    ok = offset <= feat["tol"] + 1e-9 and angle <= PIN_ANGLE_TOL
    return ok, offset, feat["target"], f"offset of centroid from the Y axis; axis {angle:.2f} deg off Y (limit {PIN_ANGLE_TOL:g})"


MEASURES: dict[str, Measure] = {
    "sphere_diameter": sphere_diameter,
    "jaw_rest_angle": jaw_rest_angle,
    "tooth_count": tooth_count,
    "tooth_reach_deg": tooth_reach_deg,
    "tip_width_min": tip_width_min,
    "eye_direction": eye_direction,
    "eye_radius": eye_radius,
    "pupil_proud": pupil_proud,
    "min_wall": min_wall,
    "pin_on_axis": pin_on_axis,
}


# ---------------------------------------------------------------- driver

def load_features(path: str | Path) -> list[dict[str, Any]]:
    doc = load_json(path)
    if doc.get("schema") != "chomp.features/1" or not isinstance(doc.get("features"), list):
        raise ValueError(f"{path} is not a chomp.features/1 file")
    for f in doc["features"]:
        for key in ("name", "parts", "measure", "target"):
            if key not in f:
                raise ValueError(f"feature {f.get('name', '?')} lacks {key}")
        if f["measure"] not in MEASURES:
            raise ValueError(f"feature {f['name']}: unknown measure {f['measure']}")
    return doc["features"]


def check_features(job_dir: str | Path, features: list[dict[str, Any]], job: str | None = None) -> dict[str, Any]:
    job_dir = Path(job_dir)
    manifest = load_json(job_dir / "parts.manifest.json")
    stls = {p["name"]: job_dir / p["stl"] for p in manifest["parts"]}
    cache: dict[str, trimesh.Trimesh | None] = {}

    def get(name: str) -> trimesh.Trimesh | None:
        if name not in cache:
            path = stls.get(name)
            cache[name] = trimesh.load(path, force="mesh") if path and path.exists() else None
        return cache[name]

    results = []
    for feat in features:
        unit, limit = feat.get("unit", ""), float(feat["target"])
        missing = [p for p in feat["parts"] if get(p) is None]
        if missing:
            results.append(result(feat["name"], feat["measure"], False, None, limit, unit, f"part {missing[0]} missing"))
            continue
        meshes = {p: get(p) for p in feat["parts"]}
        try:
            ok, value, lim, how = MEASURES[feat["measure"]](meshes, feat)
        except (ValueError, IndexError, np.linalg.LinAlgError) as exc:
            results.append(result(feat["name"], feat["measure"], False, None, limit, unit, f"measure failed: {exc}"))
            continue
        if ok is None:
            ok = _within(value, feat["target"], feat.get("tol"), bool(feat.get("min")))
        note = f"{_fmt(feat)}, measured {value:.3g}; {how}"
        results.append(result(feat["name"], feat["measure"], ok and np.isfinite(value), value, lim, unit, note))
    return make_report("gate", results, job or manifest.get("job"))


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="feature_check", description="Measure the Chain Chomp head's features.")
    parser.add_argument("--job-dir", required=True)
    parser.add_argument("--features", default=str(DEFAULT_FEATURES))
    parser.add_argument("--job")
    parser.add_argument("--out")
    try:
        args = parser.parse_args(argv)
    except SystemExit as exc:
        return EXIT_ERROR if exc.code else 0
    try:
        features = load_features(args.features)
        report = check_features(args.job_dir, features, args.job)
    except (OSError, ValueError, KeyError) as exc:
        print(f"feature_check: {exc}", file=sys.stderr)
        return EXIT_ERROR
    return finish(report, args.out)


if __name__ == "__main__":
    sys.exit(main())
