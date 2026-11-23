---
# Worker task of the design process (docs/design-process.md). Rendered by `dsh-design pump` from a plan task.
id: $CARD_ID
repo: pickup-patchbay
branch: $BRANCH
owns:
  - plan-out/
  - scratch/
$OWNS
check: "ls plan-out/*.yaml >/dev/null 2>&1 || { echo 'FAILED: end with a plan-out drop (done, split, ask or gate)'; exit 1; }"
title: $TITLE_FM
model: $MODEL
reasoning: high
timeout_s: 3600
---
## Your task: $TASK ($KIND, depth $DEPTH)
**$TITLE**

**Done means:** $CONTRACT

**The host checks this after your run:** `$CHECK`

## Where things are
- **Live job state, read-only:** `/home/atom/dev/pickup-patchbay/pipelines/ref-to-print/jobs/$JOB/`. That holds
  `spec.md` (the approved spec; its **Connection table** is binding), `plan.md`, `build/interface.json`, `build/*.blend`,
  `parts/`, `refs/`, and `review/comments.jsonl` (Atom's comments; a `fix` task quotes the one it answers).
- **Your outputs:** under `pipelines/ref-to-print/jobs/$JOB/` in this worktree. The host copies them across after
  the run.
- **The plan:** change it only through YAML drops in `plan-out/` at the worktree root (see
  `pipelines/ref-to-print/docs/design-process.md`, "File drops"). Never edit `plan.md`.

## Study tasks (Align phase)
A `study` task is one step of `pipelines/ref-to-print/docs/align-recipe.md`: sorting refs, a blockout, one camera
match, or a parameter fit. Its contract names the output. Files under `jobs/$JOB/` that are shared
(`cameras.json`, `build/interface.json`) may already exist in the live folder: read the live copy, add or change only
your part, and write the whole file to this worktree's `pipelines/ref-to-print/jobs/$JOB/`. Overlays go to
`/home/atom/dsh-work/design/$JOB/overlay/`. Finish with a `done` drop, and say in `result` what you found (for example
"camera az 28, el 6: eyes and mouth corners line up").

## How to work
- Build in the live Blender GUI session like a person: small `blender_py` steps, then `blender_see` to look.
  Use the geometry kernel (`G = __import__('sys').modules['dsh_rt_kernel'].dsh_geo_api`: `box`, `cyl`, `boolean`,
  `hole_cut`, `slots_cut`, `mirror`, `join`, `bevel`). Coordinates are mm. Cut before joining, and use one
  cutter per boolean.
- Repeated features and their seats come from the parametric tools, not hand modelling: tooth rows with
  `runpy.run_path("<W>/pipelines/ref-to-print/tools/tooth_row.py")["build_cad"](params, "/home/atom/dsh-work/design/$JOB/cad")`.
  It returns `(row, seat_cutter)`: the row is the part, and the cutter is subtracted from the plate it glues into, which
  gives an exact glue gap. The params are the approved ones in `build/interface.json` (docs/align-recipe.md step 4).
- Make every joint exactly as the spec's connection table says: the method and its numbers. A `glue_seat` needs a
  recess or lip of `seat_depth_mm` with `glue_gap_mm` clearance; a `pin` needs a hole of `pin_d_mm` plus the
  clearance; a `notch_key` must fit only one way.
- One part is one `build/<part>.blend`, with one visible mesh `CHOMP_<part>` and helpers in a hidden `cutters`
  collection, in mm units. Export and verify it with inline `blender_run` scripts (they set `sys.argv` and call
  `runpy.run_path` on `checks/blend_export.py` and `checks/blender_part_check.py`), as in
  `dsh/cards/chomp-blender-gui-v2.md`, steps 5 and 6.

## How to finish (always end with a drop)
- **Done:** write `plan-out/001-done.yaml` with `id: $TASK` and a one-line `result`. For a part, first render
  3 views and write a `gate` drop (`gate: part`, `images: [...]` under `/home/atom/dsh-work/design/$JOB/`, and a
  one-line `summary`) instead of `done`. Atom approves the part on Telegram or in the viewer.
  Before the gate, check the part against the parts it touches (a part can pass alone and still not fit):
  `/home/atom/opt/blender-4.2/blender -b --factory-startup --python checks/assembly_clash.py -- --job-dir
  jobs/$JOB --pair <part>~<neighbour> ... --swing --out /home/atom/dsh-work/design/$JOB/clash-<part>.json`.
  Put its PASS/FAIL line in the summary, and make one of the images the part assembled with its neighbours.
  If it fails, do not gate: fix it, or say what clashes in a `done` result so the lead plans the fix.
- **Too big for one run** (more than about 25 tool calls of work left): write `NNN-add.yaml` drops for the child
  tasks (parent `$TASK`, each with its own contract and check) and `NNN-split.yaml` for `$TASK`. Then stop.
  The children are pulled next.
- **Blocked on a decision only Atom can make:** write an `ask` drop with 2 to 4 options, and stop.

## Rules
- Helper scripts and throwaway files (zoom crops, probes, notes) go in `scratch/` at the worktree root. Anything
  else outside `owns` fails the run, even when the work itself is good.
Files only through the write and edit tools or Blender. Bash only for `pwd`, `ls` and `git status`. Nothing under
`/home/atom/dev/`. Do not edit anything outside `owns`.
