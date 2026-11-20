"""Camera-matched overlays: draw a model's part outlines over each reference image (Blender-side, numpy only).

How a 3D modeller checks proportions: put the reference behind a camera matched to it, then look at whether
the model sits on the picture. This does that without a GUI, so a lead agent can tune a few numbers (view
angles, lens, the design's proportions) and look again. It replaces reading mm off pixels, which perspective
gets wrong (docs/design-process.md, Align recipe).

Run (headless Blender; the plugin's blender_run drops `args`, so set sys.argv in an inline script):

    blender -b [model.blend] --factory-startup --python tools/refmatch.py -- \
        --cameras jobs/<job>/cameras.json --out <dir> [--stl a.stl b.stl ...]

The model is every visible mesh in the opened .blend (modifiers applied), plus any `--stl`. Units: mm,
Z up, the head (ball) centred at the origin unless `target` says otherwise.

cameras.json (a list; one entry per reference):
  {"ref": "/abs/path/three_quarter-01.jpg",
   "az_deg": 35, "el_deg": 8, "roll_deg": 0,  # view direction: az 0 = looking from +X (the face) toward the origin,
                                              # az 90 = from +Y (the left side); el > 0 = from above
   "lens_mm": 50, "sensor_mm": 36,            # perspective (photo); or "ortho": true for artwork
   "radius_mm": 48,                           # the ball's radius (distance and ortho scale come from it)
   "head": "auto" | {"center_px": [x, y], "radius_px": r},  # the ball's circle in the image
   "target": [0, 0, 0],                       # what the camera looks at (the ball centre)
   "name": "tq-az-30"}                        # optional: overlay file name (default: the ref's stem)
Distance is chosen so the ball's silhouette has `radius_px` in the image, and the image is shifted so it lands on
`center_px`: the camera is matched to the head, and everything else (mouth, teeth, eyes) is then a fair test.

Writes <out>/overlay-<ref stem>.png (each part's outline in its own colour over the reference) and
<out>/refmatch.json (per ref: camera used, outline agreement with the ref's foreground, and per-part pixel
bounding boxes).
"""

from __future__ import annotations

import argparse
import json
import math
import os
import shlex
import sys
from pathlib import Path

import numpy as np

PALETTE = [(255, 64, 64), (64, 200, 255), (255, 200, 0), (120, 255, 120), (255, 120, 255), (255, 140, 40),
           (160, 160, 255), (0, 255, 200), (255, 255, 255), (200, 120, 80)]


def _argv(argv: list[str]) -> list[str]:
    if os.environ.get("R2P_PART_ARGS", "").strip():
        return shlex.split(os.environ["R2P_PART_ARGS"])
    tail = argv[argv.index("--") + 1:] if "--" in argv else []
    return tail


# ---------------------------------------------------------------- geometry (pure numpy; testable without bpy)

def look_at(eye: np.ndarray, target: np.ndarray, roll_deg: float = 0.0) -> np.ndarray:
    """World->camera rotation (rows: right, up, back), camera looking from eye to target, world up +Z."""
    fwd = target - eye
    fwd = fwd / np.linalg.norm(fwd)
    up = np.array([0.0, 0.0, 1.0])
    if abs(float(fwd @ up)) > 0.999:
        up = np.array([0.0, 1.0, 0.0])
    right = np.cross(fwd, up)
    right /= np.linalg.norm(right)
    up = np.cross(right, fwd)
    r = math.radians(roll_deg)
    right, up = right * math.cos(r) + up * math.sin(r), -right * math.sin(r) + up * math.cos(r)
    return np.stack([right, up, -fwd])


def view_dir(az_deg: float, el_deg: float) -> np.ndarray:
    """Unit vector from the target toward the camera."""
    a, e = math.radians(az_deg), math.radians(el_deg)
    return np.array([math.cos(e) * math.cos(a), math.cos(e) * math.sin(a), math.sin(e)])


def camera_for(cam: dict, width: int, height: int, head: dict) -> dict:
    """Pinhole (or ortho) camera matched so the ball (radius_mm) projects to head radius_px at head center_px."""
    R = float(cam.get("radius_mm", 48.0))
    target = np.array(cam.get("target", [0.0, 0.0, 0.0]), dtype=float)
    d = view_dir(float(cam.get("az_deg", 0.0)), float(cam.get("el_deg", 0.0)))
    cx, cy = head["center_px"]
    r_px = float(head["radius_px"])
    if cam.get("ortho"):
        scale = r_px / R  # px per mm
        eye = target + d * (R * 10)
        return {"ortho": True, "scale": scale, "eye": eye, "rot": look_at(eye, target, cam.get("roll_deg", 0.0)),
                "c": (cx, cy)}
    f = float(cam.get("lens_mm", 50.0)) / float(cam.get("sensor_mm", 36.0)) * width  # focal length in px
    half = math.atan2(r_px, f)  # half-angle the ball subtends
    dist = R / math.sin(half)
    eye = target + d * dist
    return {"ortho": False, "f": f, "eye": eye, "rot": look_at(eye, target, cam.get("roll_deg", 0.0)),
            "c": (cx, cy), "dist": dist}


