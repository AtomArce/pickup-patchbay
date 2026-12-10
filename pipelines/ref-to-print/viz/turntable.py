"""Looped product turntable from STLs, driven by params.json (schema turntable.params/1).

Headless:
    /Applications/Blender.app/Contents/MacOS/Blender -b --factory-startup --python viz/turntable.py -- \
        --job-dir jobs/<job> [--do build,ortho,check,render] [--quick]

--quick renders at half resolution and 24 samples, to views/quick-####.png and views/<job>-quick.mp4.

Inside a live Blender (MCP execute_blender_code, or dsh blender_run where args do not arrive):
    import sys, runpy
    sys.argv = ["turntable", "--", "--job-dir", "<abs job dir>", "--do", "build,check"]
    runpy.run_path("<repo>/pipelines/ref-to-print/viz/turntable.py", run_name="__main__")

Stages:
    build   factory-empty scene, import parts, orient, rig, animate, materials, lights, camera; save out_blend
    check   render the check_frames as PNG (out_check_prefix####.png) and tile them into out_check_prefix + sheet.jpg;
            frame 1 vs frame N+1 is the loop seam
    ortho   6 orthographic views of the rest pose tiled into views/ortho.jpg (views/quick-ortho.jpg with
            --quick): front, right, back / left, top, three-quarter. Judge colour regions from this sheet.
    render  render frames 1..N to out_video (H.264 MP4)

Look-dev probe (before params.json has regions): viz/probe.py. Both are run by the ICM workflows in
ai-vfx-lab/workflows/{lookdev,turntable}; docs/turntable-workflow.md is the params reference.

Scene units are metres (STL mm are scaled by 0.001), so light powers are in normal ranges.
The rig: PIVOT (bounce, Z) -> SPIN (rotation about Z) -> part meshes. The ring axis is world Z
through the origin, and the rest pose sits on the ground at z = 0.
"""

from __future__ import annotations

import json
import math
import sys
from pathlib import Path

import bpy
from mathutils import Matrix, Vector


def log(*a):
    print("TURNTABLE", *a, flush=True)


def parse_args():
    argv = sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else []
    job_dir, do, quick = Path.cwd(), "build,check,render", False
    it = iter(argv)
    for a in it:
        if a == "--job-dir":
            job_dir = Path(next(it))
        elif a == "--do":
            do = next(it)
        elif a == "--quick":
            quick = True
    return job_dir.resolve(), [s.strip() for s in do.split(",") if s.strip()], quick


# ---------------------------------------------------------------- scene

def empty_scene():
    bpy.ops.wm.read_factory_settings(use_empty=True)
    sc = bpy.context.scene
    sc.unit_settings.system = "METRIC"
    sc.unit_settings.length_unit = "MILLIMETERS"
    return sc


def import_stl(path: Path, name: str, scale: float):
    before = set(bpy.data.objects)
    bpy.ops.wm.stl_import(filepath=str(path), global_scale=scale)
    new = [o for o in bpy.data.objects if o not in before]
    if len(new) != 1:
        raise SystemExit(f"expected one object from {path}, got {len(new)}")
    ob = new[0]
    ob.name = ob.data.name = name
    ob.data.transform(ob.matrix_basis)  # the importer puts global_scale on the object: bake it into the mesh
    ob.matrix_basis = Matrix.Identity(4)
    ob.data.update()
    bpy.context.view_layer.update()  # refresh matrix_world before world_bbox reads it
    return ob


def world_bbox(obs):
    pts = [o.matrix_world @ v.co for o in obs for v in o.data.vertices]  # bound_box goes stale after mesh.transform
    lo = Vector((min(p.x for p in pts), min(p.y for p in pts), min(p.z for p in pts)))
    hi = Vector((max(p.x for p in pts), max(p.y for p in pts), max(p.z for p in pts)))
    return lo, hi


def transform_mesh(ob, m: Matrix):
    ob.data.transform(m)
    ob.data.update()


