---
# One-shot smoke card: proves a headless dsh-run session on staging gets the Blender tools and that
# the host Gateway's headless Blender can write into the run's worktree. Not part of the trial score.
id: PPB-B00
repo: pickup-patchbay
branch: ref-to-print/PPB-B00-blender-smoke
owns:
  - pipelines/ref-to-print/jobs/chain-chomp-blender/smoke/
check: "cd pipelines/ref-to-print && uv run python -c \"import trimesh,sys; m=trimesh.load('jobs/chain-chomp-blender/smoke/cube.stl', force='mesh'); e=[round(x,3) for x in m.extents]; print('extents', e, 'watertight', m.is_watertight); sys.exit(0 if e==[10.0,10.0,10.0] and m.is_watertight else 1)\""
title: Blender smoke test (doctor + headless export)
model: flash
timeout_s: 900
---
## Goal
Show that the Blender tools work from this session.

1. Call `blender_session` with `action="doctor"` and note whether the addon reports `kind` ok.
2. Use `blender_run` to submit a **headless** job (`kind="headless"`) whose Python script clears the scene,
   adds a cube of size 10 (`bpy.ops.mesh.primitive_cube_add(size=10)`) and exports it with
   `bpy.ops.wm.stl_export(filepath=<ABSOLUTE path of pipelines/ref-to-print/jobs/chain-chomp-blender/smoke/cube.stl in this worktree>)`.
   Create the `smoke/` folder from the script with `os.makedirs(..., exist_ok=True)`. Wait for the job to finish.
3. Write `pipelines/ref-to-print/jobs/chain-chomp-blender/smoke/notes.md` with the doctor result and the
   headless job id and status.

Do not write the STL yourself: it must come from Blender. Do not edit anything outside `smoke/`.

## Check
The check loads `smoke/cube.stl` and needs a watertight 10 x 10 x 10 mm cube.
