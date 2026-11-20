# Blender route (trial): dsh drives Blender through dsh-blender-plugin

Step 0 of the Blender trial (2026-11-19): a static read of the plugin, plus a Blender install on ciara. Nothing from the plugin has been installed or run yet.

## Pinned versions

| Item | Version | sha256 | Source |
|---|---|---|---|
| Blender | 4.2.23 LTS, linux-x64 | `bea0eb3146be13eae6225409a117b215184f41b7f79e799f97cb3abb8f6dc404` (matched the release `.sha256`) | download.blender.org, installed at `~/opt/blender-4.2` |
| dsh-blender-plugin (npm) | 3.1.0-alpha.1 | `9f1fd4ae6260c418dcc4a80e354b41a226e201a965c8dc6e1d8c322e21e5b426` | npm registry |
| Blender addon `dsh_blender_bridge.zip` | addon 2.0.0, from the v3.1.0-alpha.1 pre-release | `c50e04bb518f1f5aa867aaa7b7980f79ac51148acf1975042e5586201601caca` | identical to `extension/dsh_blender_bridge.zip` in the npm tarball |

Use the addon above. Do not use the one under GitHub "latest". That is v3.0.6: an older addon that *listens* on 9876 and does not work with the 3.1 plugin.

## How it connects (from source)

- **Gateway:** a Node process (`lib/runtime/gateway.js --port 39877`). It binds 127.0.0.1 only, and the host is hardcoded. It needs Node 24.9 or newer (the `engines` field). ciara's host and the dsh image both have Node 22.22.1, so this is an open risk.
- **dsh side (the plugin inside dsh):** HTTP to `127.0.0.1:<port>`.
  - It reuses a Gateway that answers `/health`. If none answers, it spawns its own.
  - `DSH_BLENDER_TEST_NO_SPAWN=1` stops the spawn. Set it in the container, so a dead relay shows up as an error instead of a second, empty Gateway.
  - Port order: `DSH_BLENDER_GATEWAY_PORT`, then `$DSH_BLENDER_CONFIG`, then the package config, then `~/.dsh/dsh-blender.config.json`, then 39877.
- **Addon:** a client of `ws://127.0.0.1:<port>/addon`. Only the port is configurable (`DSHBB_GATEWAY_PORT` or the addon preference).
- **Headless jobs** (`blender_run kind=headless`): the **Gateway** spawns `blender -b --factory-startup --python <tmp>`. It needs `DSH_BLENDER_EXE` and a writable `DSH_BLENDER_WORKDIR`.
- **Model tools (6):** `blender_session` (doctor, grants), `blender_op` (catalog, plan, loop), `blender_py` (GUI session), `blender_see` (viewport images), `blender_run` (render or headless), `blender_inspect`.
- **Export:** the `deliver_export` op writes OBJ or binary STL plus a manifest. A `printcheck` module (walls, overhangs) can be preloaded in headless jobs. There is no import op; use `bpy` in a script.

## Security (verdict: concerns, fine for a sandboxed staging trial)

- No install hooks, telemetry or non-loopback calls on the Node side. The code is not obfuscated.
- **By design, the model gets arbitrary Python as whatever user runs the Gateway and Blender** (`blender_py`, headless `script`). The plugin has no sandbox of its own, so the OS or a container must provide one.
- Addon asset APIs (Poly Haven, Sketchfab, Poly Pizza, Hyper3D, Hunyuan3D, fal) run only when invoked. They are gated by Blender's "Allow Online Access", and that gate fails open. Keep online access off, set no API keys, and block egress.
- The Gateway has no auth: any local process can drive it.
- The addon's one-click `pkexec` button runs a command taken from `/doctor` output. Never click it.

## Export note (verified on ciara)