def find_seats(body, count: int, axis: int):
    """Flat round seat faces on the body's outer wall: the `count` largest groups of faces that share one normal
    (perpendicular to the ring axis) and one plane. Returns [(centre, outward normal)], in body mesh coords."""
    import numpy as np
    from collections import defaultdict

    m = body.data
    n = len(m.polygons)
    c = np.empty(n * 3); m.polygons.foreach_get("center", c); c = c.reshape(-1, 3)
    nr = np.empty(n * 3); m.polygons.foreach_get("normal", nr); nr = nr.reshape(-1, 3)
    ar = np.empty(n); m.polygons.foreach_get("area", ar)
    cen = (c.min(0) + c.max(0)) / 2
    u, v = [i for i in range(3) if i != axis]
    side = np.abs(nr[:, axis]) < 0.05
    ang = np.degrees(np.arctan2(nr[:, v], nr[:, u]))
    off = ((c - cen)[:, [u, v]] * nr[:, [u, v]]).sum(1)
    outward = off > 0
    groups = defaultdict(list)
    for i in np.nonzero(side & outward)[0]:
        groups[(round(ang[i]) % 360, round(off[i] * 2))].append(i)
    ranked = sorted(groups.values(), key=lambda ii: -ar[ii].sum())[:count]
    seats = []
    for ii in ranked:
        ii = np.array(ii)
        w = ar[ii]
        centre = (c[ii] * w[:, None]).sum(0) / w.sum()
        normal = (nr[ii] * w[:, None]).sum(0)
        seats.append((Vector(centre), Vector(normal).normalized()))
        log(f"seat: centre mm {tuple(round(x * 1000, 2) for x in centre)} normal {tuple(round(x, 3) for x in normal / np.linalg.norm(normal))} "
            f"area {w.sum() * 1e6:.0f} mm2")
    return seats


def seat_pieces(ob, body, axis: int, manual=None):
    """Split a print-layout part into its loose pieces (cones, base down on the bed) and put one on each seat of
    the body: base centre on the seat centre, cone axis along the seat's outward normal. Joined back into `ob`."""
    name = ob.name
    bpy.ops.object.select_all(action="DESELECT")
    ob.select_set(True)
    bpy.context.view_layer.objects.active = ob
    bpy.ops.object.mode_set(mode="EDIT")
    bpy.ops.mesh.select_all(action="SELECT")
    bpy.ops.mesh.separate(type="LOOSE")
    bpy.ops.object.mode_set(mode="OBJECT")
    pieces = list(bpy.context.selected_objects)
    if manual:
        seats = [(Vector(s["centre_mm"]) * 0.001, Vector(s["normal"]).normalized()) for s in manual]
    else:
        seats = find_seats(body, len(pieces), axis)
    if len(seats) != len(pieces):
        raise SystemExit(f"{name}: {len(pieces)} loose pieces but {len(seats)} seats")
    for piece, (centre, normal) in zip(pieces, seats):
        vs = [v.co for v in piece.data.vertices]
        zlo, zhi = min(v.z for v in vs), max(v.z for v in vs)
        def width(z0, z1):
            sl = [v for v in vs if z0 <= v.z <= z1]
            return max(v.x for v in sl) - min(v.x for v in sl) if sl else 0
        h = zhi - zlo
        base_low = width(zlo, zlo + 0.1 * h) >= width(zhi - 0.1 * h, zhi)  # the wide end is the base
        bx = (min(v.x for v in vs) + max(v.x for v in vs)) / 2
        by = (min(v.y for v in vs) + max(v.y for v in vs)) / 2
        base = Vector((bx, by, zlo if base_low else zhi))
        up = Vector((0, 0, 1 if base_low else -1))
        rot = up.rotation_difference(normal).to_matrix().to_4x4()
        transform_mesh(piece, Matrix.Translation(centre) @ rot @ Matrix.Translation(-base))
    bpy.ops.object.select_all(action="DESELECT")
    for piece in pieces:
        piece.select_set(True)
    keep = next(p for p in pieces if p.name == name)
    bpy.context.view_layer.objects.active = keep
    bpy.ops.object.join()
    keep.name = keep.data.name = name
    bpy.context.view_layer.update()
    log(f"{name}: seated {len(pieces)} pieces")
    return keep


