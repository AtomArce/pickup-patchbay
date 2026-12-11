"""Count self-intersecting triangle pairs in STLs (Blender BVH self-overlap, as the 3D Print Toolbox does).

  /Applications/Blender.app/Contents/MacOS/Blender -b --factory-startup --python selfx_check.py -- A.stl B.stl ...

Vertices are merged at 1e-6 mm first. BVH overlap also reports coplanar triangles that only touch at a shared
corner (flat areas: groove floors, a cone apex); each reported pair that shares a vertex and lies in one plane is
re-tested in 2D with both triangles shrunk 0.1 % towards their centroids, and only an interior overlap counts.
Prints one JSON line per file: {"file", "triangles", "bvh_pairs", "touching_only", "self_intersecting_pairs"}.
"""

import json
import sys

import bmesh
import bpy
from mathutils import Vector
from mathutils.bvhtree import BVHTree
from mathutils.geometry import intersect_tri_tri_2d


def shrink(pts, k=1e-3):
    c = sum(pts, pts[0] * 0) / 3
    return [c + (p - c) * (1 - k) for p in pts]


def real_overlap(fa, fb) -> bool:
    shared = {v.index for v in fa.verts} & {v.index for v in fb.verts}
    if not shared:
        return True
    if abs(fa.normal.dot(fb.normal)) < 0.9999 or abs(fa.normal.dot(fb.verts[0].co - fa.verts[0].co)) > 1e-5:
        return False  # not coplanar: neighbours meeting at a shared corner
    n = fa.normal
    u = n.orthogonal().normalized()
    w = n.cross(u)
    ta = [Vector((p.dot(u), p.dot(w))) for p in shrink([v.co.copy() for v in fa.verts])]
    tb = [Vector((p.dot(u), p.dot(w))) for p in shrink([v.co.copy() for v in fb.verts])]
    return intersect_tri_tri_2d(*ta, *tb)


def main() -> None:
    files = sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else []
    for path in files:
        for ob in list(bpy.data.objects):
            bpy.data.objects.remove(ob, do_unlink=True)
        bpy.ops.wm.stl_import(filepath=path)
        ob = bpy.context.selected_objects[0]
        bm = bmesh.new()
        bm.from_mesh(ob.data)
        bmesh.ops.remove_doubles(bm, verts=bm.verts, dist=1e-6)
        bm.faces.ensure_lookup_table()
        tree = BVHTree.FromBMesh(bm, epsilon=0.0)
        pairs = tree.overlap(tree)
        real = [p for p in pairs if real_overlap(bm.faces[p[0]], bm.faces[p[1]])]
        print("SELFX " + json.dumps({"file": path, "triangles": len(bm.faces), "bvh_pairs": len(pairs),
                                     "touching_only": len(pairs) - len(real),
                                     "self_intersecting_pairs": len(real)}))
        bm.free()


main()
