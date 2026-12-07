"""Renders for bowsette-horns-hp (Workbench, orthographic, headless) -> views/*.png.

    /Applications/Blender.app/Contents/MacOS/Blender -b --factory-startup --python build/render.py -- [--job-dir .] [--set ...]

assembled.png          all parts seated on the stand-in headband (ref_frame, grey)
exploded.png           horns pulled out of the front of their rails and lifted, showing how they slide in
rail_closeup.png       the right pad from the front and above, horn removed: female dovetail, click bump, closed back
rail_front_seated.png  the right pad straight from the front with the horn seated (key in the slot)
section_horn.png       cross-section through the right horn's centre: the mount over/between the two rails, the
                       canopy's U at rest (grey) and worn (blue, guessed), the pad, the dovetail and the key
section_notch.png      lock 3: across the band through the click bumps and the horn's dimples, close up
section_top.png        cross-section through the top centre (no pad): the mount's own section
print_orientation.png  every printed part turned so its print_up is +Z, on a 220 x 220 bed outline
"""

from __future__ import annotations

import math
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import bpy  # noqa: E402
from mathutils import Matrix, Vector  # noqa: E402

import bpyutil  # noqa: E402
import geom  # noqa: E402

COL = {"sleeve_print": (0.08, 0.08, 0.09, 1), "mount_r": (0.08, 0.08, 0.09, 1), "mount_l": (0.08, 0.08, 0.09, 1), "horn_r": (0.75, 0.12, 0.10, 1), "horn_l": (0.75, 0.12, 0.10, 1),
       "ref_frame": (0.72, 0.72, 0.74, 1), "ref_canopy": (0.55, 0.60, 0.66, 1), "ref_canopy_worn": (0.45, 0.62, 0.85, 1), "bed": (0.85, 0.87, 0.9, 1)}
RES = (1400, 1000)


def setup():
    bpyutil.empty_scene()
    sc = bpy.context.scene
    sc.render.engine = "BLENDER_WORKBENCH"
    sc.render.resolution_x, sc.render.resolution_y = RES
    sc.render.resolution_percentage = 100
    sc.render.image_settings.file_format = "PNG"
    sh = sc.display.shading
    sh.light, sh.color_type = "STUDIO", "OBJECT"
    sh.show_cavity = True
    sh.show_shadows = False
    w = bpy.data.worlds.new("w")
    w.color = (0.96, 0.96, 0.97)
    sc.world = w
    cam = bpy.data.objects.new("cam", bpy.data.cameras.new("cam"))
    cam.data.type = "ORTHO"
    cam.data.clip_start, cam.data.clip_end = 1, 5000
    sc.collection.objects.link(cam)
    sc.camera = cam
    return sc, cam


def add(name, verts, tris, smooth=False):
    ob = bpyutil.object_from_pydata(name, verts, tris)
    ob.color = COL.get(name.split(".")[0], (0.5, 0.5, 0.5, 1))
    if smooth:
        ob.data.polygons.foreach_set("use_smooth", [True] * len(ob.data.polygons))
    return ob


def aim(cam, obs, direction, up=(0, 0, 1), margin=1.12):
    pts = [o.matrix_world @ Vector(c) for o in obs for c in o.bound_box]
    centre = sum(pts, Vector()) / len(pts)
    d = Vector(direction).normalized()
    cam.location = centre + d * 1500
    cam.rotation_euler = (-d).to_track_quat("-Z", "Y").to_euler()
    bpy.context.view_layer.update()
    inv = cam.matrix_world.inverted()
    loc = [inv @ q for q in pts]
    w = max(q.x for q in loc) - min(q.x for q in loc)
    h = max(q.y for q in loc) - min(q.y for q in loc)
    cam.data.ortho_scale = max(w, h * RES[0] / RES[1]) * margin


def shoot(sc, path):
    sc.render.filepath = str(path)
    bpy.ops.render.render(write_still=True)
    print(f"RENDER {path.name}")


def moved(verts, m):
    return [tuple(m @ Vector(v)) for v in verts]


SLAB_T = [(0, 1, 2), (0, 2, 3), (4, 6, 5), (4, 7, 6), (0, 4, 5), (0, 5, 1), (1, 5, 6), (1, 6, 2),
          (2, 6, 7), (2, 7, 3), (3, 7, 4), (3, 4, 0)]


def section(sc, cam, views, name, mesh, parts, frame, axis, look, scale, centre_local):
    """Each part EXACT-intersected with a 0.5 mm slab square to local `axis` ('x' = across the band,
    'y' = along it), viewed straight down that axis."""
    for n in parts:
        if n not in mesh:
            continue
        ob = add(n, *mesh[n])
        if axis == "x":
            box = [(x, y, z) for y in (-45.0, 45.0) for (x, z) in ((-0.25, -32.0), (0.25, -32.0), (0.25, 70.0), (-0.25, 70.0))]
        else:
            box = [(x, y, z) for x in (-45.0, 45.0) for (y, z) in ((-0.25, -32.0), (0.25, -32.0), (0.25, 70.0), (-0.25, 70.0))]
        slab = bpyutil.object_from_pydata("slab", [geom.apply(frame, q) for q in box], SLAB_T)
        bpyutil.boolean(ob, slab, "INTERSECT")
    centre = Vector(geom.apply(frame, centre_local))
    cam.location = centre - look * 400
    cam.rotation_euler = look.to_track_quat("-Z", "Y").to_euler()
    cam.data.ortho_scale = scale
    shoot(sc, views / f"{name}.png")