def orient(parts, body, orientation: str, tol: float, placed=(), up_axis: str = "+Z"):
    """Check the attached parts sit on the body, then turn the ring axis to Z and centre it."""
    blo, bhi = world_bbox([body])
    bsize, bcen = bhi - blo, (blo + bhi) / 2
    diam = max(bsize)
    for p in parts:
        if p is body or p.name in placed:
            continue
        lo, hi = world_bbox([p])
        off = ((lo + hi) / 2 - bcen).length
        log(f"align {p.name}: centre offset from {body.name} = {off * 1000:.2f} mm ({off / diam:.3f} of diameter)")
        if off / diam > tol:
            log(f"align {p.name}: offset over tolerance {tol}; moving its bbox centre onto {body.name}'s")
            transform_mesh(p, Matrix.Translation(bcen - (lo + hi) / 2))

    axis = min(range(3), key=lambda i: bsize[i])  # the ring axis is the cuff's thinnest extent
    log(f"body size mm = {tuple(round(v * 1000, 2) for v in bsize)}; ring axis = {'XYZ'[axis]}")
    if orientation == "flat":
        rot = {0: Matrix.Rotation(math.radians(90), 4, "Y"),
               1: Matrix.Rotation(math.radians(90), 4, "X"),
               2: Matrix.Identity(4)}[axis]
    elif orientation == "upright":  # ring axis along world X, standing on edge
        rot = {0: Matrix.Identity(4),
               1: Matrix.Rotation(math.radians(90), 4, "Z"),
               2: Matrix.Rotation(math.radians(90), 4, "Y")}[axis]
    elif orientation == "as_is":  # keep the model's own up axis (up_axis turns e.g. a Y-up export to Z-up)
        rot = {"+Z": Matrix.Identity(4),
               "+Y": Matrix.Rotation(math.radians(90), 4, "X"),
               "-Y": Matrix.Rotation(math.radians(-90), 4, "X"),
               "+X": Matrix.Rotation(math.radians(-90), 4, "Y"),
               "-X": Matrix.Rotation(math.radians(90), 4, "Y"),
               "-Z": Matrix.Rotation(math.radians(180), 4, "X")}[up_axis]
    else:
        raise SystemExit(f"unknown orientation {orientation!r}")
    for p in parts:
        transform_mesh(p, rot @ Matrix.Translation(-bcen))

    blo, bhi = world_bbox([body])
    alo, _ = world_bbox(parts)
    shift = Vector((-(blo.x + bhi.x) / 2, -(blo.y + bhi.y) / 2, -alo.z))
    for p in parts:
        transform_mesh(p, Matrix.Translation(shift))
    lo, hi = world_bbox(parts)
    log(f"assembly bbox mm lo={tuple(round(v * 1000, 2) for v in lo)} hi={tuple(round(v * 1000, 2) for v in hi)}")
    return lo, hi


def face_islands(bm, crease_deg: float):
    """Group faces into smooth islands: neighbours join when their normals differ by less than crease_deg."""
    th = math.radians(crease_deg)
    owner = [-1] * len(bm.faces)
    islands = []
    for f in bm.faces:
        if owner[f.index] >= 0:
            continue
        k, stack, members = len(islands), [f], []
        owner[f.index] = k
        while stack:
            g = stack.pop()
            members.append(g)
            for e in g.edges:
                for h in e.link_faces:
                    if owner[h.index] < 0 and g.normal.angle(h.normal, 0) < th:
                        owner[h.index] = k
                        stack.append(h)
        islands.append(members)
    return islands


