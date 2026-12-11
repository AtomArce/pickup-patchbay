"""Check the parts fit together as one print. Run from pipelines/ref-to-print:

  uv run python jobs/super-crown-built/assembly_check.py [--json OUT]

  overlaps  volume shared by each pair of parts (manifold3d booleans); should be ~0 (seated, not interpenetrating)
  seating   for every shell of every part, the gap to the nearest other part; 0 = touching. A shell with a
            gap is a loose piece.
  volume    total of the parts vs the original's
"""

from __future__ import annotations

import argparse
import itertools
import json
import sys
from pathlib import Path

import manifold3d as mf
import numpy as np
import trimesh

HERE = Path(__file__).resolve().parent
PARTS = ["band", "cushion", "sides", "balls", "eyes", "highlights"]
ORIGINAL = HERE.parent / "super-crown" / "source" / "supercrown.stl"


def to_manifold(m: trimesh.Trimesh) -> mf.Manifold:
    return mf.Manifold(mf.Mesh(vert_properties=np.asarray(m.vertices, np.float32),
                               tri_verts=np.asarray(m.faces, np.uint32)))


def shells(m: trimesh.Trimesh):
    comps = trimesh.graph.connected_components(m.face_adjacency, nodes=np.arange(len(m.faces)), engine="scipy")
    return [m.submesh([c], append=True) for c in comps]


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--source", default=str(HERE / "source"))
    ap.add_argument("--json")
    a = ap.parse_args(argv)
    meshes = {p: trimesh.load(Path(a.source) / f"{p}.stl") for p in PARTS}
    mans = {p: to_manifold(m) for p, m in meshes.items()}
    out = {"manifold_status": {p: str(m.status()) for p, m in mans.items()}, "overlaps_mm3": {}, "seating": {}}
    for x, y in itertools.combinations(PARTS, 2):
        v = (mans[x] ^ mans[y]).volume()
        if v > 1e-6:
            out["overlaps_mm3"][f"{x}/{y}"] = round(v, 4)
    out["max_overlap_mm3"] = max(out["overlaps_mm3"].values(), default=0.0)
    for p in PARTS:
        others = trimesh.util.concatenate([meshes[q] for q in PARTS if q != p])
        pq = trimesh.proximity.ProximityQuery(others)
        gaps = []
        for s in shells(meshes[p]):
            _, dist, _ = pq.on_surface(s.vertices)
            gaps.append(round(float(dist.min()), 4))
        out["seating"][p] = {"shells": len(gaps), "max_gap_mm": max(gaps), "gaps_mm": gaps}
    out["loose_pieces"] = sum(1 for p in PARTS for g in out["seating"][p]["gaps_mm"] if g > 0.01)
    orig = trimesh.load(ORIGINAL)
    total = sum(float(m.volume) for m in meshes.values())
    out["volume"] = {
        "parts_total_mm3": round(total, 1), "original_mm3": round(float(orig.volume), 1),
        "diff_pct": round((total - orig.volume) / orig.volume * 100, 2),
        "note": "parts are disjoint (see overlaps), so their sum is the assembly's volume",
    }
    text = json.dumps(out, indent=2)
    print(text)
    if a.json:
        Path(a.json).write_text(text + "\n")
    return 0


if __name__ == "__main__":
    sys.exit(main())
