"""Build a review scene for the Blender GUI: every part, coloured, in collections, saved to views/review.blend.

    /Applications/Blender.app/Contents/MacOS/Blender -b --factory-startup --python build/view_scene.py -- [--job-dir .]
    open -n -a /Applications/Blender.app --args views/review.blend      # a second Blender window on macOS

Collections: "print" (sleeve_print, horn_r, horn_l), "stand-ins" (ref_frame, ref_canopy) and
"worn canopy (guess)" (ref_canopy_worn, hidden at first: tick it in the outliner), plus "exploded"
(the horns slid out of the front of their rails, hidden at first). Solid view uses the material
colours. 1 Blender unit = 1 mm. Reads parts/*.stl only, so build first (build_all.py).
"""

from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import bpy  # noqa: E402
from mathutils import Matrix, Vector  # noqa: E402

import bpyutil  # noqa: E402
import geom  # noqa: E402

COL = {"sleeve_print": (0.06, 0.06, 0.07, 1), "mount_r": (0.06, 0.06, 0.07, 1), "mount_l": (0.06, 0.06, 0.07, 1), "horn_r": (0.70, 0.10, 0.08, 1), "horn_l": (0.70, 0.10, 0.08, 1),
       "ref_frame": (0.75, 0.75, 0.78, 1), "ref_canopy": (0.50, 0.55, 0.62, 1),
       "ref_canopy_worn": (0.35, 0.60, 0.95, 0.5)}
GROUPS = {"print": ("sleeve_print", "mount_r", "mount_l", "horn_r", "horn_l"), "stand-ins": ("ref_frame", "ref_canopy"),
          "worn canopy (guess)": ("ref_canopy_worn",)}


def collection(name, hidden=False):
    col = bpy.data.collections.new(name)
    bpy.context.scene.collection.children.link(col)
    if hidden:
        bpy.context.view_layer.layer_collection.children[name].hide_viewport = True
    return col


def part(name, verts, tris, col, colour, smooth=False):
    me = bpy.data.meshes.new(name)
    me.from_pydata(verts, [], tris)
    me.update()
    if smooth:
        me.polygons.foreach_set("use_smooth", [True] * len(me.polygons))
    mat = bpy.data.materials.new(name)
    mat.diffuse_color = colour
    me.materials.append(mat)
    ob = bpy.data.objects.new(name, me)
    col.objects.link(ob)
    return ob


def main():
    a = bpyutil.args()
    p, job = a.p, a.job_dir
    D = geom.derived(p)
    bpyutil.empty_scene()
    for group, names in GROUPS.items():
        col = collection(group, hidden=group.startswith("worn"))
        for n in names:
            if not (job / "parts" / f"{n}.stl").is_file():
                continue
            v, t = geom.read_stl(job / "parts" / f"{n}.stl")
            part(n, v, t, col, COL[n], smooth=n.startswith("horn"))
    ex = collection("exploded", hidden=True)
    fr = geom.pad_frame(p, "R")
    normal = Vector((fr[0][2], fr[1][2], fr[2][2]))
    for side in ("r", "l"):
        v, t = geom.read_stl(job / "parts" / f"horn_{side}.stl")
        n = normal.copy()
        if side == "l":
            n.x = -n.x
        if int(p["Mount_Style"]) == 2:  # plug-in horns lift straight out along the normal
            m = Matrix.Translation(n * 28.0)
        else:
            m = Matrix.Translation(Vector((0, -(D["key_len"] + 12.0), 0)) + n * 6.0)
        part(f"horn_{side}_exploded", [tuple(m @ Vector(q)) for q in v], t, ex, COL[f"horn_{side}"], smooth=True)
    note = bpy.data.texts.new("README")
    note.write(__doc__ + f"\nMount_Style {int(p['Mount_Style'])}; Canopy_Travel {p['Canopy_Travel']} (EST guess).\n")
    out = job / "views" / "review.blend"
    out.parent.mkdir(exist_ok=True)
    bpy.context.preferences.filepaths.save_version = 0
    bpy.ops.wm.save_as_mainfile(filepath=str(out))
    print(f"REVIEW {out}")


if __name__ == "__main__":
    main()