def apply_regions(ob, regions: dict):
    """Colour one mesh by rules, for single-solid STLs printed in several colours.

    regions = {"crease_deg": 30, "materials": {name: material spec}, "rules": [{"material": name, "where": expr}]}
    Each face takes the first rule whose `where` is true. The expression sees, in mm after orientation:
    x, y, z (face centre), r (distance from the spin axis), az (degrees, 0 = +X, -90 = front -Y),
    nx, ny, nz (unit face normal),
    rank (its island's size rank, 0 = largest), area (its island's area, mm^2), abs, min, max;
    frank, farea: the same for islands split at fine_crease_deg (optional, for small raised details).
    span: the face's longest edge, mm (long sliver triangles can reach into a small outline).
    Faces no rule matches keep the part's own material (slot 0).
    A material may be {"two_tone": {"a": spec, "b": spec, "mask": expr, "width": w}}: the mask is evaluated per
    vertex (same names, nx/ny/nz = vertex normal) and the shader shows `b` where it is above 0, blended over +-w."""
    import bmesh
    slots, masks = {}, {}
    for name, spec in regions["materials"].items():
        if "two_tone" in spec:
            attr = f"mask_{name}"
            ob.data.materials.append(two_tone_material(name, spec["two_tone"], attr))
            masks[attr] = compile(spec["two_tone"]["mask"], spec["two_tone"]["mask"], "eval")
        else:
            ob.data.materials.append(material(name, spec))
        slots[name] = len(ob.data.materials) - 1
    rules = [(slots[r["material"]], compile(r["where"], r["where"], "eval")) for r in regions["rules"]]
    bm = bmesh.new()
    bm.from_mesh(ob.data)
    bm.faces.ensure_lookup_table()
    mm2 = 1e6

    def ranked(crease):
        isl = face_islands(bm, crease)
        info = sorted(((sum(f.calc_area() for f in m) * mm2, k) for k, m in enumerate(isl)), reverse=True)
        face_rank, face_area = [0] * len(bm.faces), [0.0] * len(bm.faces)
        for i, (a, k) in enumerate(info):
            for f in isl[k]:
                face_rank[f.index], face_area[f.index] = i, a
        return isl, face_rank, face_area

    islands, rank, area = ranked(regions.get("crease_deg", 30))
    fine = regions.get("fine_crease_deg")
    frank, farea = (ranked(fine)[1:] if fine else (rank, area))
    counts = {}
    env = {"__builtins__": {}, "abs": abs, "min": min, "max": max}
    for k, members in enumerate(islands):
        for f in members:
            c = (ob.matrix_world @ f.calc_center_median()) * 1000
            n = (ob.matrix_world.to_3x3() @ f.normal).normalized()
            v = dict(env, x=c.x, y=c.y, z=c.z, r=math.hypot(c.x, c.y), az=math.degrees(math.atan2(c.y, c.x)),
                     nx=n.x, ny=n.y, nz=n.z, rank=rank[f.index], area=area[f.index],
                     frank=frank[f.index], farea=farea[f.index], span=max(e.calc_length() for e in f.edges) * 1000)
            for slot, code in rules:
                if eval(code, v):
                    f.material_index = slot
                    counts[slot] = counts.get(slot, 0) + 1
                    break
    bm.to_mesh(ob.data)
    bm.free()
    for attr, code in masks.items():  # per-vertex, so the colour edge is a smooth contour across triangles
        a = ob.data.attributes.new(attr, "FLOAT", "POINT")
        rot = ob.matrix_world.to_3x3()
        vals = []
        for vt in ob.data.vertices:
            c = (ob.matrix_world @ vt.co) * 1000
            n = (rot @ vt.normal).normalized()
            vals.append(float(eval(code, dict(env, x=c.x, y=c.y, z=c.z, r=math.hypot(c.x, c.y),
                                               az=math.degrees(math.atan2(c.y, c.x)), nx=n.x, ny=n.y, nz=n.z))))
        a.data.foreach_set("value", vals)
    names = {v: k for k, v in slots.items()}
    log(f"regions on {ob.name}: {len(islands)} islands; faces " +
        ", ".join(f"{names[s]} {n}" for s, n in sorted(counts.items())))


def two_tone_material(name, spec, attr):
    """Principled `a` where the per-vertex attribute is below 0, `b` above it, blended over +-width."""
    m = bpy.data.materials.new(name)
    m.use_nodes = True
    nt = m.node_tree
    out = nt.nodes["Material Output"]
    nt.nodes.remove(nt.nodes["Principled BSDF"])
    sh = []
    for key in ("a", "b"):
        b = nt.nodes.new("ShaderNodeBsdfPrincipled")
        set_principled(b, spec[key])
        sh.append(b)
    at = nt.nodes.new("ShaderNodeAttribute")
    at.attribute_name = attr
    mr = nt.nodes.new("ShaderNodeMapRange")
    w = spec.get("width", 0.03)
    mr.inputs["From Min"].default_value, mr.inputs["From Max"].default_value = -w, w
    mix = nt.nodes.new("ShaderNodeMixShader")
    nt.links.new(at.outputs["Fac"], mr.inputs["Value"])
    nt.links.new(mr.outputs["Result"], mix.inputs[0])
    nt.links.new(sh[0].outputs[0], mix.inputs[1])
    nt.links.new(sh[1].outputs[0], mix.inputs[2])
    nt.links.new(mix.outputs[0], out.inputs["Surface"])
    m.diffuse_color = (*spec["a"]["base"], 1)
    return m


def set_principled(b, spec):
    b.inputs["Base Color"].default_value = (*spec["base"], 1)
    b.inputs["Roughness"].default_value = spec.get("roughness", 0.4)
    b.inputs["Metallic"].default_value = spec.get("metallic", 0.0)
    for key in ("Specular IOR Level", "Specular"):
        if key in b.inputs:
            b.inputs[key].default_value = spec.get("specular", 0.5)
            break