def project(cam: dict, pts: np.ndarray) -> np.ndarray:
    """World points (N, 3) -> pixel coords (N, 2), image y down."""
    p = (pts - cam["eye"]) @ cam["rot"].T  # camera space: x right, y up, z back (looking down -z)
    if cam["ortho"]:
        u, v = p[:, 0] * cam["scale"], p[:, 1] * cam["scale"]
    else:
        z = np.minimum(p[:, 2], -1e-6)
        u, v = cam["f"] * p[:, 0] / -z, cam["f"] * p[:, 1] / -z
    return np.stack([cam["c"][0] + u, cam["c"][1] - v], axis=1)


def raster(tris_px: np.ndarray, width: int, height: int) -> np.ndarray:
    """Fill projected triangles (M, 3, 2) into a bool mask (height, width)."""
    mask = np.zeros((height, width), dtype=bool)
    for t in tris_px:
        x0, y0 = np.floor(t.min(axis=0)).astype(int)
        x1, y1 = np.ceil(t.max(axis=0)).astype(int)
        x0, y0, x1, y1 = max(x0, 0), max(y0, 0), min(x1, width - 1), min(y1, height - 1)
        if x1 < x0 or y1 < y0:
            continue
        xs, ys = np.meshgrid(np.arange(x0, x1 + 1) + 0.5, np.arange(y0, y1 + 1) + 0.5)
        (ax, ay), (bx, by), (qx, qy) = t
        den = (by - qy) * (ax - qx) + (qx - bx) * (ay - qy)
        if abs(den) < 1e-12:
            continue
        w1 = ((by - qy) * (xs - qx) + (qx - bx) * (ys - qy)) / den
        w2 = ((qy - ay) * (xs - qx) + (ax - qx) * (ys - qy)) / den
        inside = (w1 >= 0) & (w2 >= 0) & (w1 + w2 <= 1)
        mask[y0:y1 + 1, x0:x1 + 1] |= inside
    return mask


def outline(mask: np.ndarray, width_px: int = 2) -> np.ndarray:
    """Boundary pixels of a mask, thickened to width_px."""
    m = mask
    er = m.copy()
    er[1:, :] &= m[:-1, :]
    er[:-1, :] &= m[1:, :]
    er[:, 1:] &= m[:, :-1]
    er[:, :-1] &= m[:, 1:]
    edge = m & ~er
    for _ in range(max(0, width_px - 1)):
        e2 = edge.copy()
        e2[1:, :] |= edge[:-1, :]
        e2[:-1, :] |= edge[1:, :]
        e2[:, 1:] |= edge[:, :-1]
        e2[:, :-1] |= edge[:, 1:]
        edge = e2
    return edge


def foreground(rgba: np.ndarray) -> np.ndarray:
    """The reference's subject: alpha if the image has transparency, else 'not near-white'."""
    if rgba.shape[2] == 4 and float(rgba[:, :, 3].min()) < 0.5:
        return rgba[:, :, 3] > 0.5
    return rgba[:, :, :3].min(axis=2) < 0.92


def auto_head(fg: np.ndarray) -> dict:
    """The ball's circle from the foreground's widest band (robust to a chain or stake on one side)."""
    ys, xs = np.nonzero(fg)
    if len(xs) == 0:
        raise ValueError("no foreground in the reference")
    top, bot = ys.min(), ys.max()
    cy = (top + bot) / 2.0
    r = (bot - top) / 2.0
    row = np.nonzero(fg[int(cy)])[0]
    cx = (row.min() + row.max()) / 2.0 if len(row) else xs.mean()
    if len(row) and (row.max() - row.min()) / 2.0 < r * 0.9:  # cropped: trust the width instead
        r = (row.max() - row.min()) / 2.0
    return {"center_px": [float(cx), float(cy)], "radius_px": float(r)}


# ---------------------------------------------------------------- Blender I/O

