"""Blender-side script: export or inspect one part of a per-part .blend (bpy and stdlib only).

Run:
    blender -b build/<part>.blend --factory-startup --python checks/blend_export.py -- \
        --part NAME --out DIR [--inspect]

Arguments are read after `--` in sys.argv, else env R2P_PART_ARGS (shell words), else env DSH_ARGS
when it is a non-empty JSON array (see docs/blender-route.md, Round 4 contract).

Export writes DIR/<part>.stl (binary, mm, world transform and modifiers applied) from object
CHOMP_<part> and prints `EXPORTED <path> tris=<n>`; exit 1 with a reason when the object is missing.
--inspect prints one line `INSPECT <json>` (libraries, visible_meshes, units, text_blocks,
modifiers) and exports nothing.
"""

import argparse
import json
import os
import re
import shlex
import sys

import bpy

CODE = re.compile(r"import|exec|eval|__import__")


def get_argv() -> list[str]:
    # R2P_PART_ARGS first: the plugin's headless wrapper leaves a bare `--` in sys.argv
    if os.environ.get("R2P_PART_ARGS", "").strip():
        return shlex.split(os.environ["R2P_PART_ARGS"])
    tail = sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else []
    if tail:
        return tail
    try:
        raw = json.loads(os.environ.get("DSH_ARGS", "") or "null")
    except ValueError:
        raw = None
    if isinstance(raw, list) and raw:
        return [str(x) for x in raw]
    return []


def fail(message: str, code: int = 1) -> None:
    print(f"blend_export: {message}")
    # Exit codes only matter under `blender --python`; inside a live session just raise.
    if "--" in sys.argv:
        sys.exit(code)
    raise RuntimeError(message)


def cutter_objects() -> set:
    names = set()
    for coll in bpy.data.collections:
        if coll.name == "cutters":
            names |= {o.name for o in coll.all_objects}
    return names


def inspect(part: str) -> dict:
    cutters = cutter_objects()
    visible = sorted(o.name for o in bpy.data.objects
                     if o.type == "MESH" and not o.hide_get() and o.name not in cutters)
    units = bpy.context.scene.unit_settings
    obj = bpy.data.objects.get(f"CHOMP_{part}")
    return {
        "libraries": [lib.filepath for lib in bpy.data.libraries],
        "visible_meshes": visible,
        "units": {"system": units.system, "scale_length": units.scale_length,
                  "length_unit": units.length_unit},
        "text_blocks": [{"name": t.name, "flagged": bool(CODE.search(t.as_string()))}
                        for t in bpy.data.texts],
        "modifiers": [m.type for m in obj.modifiers] if obj else [],
    }


def export(part: str, out_dir: str) -> None:
    obj = bpy.data.objects.get(f"CHOMP_{part}")
    if obj is None:
        fail(f"object CHOMP_{part} not found in the .blend")
        return
    os.makedirs(out_dir, exist_ok=True)
    path = os.path.join(out_dir, f"{part}.stl")
    for o in bpy.context.view_layer.objects:
        o.select_set(False)
    obj.hide_set(False)
    obj.select_set(True)
    bpy.context.view_layer.objects.active = obj
    bpy.ops.wm.stl_export(filepath=path, export_selected_objects=True, apply_modifiers=True)
    mesh = obj.evaluated_get(bpy.context.evaluated_depsgraph_get()).to_mesh()
    mesh.calc_loop_triangles()
    tris = len(mesh.loop_triangles)
    print(f"EXPORTED {path} tris={tris}")


def main() -> None:
    ap = argparse.ArgumentParser(prog="blend_export")
    ap.add_argument("--part", required=True)
    ap.add_argument("--out")
    ap.add_argument("--inspect", action="store_true")
    args = ap.parse_args(get_argv())
    if args.inspect:
        print("INSPECT " + json.dumps(inspect(args.part)))
    else:
        if not args.out:
            fail("--out DIR is required to export")
        export(args.part, args.out)


main()