def material(name, spec):
    m = bpy.data.materials.new(name)
    m.use_nodes = True
    set_principled(m.node_tree.nodes["Principled BSDF"], spec)
    m.diffuse_color = (*spec["base"], 1)
    return m


def rig_and_animate(sc, parts, lo, hi, motion):
    n, fps = motion["frames"], motion["fps"]
    sc.frame_start, sc.frame_end = 1, n
    sc.render.fps = fps
    pivot = bpy.data.objects.new("PIVOT", None)
    spin = bpy.data.objects.new("SPIN", None)
    for o in (pivot, spin):
        sc.collection.objects.link(o)
    spin.parent = pivot
    for p in parts:
        p.parent = spin

    turns, sign = motion.get("spin_turns", 1), motion.get("spin_direction", 1)
    spin.rotation_euler = (0, 0, 0)
    spin.keyframe_insert("rotation_euler", index=2, frame=1)
    spin.rotation_euler = (0, 0, sign * 2 * math.pi * turns)
    spin.keyframe_insert("rotation_euler", index=2, frame=n + 1)  # frame N+1 == frame 1: seamless

    diam = max(hi.x - lo.x, hi.y - lo.y)
    amp = motion.get("bounce_amp_frac", 0.04) * diam
    lift = motion.get("lift_frac", 0.0) * diam  # hover height of the lowest point of the bounce
    bounces = motion.get("bounces", 2)
    for f in range(1, n + 2):
        t = (f - 1) / n
        pivot.location.z = lift + amp * abs(math.sin(math.pi * bounces * t))
        pivot.keyframe_insert("location", index=2, frame=f)

    for ob in (spin, pivot):
        ad = ob.animation_data
        if ad and ad.action:
            for fc in fcurves(ad.action):
                for k in fc.keyframe_points:
                    k.interpolation = "LINEAR"
    log(f"motion: {n} frames @ {fps} fps, {turns} turn(s), {bounces} bounce(s), amp {amp * 1000:.2f} mm, "
        f"lift {lift * 1000:.2f} mm")
    return lift + amp  # total height the object travels above its rest pose: framing and lights use it


def fcurves(action):
    if hasattr(action, "fcurves") and len(getattr(action, "fcurves", [])):
        return list(action.fcurves)
    out = []  # Blender 4.4+ layered actions
    for layer in getattr(action, "layers", []):
        for strip in layer.strips:
            for bag in getattr(strip, "channelbags", []):
                out.extend(bag.fcurves)
    return out


def lights_world_ground(sc, lo, hi, amp, cfg_l, cfg_g):
    size = max(hi - lo) + amp
    # Camera rays see pure white; everything else is lit by a dim white world, so dark materials stay dark.
    w = bpy.data.worlds.new("white")
    w.use_nodes = True
    nt = w.node_tree
    bg = nt.nodes["Background"]
    bg.inputs["Color"].default_value = (1, 1, 1, 1)
    bg.inputs["Strength"].default_value = cfg_l.get("world_light", 0.25)
    cam_bg = nt.nodes.new("ShaderNodeBackground")
    cam_bg.inputs["Color"].default_value = (1, 1, 1, 1)
    cam_bg.inputs["Strength"].default_value = 1.0
    lp = nt.nodes.new("ShaderNodeLightPath")
    mix = nt.nodes.new("ShaderNodeMixShader")
    nt.links.new(lp.outputs["Is Camera Ray"], mix.inputs[0])
    nt.links.new(bg.outputs[0], mix.inputs[1])
    nt.links.new(cam_bg.outputs[0], mix.inputs[2])
    nt.links.new(mix.outputs[0], nt.nodes["World Output"].inputs["Surface"])
    sc.world = w

    def area(name, watts, az, el, dist_k=4.0, size_k=2.0):
        d = size * dist_k
        L = bpy.data.lights.new(name, "AREA")
        L.energy, L.size = watts, size * size_k
        ob = bpy.data.objects.new(name, L)
        az, el = math.radians(az), math.radians(el)
        ob.location = (d * math.cos(el) * math.cos(az), d * math.cos(el) * math.sin(az), d * math.sin(el))
        ob.rotation_euler = (-Vector(ob.location)).to_track_quat("-Z", "Y").to_euler()
        sc.collection.objects.link(ob)

    k = (size / 0.1) ** 2  # powers in params are for a ~100 mm subject
    # Optional per-light overrides: <name>_az, <name>_el (degrees) and <name>_size (x subject size).
    for name, az, el in (("key", -35, 45), ("fill", 145, 30), ("rim", 90, 60)):
        area(name.upper(), cfg_l[f"{name}_w"] * k, cfg_l.get(f"{name}_az", az), cfg_l.get(f"{name}_el", el),
             size_k=cfg_l.get(f"{name}_size", 2.0))

    if cfg_g.get("show", True):
        bpy.ops.mesh.primitive_plane_add(size=size * 60, location=(0, 0, -0.00005))
        g = bpy.context.object
        g.name = "GROUND"
        m = bpy.data.materials.new("ground")
        m.use_nodes = True
        b = m.node_tree.nodes["Principled BSDF"]
        v = cfg_g.get("brightness", 1.0)
        b.inputs["Base Color"].default_value = (v, v, v, 1)
        b.inputs["Roughness"].default_value = 1.0
        g.data.materials.append(m)
        g.is_shadow_catcher = True  # Cycles: shows the white background plus contact shadows


