"""Export the built parts for the web review viewer -> views/web/<label>.glb, <label>.gltf.json
(the same glTF with its buffer embedded), <label>.mesh.json (what the review page loads: base64 vertex and
index arrays per part; the artifact sandbox refuses the glTF's data: URI) and <label>.json.

    /Applications/Blender.app/Contents/MacOS/Blender -b --factory-startup --python build/export_web.py -- \
        [--job-dir .] [--label current] [--set ...]

One mesh object per part (named as the part), Y-up as glTF expects (Blender's exporter converts),
units mm, smooth normals on the horns. The JSON beside it carries what the viewer needs that the
mesh does not: each horn's pad normal (exploded view), the design's main numbers and the build's
labels. Reads parts/*.stl only, so build first (build_all.py). Not part of the print pipeline.
"""

from __future__ import annotations

import base64
import json
import struct
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import bpy  # noqa: E402

import bpyutil  # noqa: E402
import geom  # noqa: E402

PARTS = ("sleeve_print", "mount_r", "mount_l", "horn_r", "horn_l", "ref_frame", "ref_canopy", "ref_canopy_worn")


def glb_to_embedded_json(data):
    """GLB -> glTF JSON with the binary chunk as a base64 data URI. Artifacts serve .json but not .glb."""
    jlen, _ = struct.unpack_from("<II", data, 12)
    doc = json.loads(data[20:20 + jlen])
    off = 20 + jlen
    blen, _ = struct.unpack_from("<II", data, off)
    binary = data[off + 8: off + 8 + blen]
    doc["buffers"][0]["uri"] = "data:application/octet-stream;base64," + base64.b64encode(binary).decode()
    return json.dumps(doc, separators=(",", ":"))


def meshes_b64(job):
    """What the review page loads: per part, positions (float32, viewer frame: x, z_up, -y) and
    triangle indices (uint32), each base64. The page decodes them itself: the artifact sandbox
    will not fetch the data: URI a self-contained glTF needs."""
    import array
    parts = {}
    for n in PARTS:
        stl = job / "parts" / f"{n}.stl"
        if not stl.is_file():
            continue
        v, t = geom.read_stl(stl)
        pos = array.array("f", [c for x, y, z in v for c in (x, z, -y)])
        idx = array.array("I", [i for tri in t for i in tri])
        if sys.byteorder != "little":
            pos.byteswap()
            idx.byteswap()
        parts[n] = {"v": base64.b64encode(pos.tobytes()).decode(), "i": base64.b64encode(idx.tobytes()).decode(),
                    "verts": len(v), "tris": len(t)}
    return {"schema": "bowsette.mesh/1", "frame": "x across (+x horn_r), y up, z = front (build -Y)", "parts": parts}


def main():
    extra = [lambda ap: ap.add_argument("--label", default="current")]
    a = bpyutil.args(extra=extra)
    p, job = a.p, a.job_dir
    bpyutil.empty_scene()
    for n in PARTS:
        stl = job / "parts" / f"{n}.stl"
        if not stl.is_file():
            continue
        v, t = geom.read_stl(stl)
        ob = bpyutil.object_from_pydata(n, v, t)
        if n.startswith("horn"):
            ob.data.polygons.foreach_set("use_smooth", [True] * len(ob.data.polygons))
    out = job / "views" / "web"
    out.mkdir(parents=True, exist_ok=True)
    glb = out / f"{a.label}.glb"
    bpy.ops.export_scene.gltf(filepath=str(glb), export_format="GLB", export_apply=False,
                              export_materials="NONE", export_texcoords=False, export_yup=True)
    embed = out / f"{a.label}.gltf.json"
    embed.write_text(glb_to_embedded_json(glb.read_bytes()))
    mesh_json = out / f"{a.label}.mesh.json"
    mesh_json.write_text(json.dumps(meshes_b64(job), separators=(",", ":")))
    fr = geom.pad_frame(p, "R")
    meta = {
        "label": a.label,
        "units": "mm",
        "axes": "glTF Y-up: x = across the head (+x horn_r), y = up, z = -(front to back) i.e. front is +z",
        "mount_style": int(p["Mount_Style"]),
        "horn_normal_r": [fr[0][2], fr[2][2], -fr[1][2]],
        "horn_normal_l": [-fr[0][2], fr[2][2], -fr[1][2]],
        "params": {k: p[k] for k in ("Band_Rise", "Frame_Width", "Canopy_Width", "Canopy_Travel", "Horn_Offset",
                                     "Pad_Len", "Pad_Width", "Pad_Height", "Clear", "Canopy_Gap")},
    }
    (out / f"{a.label}.json").write_text(json.dumps(meta, indent=1) + "\n")
    print(f"WEB {mesh_json} {mesh_json.stat().st_size} bytes")


if __name__ == "__main__":
    main()