def _meshes(stls: list[str]) -> list[tuple[str, np.ndarray, np.ndarray]]:
    """(name, verts (N,3), tris (M,3)) for every visible mesh object plus the STLs, modifiers applied."""
    import bpy

    if not bpy.data.filepath:  # no .blend opened: drop the factory-startup cube, light and camera
        for ob in list(bpy.data.objects):
            bpy.data.objects.remove(ob, do_unlink=True)
    for s in stls:
        bpy.ops.wm.stl_import(filepath=s)
    out = []
    dg = bpy.context.evaluated_depsgraph_get()
    hidden = {o.name for c in bpy.data.collections if c.name == "cutters" for o in c.all_objects}
    for ob in bpy.context.scene.objects:
        if ob.type != "MESH" or ob.hide_get() or ob.name in hidden:
            continue
        me = ob.evaluated_get(dg).to_mesh()
        me.calc_loop_triangles()
        mw = np.array(ob.matrix_world)
        v = np.array([tuple(mw[:3, :3] @ np.array(x.co) + mw[:3, 3]) for x in me.vertices], dtype=float)
        t = np.array([tuple(lt.vertices) for lt in me.loop_triangles], dtype=int)
        out.append((ob.name, v, t))
    return out


def _load_ref(path: str) -> np.ndarray:
    import bpy

    img = bpy.data.images.load(path)
    w, h = img.size
    px = np.empty(w * h * 4, dtype=np.float32)
    img.pixels.foreach_get(px)
    return px.reshape(h, w, 4)[::-1]  # Blender stores bottom row first


def _save(rgba: np.ndarray, path: str) -> None:
    import bpy

    h, w = rgba.shape[:2]
    img = bpy.data.images.new(Path(path).stem, w, h, alpha=True)
    img.pixels.foreach_set(rgba[::-1].astype(np.float32).ravel())
    img.filepath_raw = path
    img.file_format = "PNG"
    img.save()


def run(a: argparse.Namespace) -> dict:
    cams = json.loads(Path(a.cameras).read_text())
    meshes = _meshes(a.stl or [])
    if not meshes:
        raise SystemExit("refmatch: no visible meshes (open a .blend or pass --stl)")
    out = Path(a.out)
    out.mkdir(parents=True, exist_ok=True)
    report = []
    for cam in cams:
        ref = _load_ref(cam["ref"])
        h, w = ref.shape[:2]
        fg = foreground(ref)
        head = auto_head(fg) if cam.get("head", "auto") == "auto" else cam["head"]
        c = camera_for(cam, w, h, head)
        over = ref.copy()
        over[:, :, :3] *= 0.75  # dim the ref so outlines read
        union = np.zeros((h, w), dtype=bool)
        parts = {}
        for i, (name, v, t) in enumerate(meshes):
            px = project(c, v)
            m = raster(px[t], w, h)
            union |= m
            col = np.array(PALETTE[i % len(PALETTE)]) / 255.0
            e = outline(m, a.line)
            over[e, :3] = col
            over[e, 3] = 1.0
            ys, xs = np.nonzero(m)
            parts[name] = None if len(xs) == 0 else [int(xs.min()), int(ys.min()), int(xs.max()), int(ys.max())]
        inter, uni = float((union & fg).sum()), float((union | fg).sum())
        name = f"overlay-{cam.get('name') or Path(cam['ref']).stem}.png"
        if any(r["overlay"].endswith("/" + name) for r in report):  # same ref twice (e.g. trying two angles)
            name = name[:-4] + f"-{len(report) + 1}.png"
        _save(over, str(out / name))
        report.append({"ref": cam["ref"], "overlay": str(out / name), "head": head,
                       "camera": {k: (v.tolist() if hasattr(v, "tolist") else v) for k, v in c.items() if k != "rot"},
                       "silhouette_iou": round(inter / uni, 4) if uni else None,
                       "legend": {n: "#%02x%02x%02x" % PALETTE[i % len(PALETTE)] for i, (n, _, _) in enumerate(meshes)},
                       "parts_px": parts})
        print(f"REFMATCH {name} iou={report[-1]['silhouette_iou']}")
    (out / "refmatch.json").write_text(json.dumps(report, indent=1))
    return {"refs": len(report)}


def main(argv: list[str]) -> None:
    p = argparse.ArgumentParser(prog="refmatch")
    p.add_argument("--cameras", required=True)
    p.add_argument("--out", required=True)
    p.add_argument("--stl", nargs="*")
    p.add_argument("--line", type=int, default=3, help="outline width in px")
    run(p.parse_args(_argv(argv)))


if __name__ == "__main__":
    main(sys.argv)