def camera(sc, lo, hi, amp, cfg):
    cen = Vector(((lo.x + hi.x) / 2, (lo.y + hi.y) / 2, (lo.z + hi.z + amp) / 2))
    radius = (Vector((hi.x, hi.y, hi.z + amp)) - Vector((lo.x, lo.y, lo.z))).length / 2
    cam = bpy.data.objects.new("CAM", bpy.data.cameras.new("CAM"))
    cam.data.lens = cfg["lens_mm"]
    cam.data.clip_start, cam.data.clip_end = 0.001, 100
    half_fov = math.atan(cam.data.sensor_width / 2 / cam.data.lens)
    d = radius * cfg.get("margin", 1.25) / math.sin(half_fov)
    az, el = math.radians(cfg["azimuth_deg"]), math.radians(cfg["elevation_deg"])
    cam.location = cen + Vector((d * math.cos(el) * math.cos(az), d * math.cos(el) * math.sin(az), d * math.sin(el)))
    cam.rotation_euler = (cen - cam.location).to_track_quat("-Z", "Y").to_euler()
    sc.collection.objects.link(cam)
    sc.camera = cam


def render_settings(sc, cfg):
    items = {e.identifier for e in sc.render.bl_rna.properties["engine"].enum_items}
    want = cfg.get("engine", "EEVEE")
    if want == "EEVEE":
        sc.render.engine = next(e for e in ("BLENDER_EEVEE", "BLENDER_EEVEE_NEXT") if e in items)
        if hasattr(sc.eevee, "taa_render_samples"):
            sc.eevee.taa_render_samples = cfg.get("samples", 64)
    else:
        sc.render.engine = "CYCLES"
        sc.cycles.samples = cfg.get("samples", 64)
        sc.cycles.use_denoising = True
        use_gpu(sc)
    sc.render.resolution_x, sc.render.resolution_y = cfg["resolution"]
    sc.render.resolution_percentage = 100
    sc.render.film_transparent = False
    sc.view_settings.view_transform = "Standard"
    sc.view_settings.look = "None"
    log(f"engine {sc.render.engine}, {cfg['resolution']}")


def use_gpu(sc):
    """Enable a Cycles GPU device. The device list lives in user preferences, not the .blend, so every Blender
    process that renders must call this (a fresh `--do render` that only reopens the file would fall back to CPU)."""
    if sc.render.engine != "CYCLES":
        return
    try:  # Metal on macOS, CUDA/OptiX on ciara; falls back to CPU
        prefs = bpy.context.preferences.addons["cycles"].preferences
        for kind in ("METAL", "OPTIX", "CUDA", "HIP"):
            try:
                prefs.compute_device_type = kind
            except TypeError:
                continue
            prefs.get_devices()
            if any(d.type == kind for d in prefs.devices):
                for d in prefs.devices:
                    d.use = d.type == kind
                sc.cycles.device = "GPU"
                break
    except Exception as e:  # noqa: BLE001
        log(f"GPU setup failed, CPU render: {e}")
    log(f"cycles device {sc.cycles.device} ({prefs.compute_device_type})")


def set_png(sc):
    s = sc.render.image_settings
    if hasattr(s, "media_type"):
        s.media_type = "IMAGE"
    s.file_format = "PNG"


