---
# Round 4 smoke (PPB-B05): one part through the live-session .blend workflow. One-shot, 20 minutes.
id: PPB-B05
repo: pickup-patchbay
branch: ref-to-print/PPB-B05-gui-smoke
owns:
  - pipelines/ref-to-print/jobs/chain-chomp-blender/
check: "cd pipelines/ref-to-print && /home/atom/opt/blender-4.2/blender -b --factory-startup --python checks/blender_part_check.py -- --job-dir jobs/chain-chomp-blender --part hinge_pin_left 2>&1 | grep -E '^  (ok  |FAIL)|^VERIFY'; /home/atom/opt/blender-4.2/blender -b --factory-startup --python checks/blender_part_check.py -- --job-dir jobs/chain-chomp-blender --part hinge_pin_left >/dev/null 2>&1"
title: Round 4 smoke, one part in the live Blender session
model: flash
timeout_s: 1200
frozen:
  - pipelines/ref-to-print/checks/blender_part_check.py
  - pipelines/ref-to-print/checks/blend_export.py
  - pipelines/ref-to-print/checks/chomp_part_spec.json
---
## Goal
Build ONE part, `hinge_pin_left`, the way a person would in Blender: in the live GUI session, using the
plugin's tools. Save it as `jobs/chain-chomp-blender/build/hinge_pin_left.blend` and export
`jobs/chain-chomp-blender/parts/hinge_pin_left.stl`. Do not write Python build scripts for it.

The part: a solid cylinder, radius `hinge.pin_r` (2.5 mm), along +Y from y = `hinge.pin_y_inner` to
y = `hinge.pin_y_outer`, centred on the Y axis. The numbers are in `jobs/chain-chomp-blender/build/interface.json`.

## Steps (in this order)
1. `blender_session(action="doctor")`, then `blender_session(action="attach")`.
2. In the GUI session, with `blender_py`, start clean: `bpy.ops.wm.read_homefile(use_empty=True)`. Set the units
   to METRIC, `scale_length` 0.001, length unit MILLIMETERS.
3. Add the cylinder with `bpy.ops.mesh.primitive_cylinder_add(vertices=48, radius=..., depth=..., location=...,
   rotation=(pi/2, 0, 0))` and rename it `CHOMP_hinge_pin_left`. Add custom property `interface_keys` =
   `["hinge.pin_r", "hinge.pin_y_inner", "hinge.pin_y_outer"]`.
4. Look at it: `blender_see(viewpoint="viewport", mode="frame")`.
5. Check it with the plugin: `blender_op(op="audit_mesh", args={objects:["CHOMP_hinge_pin_left"]})`, and read the `verdict`.
6. Save: `bpy.ops.wm.save_as_mainfile(filepath="<W>/pipelines/ref-to-print/jobs/chain-chomp-blender/build/hinge_pin_left.blend")`.
   `W` is this worktree (`pwd`). Use absolute paths.
7. Export the STL with the exporter, so it matches what the judge does:
   `blender_run(action="submit", kind="headless", file="<W>/.../build/hinge_pin_left.blend", script_file="<W>/pipelines/ref-to-print/checks/blend_export.py", env={"R2P_PART_ARGS": "--part hinge_pin_left --out <W>/pipelines/ref-to-print/jobs/chain-chomp-blender/parts"})`,
   then `blender_run(action="collect", id=...)`, and look for `EXPORTED`.
8. Verify: `blender_run(action="submit", kind="headless", script_file="<W>/pipelines/ref-to-print/checks/blender_part_check.py", env={"R2P_PART_ARGS": "--job-dir <W>/pipelines/ref-to-print/jobs/chain-chomp-blender --part hinge_pin_left"})`,
   then collect it. Done when it prints `VERIFY hinge_pin_left PASS`.

The plugin drops `blender_run`'s `args` field. Always pass arguments in `env` as `R2P_PART_ARGS`.

## Rules
- Make files only with Blender (save/export) or the write/edit tools. No bash heredocs. Bash only for `pwd`, `ls` and `git status`.
- Write nothing under `/home/atom/dev/` (the main checkout is read-only).

## Check
```sh
cd pipelines/ref-to-print && /home/atom/opt/blender-4.2/blender -b --factory-startup --python checks/blender_part_check.py -- --job-dir jobs/chain-chomp-blender --part hinge_pin_left
```