An OBJ with normals or UVs has split vertices, and `checks.mesh_check` reads it as not watertight. Export with `bpy.ops.wm.obj_export(..., export_normals=False, export_uv=False, export_materials=False)`. A 20 mm cube then loads as 20 mm and watertight. STL from `bpy.ops.wm.stl_export` is fine as is. 1 Blender unit is 1 mm.

## Shared contract for the trial

- The job folder is `jobs/chain-chomp-blender/`, at the same absolute path on the host and in the dsh container.
- Blender writes `form/<part>.obj`, `form.manifest.json`, `parts/<part>.stl` and `parts.manifest.json`, to the existing schemas in `contracts/`.
- The judge is `uv run python -m checks.blender_trial --job-dir jobs/chain-chomp-blender --require-modular`: G0.modular, G1, G2 and silhouette IoU against `refs/ref-side.png`. It does not import bpy.
- The cards are `dsh/cards/chomp-blender-loop.md` (a loop, team solo) and `dsh/cards/chomp-blender-team.md` (`scout-impl-check`, one-shot). The dsh runner refuses `loop: true` with a non-solo team (`dsh/src/dshops/run/loop.py:86`).

## Modular build

The Blender-made design must be modular and its subcomponents independent. The contract:

- `jobs/<job>/build/interface.json` is the ONLY thing parts share. It is plain data, any JSON object: dimensions, wall, clearance, hinge axis point and direction, seat and eye positions.
- `jobs/<job>/build/<part>.py` is one script per part name in `parts.manifest.json`. Run alone, it must write `<dir>/<part>.stl` (mm, Z up):

  `<blender> -b --factory-startup --python build/<part>.py -- --interface <path/to/interface.json> --out <dir>`

- A script may use `bpy`, `bmesh`, `mathutils`, the Python stdlib and the interface file only. It must not import a sibling script (no `importlib`, `runpy` or `exec(open(` either) and must not name another part's file (`<other>.stl`, `<other>.obj`, `parts/`, `form/`).

Why: parts stay independent and share only `interface.json`, so each can be rebuilt alone. A loop can then fix one part without breaking the others, and later jobs (a walking toy, say) can reuse parts.

The judge enforces it as stage `G0.modular`, run with `--require-modular` (and whenever `DIR/build/` exists). It checks the static rules, then runs every script in a fresh temp folder holding only that script and `interface.json` (cwd there, 60 s timeout, 4 in parallel) and compares the STL with `parts/<part>.stl`: bbox within 0.05 mm per axis, volume within 1% (bbox only if either mesh is not watertight). Blender is `--blender PATH`, else env `R2P_BLENDER`, else `/home/atom/opt/blender-4.2/blender`; if that is not executable the stage fails with "blender not found at ...". A missing `build/` with `--require-modular` fails with "no build/ folder: each part needs build/<part>.py (see docs/blender-route.md#modular-build)".

## Seeded run (PPB-B03)
After PPB-B01 and PPB-B02 spent their budgets measuring the reference ([results](blender-trial-results.md)), the third card (`dsh/cards/chomp-blender-seeded.md`) is seeded and staged:
- **Seed:** `jobs/chain-chomp-blender/build/interface.json` is committed with the code route's numbers (`gen/head.py`).
- **Spec:** `checks/chomp_part_spec.json` gives the target bbox and volume of each of the 12 parts, from the code-route baseline. The judge's `--spec` flag adds stage `G0.spec` to check them.
- **Verifier between steps:** `checks/blender_part_check.py` is pure bpy, because dsh-staging has no trimesh. The model runs it after each part through `blender_run` headless, with `args` arriving in env `DSH_ARGS`. It rebuilds the part alone, then checks watertightness, normals, triangles, the spec bbox and volume, and the match with `parts/<part>.stl`.
- **Model:** `model: flash-q4` (UD-Q4_K_XL, engine swapped by the worker) with `reasoning: high`, a dsh card field added on `blender-staging`.