def set_mp4(sc):
    s = sc.render.image_settings
    if hasattr(s, "media_type"):  # Blender 5.0+
        s.media_type = "VIDEO"
    s.file_format = "FFMPEG"
    ff = sc.render.ffmpeg
    ff.format, ff.codec = "MPEG4", "H264"
    ff.constant_rate_factor = "MEDIUM"
    ff.ffmpeg_preset = "GOOD"
    ff.gopsize = 15


# ---------------------------------------------------------------- stages

def build(job_dir: Path, P: dict):
    sc = empty_scene()
    scale = 0.001 if P.get("stl_unit_mm", True) else 1.0
    parts, body = [], None
    for spec in P["parts"]:
        ob = import_stl(job_dir / spec["stl"], spec["name"], scale)
        ob.data.materials.append(material(spec["name"].lower(), spec["material"]))
        ob.data.polygons.foreach_set("use_smooth", [False] * len(ob.data.polygons))
        log(f"imported {spec['name']}: {len(ob.data.polygons)} tris")
        parts.append(ob)
        if spec.get("role") == "body":
            body = ob
    body = body or parts[0]
    bsize = (lambda lo, hi: hi - lo)(*world_bbox([body]))
    ring_axis = min(range(3), key=lambda i: bsize[i])
    placed = set()
    for i, spec in enumerate(P["parts"]):
        if spec.get("placement") == "seats":
            parts[i] = seat_pieces(parts[i], body, ring_axis, spec.get("seats"))
            placed.add(spec["name"])
    lo, hi = orient(parts, body, P.get("orientation", "flat"), P.get("align_tolerance", 0.15), placed,
                    P.get("up_axis", "+Z"))
    for spec, ob in zip(P["parts"], parts):
        if spec.get("regions"):
            apply_regions(ob, spec["regions"])
    amp = rig_and_animate(sc, parts, lo, hi, P["motion"])
    lights_world_ground(sc, lo, hi, amp, P["lights"], P.get("ground", {}))
    camera(sc, lo, hi, amp, P["camera"])
    render_settings(sc, P["render"])
    out = job_dir / P["render"]["out_blend"]
    out.parent.mkdir(parents=True, exist_ok=True)
    bpy.ops.wm.save_as_mainfile(filepath=str(out))
    log(f"saved {out}")


def quick_mode(sc, P: dict):
    """Half resolution, 24 samples, separate output names: a fast look before the full render."""
    sc.render.resolution_percentage = 50
    if sc.render.engine == "CYCLES":
        sc.cycles.samples = 24
    P["render"]["out_check_prefix"] = "views/quick-"
    P["render"]["out_video"] = f"views/{P['job']}-quick.mp4"
    log("quick mode: 50% resolution, 24 samples")


def check(job_dir: Path, P: dict):
    sc = bpy.context.scene
    set_png(sc)
    prefix = job_dir / P["render"]["out_check_prefix"]
    prefix.parent.mkdir(parents=True, exist_ok=True)
    for f in P["render"]["check_frames"]:
        sc.frame_set(f)
        sc.render.filepath = f"{prefix}{f:04d}.png"
        bpy.ops.render.render(write_still=True)
        log(f"check frame {f} -> {sc.render.filepath}")
    frames = [Path(f"{prefix}{f:04d}.png") for f in P["render"]["check_frames"]]
    tile_images(frames, Path(f"{prefix}sheet.jpg"), cols=min(len(frames), 3))
    log(f"check sheet -> {prefix}sheet.jpg")


def render(job_dir: Path, P: dict):
    sc = bpy.context.scene
    set_mp4(sc)
    out = job_dir / P["render"]["out_video"]
    out.parent.mkdir(parents=True, exist_ok=True)
    sc.frame_start, sc.frame_end = 1, P["motion"]["frames"]
    sc.render.filepath = str(out)
    sc.render.use_file_extension = False
    bpy.ops.render.render(animation=True)
    log(f"video -> {out}")