def main():
    a = bpyutil.args()
    p, job = a.p, a.job_dir
    D = geom.derived(p)
    views = job / "views"
    views.mkdir(parents=True, exist_ok=True)
    names = [n for n in ("sleeve_print", "mount_r", "mount_l", "horn_r", "horn_l", "ref_frame", "ref_canopy", "ref_canopy_worn")
             if (job / "parts" / f"{n}.stl").is_file()]
    mesh = {n: geom.read_stl(job / "parts" / f"{n}.stl") for n in names}
    mounts = [n for n in ("sleeve_print", "mount_r", "mount_l") if n in mesh]
    pods = int(p["Mount_Style"]) == 2
    fr = geom.pad_frame(p, "R")
    normal_r = Vector((fr[0][2], fr[1][2], fr[2][2]))
    tangent_r = Vector((fr[0][0], fr[1][0], fr[2][0]))

    def horn_move(side, back, lift):
        n = normal_r.copy()
        if side == "L":
            n.x = -n.x
        return Matrix.Translation(Vector((0, -back, 0)) + n * lift)

    # assembled
    sc, cam = setup()
    obs = [add(n, *mesh[n], smooth=n.startswith("horn")) for n in mesh]
    aim(cam, obs, (0.55, -1.0, 0.55))
    shoot(sc, views / "assembled.png")

    # exploded: pods lift the horns straight out along the normal; the dovetail slid them out the front
    sc, cam = setup()
    obs = [add(n, *mesh[n]) for n in mounts + ["ref_frame", "ref_canopy"]]
    for side in ("R", "L"):
        v, t = mesh[f"horn_{side.lower()}"]
        m = horn_move(side, 0.0, 28.0) if pods else horn_move(side, D["key_len"] + 12.0, 6.0)
        obs.append(add(f"horn_{side.lower()}", moved(v, m), t, smooth=True))
    aim(cam, obs, (0.45, -1.0, 0.5))
    shoot(sc, views / "exploded.png")

    # close-up of the right mount without its horn
    sc, cam = setup()
    for n in mounts + ["ref_frame", "ref_canopy"]:
        add(n, *mesh[n])
    centre = Vector(geom.apply(fr, (0, 0 if pods else -D["pad_y"], 1.0 if pods else D["pad_top"] - 2)))
    cam_dir = (Vector((0.25, -1.0, 0.0)) + normal_r * (1.6 if pods else 0.9)).normalized()
    cam.location = centre + cam_dir * 1500
    cam.rotation_euler = (-cam_dir).to_track_quat("-Z", "Y").to_euler()
    cam.data.ortho_scale = 52 if pods else 46
    shoot(sc, views / ("socket_closeup.png" if pods else "rail_closeup.png"))

    # sections
    sc, cam = setup()
    section(sc, cam, views, "section_horn", mesh, mounts[:2] + ["horn_r", "ref_frame", "ref_canopy", "ref_canopy_worn"],
            fr, "x", tangent_r, 64, (0.0, 0.0, 2.0))
    if pods and int(p.get("Lock_Style", 0)) == 3:  # across the band through the click notches, close up
        sn = geom.click_notches(p)[0][0]
        fn = geom.arc_frame(p, geom.s_to_t(p, sn))
        sc, cam = setup()
        section(sc, cam, views, "section_notch", mesh, ["mount_r", "horn_r"], fn, "x",
                Vector((fn[0][0], fn[1][0], fn[2][0])), 20, (0.0, 0.0, -2.0))
    if pods:
        sc, cam = setup()
        section(sc, cam, views, "section_along", mesh, ["mount_r", "horn_r", "ref_canopy", "ref_canopy_worn"],
                fr, "y", Vector((0, 1, 0)), 64, (0.0, 0.0, 6.0))
    else:
        sc, cam = setup()
        f0 = geom.arc_frame(p, 0.0)
        section(sc, cam, views, "section_top", mesh, mounts + ["ref_frame", "ref_canopy", "ref_canopy_worn"],
                f0, "x", Vector((f0[0][0], f0[1][0], f0[2][0])), 56, (0.0, 0.0, -6.0))

    # print orientation
    import json
    lane = {}
    for ln in ("sleeve", "horn"):
        lane.update(json.loads((job / "reports" / f"lane_{ln}.json").read_text())["parts"])
    sc, cam = setup()
    bed = 220.0
    bv = [(0, 0, -1), (bed, 0, -1), (bed, bed, -1), (0, bed, -1), (0, 0, 0), (bed, 0, 0), (bed, bed, 0), (0, bed, 0)]
    obs = [add("bed", bv, [(0, 2, 1), (0, 3, 2), (4, 5, 6), (4, 6, 7), (0, 1, 5), (0, 5, 4), (1, 2, 6), (1, 6, 5),
                           (2, 3, 7), (2, 7, 6), (3, 0, 4), (3, 4, 7)])]
    x_cursor, y_row, row_h = 15.0, 15.0, 0.0
    for n in mounts + ["horn_r", "horn_l"]:
        v, t = mesh[n]
        up = Vector(lane[n]["print_up"]).normalized()
        vv = moved(v, up.rotation_difference(Vector((0, 0, 1))).to_matrix().to_4x4())
        lo = [min(q[i] for q in vv) for i in range(3)]
        hi = [max(q[i] for q in vv) for i in range(3)]
        if x_cursor + hi[0] - lo[0] > bed - 10:
            x_cursor, y_row, row_h = 15.0, y_row + row_h + 15, 0.0
        off = Vector((x_cursor - lo[0], y_row - lo[1], -lo[2]))
        x_cursor += hi[0] - lo[0] + 15
        row_h = max(row_h, hi[1] - lo[1])
        obs.append(add(n, moved(vv, Matrix.Translation(off)), t, smooth=n.startswith("horn")))
    aim(cam, obs, (0.5, -0.9, 1.0))
    shoot(sc, views / "print_orientation.png")


if __name__ == "__main__":
    main()