## Round 4 contract (PPB-B04): one `.blend` per part, judged by features
The model now builds parts in the live session, with primitives, modifiers, edit-mode tools and the plugin's ops, instead of writing CSG scripts. Lanes A, B and C build against this section and do not edit it.

**Part file.** `jobs/<job>/build/<part>.blend`, one per part in `parts.manifest.json`.
- It has exactly one visible mesh object, named `CHOMP_<part>`, and that object is the part. Modifiers may stay live; the export applies them.
- Helper and cutter objects live in a collection named `cutters`, hidden for viewport and render. They are never exported.
- Units: `scene.unit_settings.system = 'METRIC'`, `scale_length = 0.001`, `length_unit = 'MILLIMETERS'`, so 1 BU = 1 mm. Z up.
- The object's custom property `interface_keys` lists the `interface.json` keys the part uses, for example `["ball.R", "hinge.pin_r"]`.

**Independence.**
- `bpy.data.libraries` is empty: nothing is linked or appended at load.
- No text block runs code that imports or execs.
- No other part's `.blend`, STL or OBJ is referenced.
- The only shared data is `build/interface.json`, at most 16 KB.

**Export.** `checks/blend_export.py` exports a part without a GUI:
- `blender -b build/<part>.blend --factory-startup --python checks/blend_export.py -- --part <part> --out DIR` writes `DIR/<part>.stl` from the evaluated mesh of `CHOMP_<part>`, in mm and Z up, then prints `EXPORTED <path> tris=<n>`. It exits 1 with a reason if the object is missing.
- `--inspect` prints one JSON line `INSPECT {...}` with `libraries`, `visible_meshes`, `units`, `text_blocks` and `modifiers`, and exports nothing.

**Plugin arguments.** The plugin's `blender_run` `args` field is a string, and jobs drop it (`lib/runtime/execution/jobs/script/args.js` keeps only arrays). Pass arguments in `env`, for example `env={"R2P_PART_ARGS": "--job-dir <abs> --part <name>"}`. Our scripts read their arguments in this order: `R2P_PART_ARGS` (shell words) first, because the plugin's wrapper leaves a bare `--` in `sys.argv`; then the words after `--`; then `DSH_ARGS` if it is a non-empty JSON array. Child Blender processes get their arguments after `--`, with `R2P_PART_ARGS` removed from their environment. Verified through the Gateway's `/headless` route on 2026-11-19. BUT through the `blender_run` tool (the job queue, ids `job-...`), neither `args` nor `env` arrives: PPB-B05 printed `R2P_PART_ARGS = None` and `DSH_ARGS = None`. So cards call our scripts from an inline `script` that sets `sys.argv = [argv0, '--', ...]` and runs them with `runpy.run_path(..., run_name='__main__')`. The pattern is in `dsh/cards/chomp-blender-gui.md`.

**Features** (`checks/chomp_features.json`, `checks.feature_check`, judge stage `G3.features`):
`{"schema": "chomp.features/1", "features": [{"name", "parts": [...], "measure": "<kind>", "target", "tol", "unit", "source"}]}`.
- `measure` is one of `sphere_diameter`, `jaw_rest_angle`, `tooth_count`, `tooth_reach_deg`, `tip_width_min`, `eye_direction`, `eye_radius`, `pupil_proud`, `min_wall`, `pin_on_axis`.
- `source` is `brief`, `interface` or `code-route`.
- Each result is a `checks.report.result` whose part is the feature name, rule the measure, and value, limit and note filled.
- `python -m checks.feature_check --job-dir DIR [--features FILE] [--out FILE]` exits 0 when every feature passes, 1 when one fails, and 2 on bad input.

**IoU.** `G2.iou` stays in the report as advisory. It fails the run only when `--min-iou` is given explicitly.

**Memory.** `dsh-blender-gateway.service` runs with `MemoryMax=20G`, `MemorySwapMax=0` and `OOMPolicy=continue`. A runaway job is killed alone; verified 2026-11-19 with a 24 GB allocation test.