def tile_images(paths, out: Path, cols: int = 3):
    """Tile same-size images left to right, then down, into one JPEG (white where a row is short)."""
    import numpy as np
    imgs = [bpy.data.images.load(str(p)) for p in paths]
    w, h = imgs[0].size
    rows = -(-len(imgs) // cols)
    sheet = np.ones((rows * h, cols * w, 4), dtype=np.float32)
    for i, img in enumerate(imgs):
        px = np.array(img.pixels[:], dtype=np.float32).reshape(h, w, 4)  # rows bottom-up
        r, c = divmod(i, cols)
        sheet[(rows - 1 - r) * h:(rows - r) * h, c * w:(c + 1) * w] = px
        bpy.data.images.remove(img)
    im = bpy.data.images.new("SHEET", cols * w, rows * h, alpha=False)
    im.pixels.foreach_set(sheet.ravel())
    im.filepath_raw, im.file_format = str(out), "JPEG"
    im.save()
    bpy.data.images.remove(im)


ORTHO_VIEWS = (("front", -90, 0), ("right", 0, 0), ("back", 90, 0),
               ("left", 180, 0), ("top", -90, 90), ("three-quarter", -45, 30))


def ortho_sheet(sc, out: Path, tile: int = 400, samples: int = 16, hide=("GROUND",), cols: int = 3):
    """Render the rest pose (frame 1) from 6 orthographic views and tile them into one JPEG.

    Order, left to right then down: front (-Y), right (+X), back (+Y), left (-X), top, three-quarter.
    Colour is judged here, not in 3/4 perspective frames. Restores the scene camera and render settings."""
    sc.frame_set(1)
    meshes = [o for o in sc.objects if o.type == "MESH" and o.name not in hide]
    lo, hi = world_bbox(meshes)
    cen, ext = (lo + hi) / 2, max(hi - lo)
    saved = (sc.camera, sc.render.resolution_x, sc.render.resolution_y, sc.render.resolution_percentage,
             sc.render.filepath, sc.cycles.samples if sc.render.engine == "CYCLES" else None)
    hidden = [o for o in sc.objects if o.name in hide and not o.hide_render]
    for o in hidden:
        o.hide_render = True
    cam = bpy.data.objects.new("ORTHO", bpy.data.cameras.new("ORTHO"))
    cam.data.type, cam.data.ortho_scale = "ORTHO", ext * 1.15
    cam.data.clip_start, cam.data.clip_end = 0.001, 100
    sc.collection.objects.link(cam)
    sc.camera = cam
    sc.render.resolution_x = sc.render.resolution_y = tile
    sc.render.resolution_percentage = 100
    if sc.render.engine == "CYCLES":
        sc.cycles.samples = samples
    set_png(sc)
    out.parent.mkdir(parents=True, exist_ok=True)
    tiles = []
    for name, az, el in ORTHO_VIEWS:
        az, el = math.radians(az), math.radians(el)
        d = ext * 4
        cam.location = cen + Vector((d * math.cos(el) * math.cos(az), d * math.cos(el) * math.sin(az),
                                     d * math.sin(el)))
        cam.rotation_euler = (cen - cam.location).to_track_quat("-Z", "Y").to_euler()
        if el >= math.radians(89):  # straight down: front (-Y) at the bottom of the tile
            cam.rotation_euler = (0, 0, 0)
        tmp = out.parent / f".ortho-{name}.png"
        sc.render.filepath = str(tmp)
        bpy.ops.render.render(write_still=True)
        tiles.append(tmp)
    tile_images(tiles, out, cols)
    for t in tiles:
        t.unlink()
    bpy.data.objects.remove(cam)
    for o in hidden:
        o.hide_render = False
    (sc.camera, sc.render.resolution_x, sc.render.resolution_y, sc.render.resolution_percentage,
     sc.render.filepath) = saved[:5]
    if saved[5] is not None:
        sc.cycles.samples = saved[5]
    log(f"ortho sheet -> {out}")


def main():
    job_dir, stages, quick = parse_args()
    P = json.loads((job_dir / "params.json").read_text())
    if "build" in stages:
        build(job_dir, P)
    elif bpy.data.filepath == "" or "SPIN" not in bpy.data.objects:
        bpy.ops.wm.open_mainfile(filepath=str(job_dir / P["render"]["out_blend"]))
        use_gpu(bpy.context.scene)
    if quick:
        quick_mode(bpy.context.scene, P)
    if "ortho" in stages:
        name = "quick-ortho.jpg" if quick else "ortho.jpg"
        ortho_sheet(bpy.context.scene, job_dir / "views" / name, tile=300 if quick else 400)
    if "check" in stages:
        check(job_dir, P)
    if "render" in stages:
        render(job_dir, P)
    log("done", ",".join(stages))


if __name__ == "__main__":
    main()
