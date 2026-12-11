"""Measure the built parts against the downloaded STL (the bar). Run from pipelines/ref-to-print:

  uv run python jobs/super-crown-built/compare.py [--json OUT] [--masks DIR]

Both are in the same frame (+Y up, front +Z, mm), so nothing is re-oriented or rescaled. Reports:
  bbox      overall extents of the union of parts vs the original, % difference per axis
  iou       orthographic silhouette IoU, front (look along -Z), side (along -X), top (along -Y), 0.1 mm pixels
  parts     per part: triangles, watertight, winding, volume, bodies, open edges, non-manifold edges
The masks (white = both, red = original only, blue = build only) are written with --masks.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

import numpy as np
import trimesh
from PIL import Image, ImageDraw

HERE = Path(__file__).resolve().parent
ORIGINAL = HERE.parent / "super-crown" / "source" / "supercrown.stl"
PARTS = ["band", "cushion", "sides", "balls", "eyes", "highlights"]
PX = 0.1  # mm per pixel
VIEWS = {"front": (0, 1), "side": (2, 1), "top": (0, 2)}  # (image u axis, image v axis) in mesh coords


def silhouette(meshes, axes, lo, shape) -> np.ndarray:
    img = Image.new("1", shape, 0)
    d = ImageDraw.Draw(img)
    for m in meshes:
        tri = m.triangles[:, :, list(axes)]
        uv = (tri - lo) / PX
        uv[:, :, 1] = shape[1] - 1 - uv[:, :, 1]
        for t in uv:
            d.polygon([tuple(p) for p in t], fill=1, outline=1)
    return np.array(img, dtype=bool)


def mesh_stats(m: trimesh.Trimesh) -> dict:
    edges = m.edges_sorted
    _, counts = np.unique(edges, axis=0, return_counts=True)
    return {
        "triangles": int(len(m.faces)),
        "watertight": bool(m.is_watertight),
        "winding_consistent": bool(m.is_winding_consistent),
        "volume_mm3": round(float(m.volume), 1),
        "bodies": int(len(trimesh.graph.connected_components(m.face_adjacency, nodes=np.arange(len(m.faces)), engine="scipy"))),
        "open_edges": int((counts == 1).sum()),
        "nonmanifold_edges": int((counts > 2).sum()),
        "degenerate_faces": int((m.area_faces < 1e-10).sum()),
    }


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--source", default=str(HERE / "source"))
    ap.add_argument("--json")
    ap.add_argument("--masks")
    a = ap.parse_args(argv)
    orig = trimesh.load(ORIGINAL)
    parts = {p: trimesh.load(Path(a.source) / f"{p}.stl") for p in PARTS}
    built = trimesh.util.concatenate(list(parts.values()))

    ob, bb = orig.bounds, built.bounds
    oe, be = ob[1] - ob[0], bb[1] - bb[0]
    out = {
        "bbox": {
            "original_mm": [round(float(x), 2) for x in oe],
            "built_mm": [round(float(x), 2) for x in be],
            "diff_pct": [round(float((b - o) / o * 100), 2) for o, b in zip(oe, be)],
            "original_min": [round(float(x), 2) for x in ob[0]],
            "built_min": [round(float(x), 2) for x in bb[0]],
        },
        "iou": {},
        "parts": {p: mesh_stats(m) for p, m in parts.items()},
        "original": mesh_stats(orig),
    }
    lo_all = np.minimum(ob[0], bb[0]) - 1
    hi_all = np.maximum(ob[1], bb[1]) + 1
    for view, axes in VIEWS.items():
        lo = lo_all[list(axes)]
        hi = hi_all[list(axes)]
        shape = tuple(int(x) for x in np.ceil((hi - lo) / PX))
        so = silhouette([orig], axes, lo, shape)
        sb = silhouette(list(parts.values()), axes, lo, shape)
        inter, union = (so & sb).sum(), (so | sb).sum()
        out["iou"][view] = {
            "iou": round(float(inter / union), 4),
            "original_only_mm2": round(float((so & ~sb).sum() * PX * PX), 1),
            "built_only_mm2": round(float((sb & ~so).sum() * PX * PX), 1),
        }
        if a.masks:
            rgb = np.zeros(so.shape + (3,), np.uint8)
            rgb[so & sb] = (235, 235, 235)
            rgb[so & ~sb] = (220, 40, 40)
            rgb[sb & ~so] = (40, 90, 230)
            Path(a.masks).mkdir(parents=True, exist_ok=True)
            Image.fromarray(rgb).save(Path(a.masks) / f"iou-{view}.png")
    text = json.dumps(out, indent=2)
    print(text)
    if a.json:
        Path(a.json).write_text(text + "\n")
    return 0


if __name__ == "__main__":
    sys.exit(main())
