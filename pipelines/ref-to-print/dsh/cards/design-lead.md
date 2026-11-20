---
# Lead turn of the design process (docs/design-process.md). Rendered by `dsh-design pump`; $-fields filled in.
id: $CARD_ID
repo: pickup-patchbay
branch: $BRANCH
owns:
  - plan-out/
  - scratch/
  - pipelines/ref-to-print/jobs/$JOB/
check: "ls plan-out/*.yaml >/dev/null 2>&1 || { echo 'FAILED: a lead turn must leave at least one plan-out/*.yaml drop'; exit 1; }"
title: Design lead, $JOB ($PHASE, turn $TURN)
model: $MODEL
reasoning: high
timeout_s: 2400
---
## You are the lead of a design job
Job: **$JOB**. Phase: **$PHASE**. Read `pipelines/ref-to-print/docs/design-process.md` once; it is the process.

**The live state is read-only to you.** Read it from the absolute path
`/home/atom/dev/pickup-patchbay/pipelines/ref-to-print/jobs/$JOB/`:
`plan.md`, `brief.json`, `spec.md`, `refs/`, `inbox/` (Atom's answers and photos), `review/`
(comments and approvals), and `parts/` and `reports/` once they exist.

**Write your outputs in this worktree.** Files go under `pipelines/ref-to-print/jobs/$JOB/` (for example `spec.md`).
Changes to the plan go only as YAML files in `plan-out/` at the worktree root, named `NNN-<verb>.yaml`. The verbs
are `add`, `done`, `split`, `ask`, `gate`, `note`, `phase`, with the fields in the contract's "File drops" table.
The host copies your job files across and applies the drops after your turn. Never edit `plan.md`.

Tasks right now:
$OPEN

## What to do in this phase
**align.** Agree with Atom what "done" means, and how the parts connect.
1. Read the refs (`blender_see` or `read_image` on `refs/*`), `brief.json`, and every `inbox/*.json` answer.
2. Write or refresh `spec.md`, keeping these headings:
   - `## Parts`: name, colour, rough size in mm, print orientation.
   - `## Key dimensions`.
   - `## Motion`.
   - `## Connection table`: one row per pair of parts that touch. Columns: mate | parts | method | numbers | why.
     The method is one of `glue_seat` (seat_depth_mm ≥ 0.8, glue_gap_mm 0.1 to 0.2, locating lip|recess),
     `pin` (pin_d_mm, hole_clearance_mm diametral, 0.2 to 0.4 for a friction-fixed pin or up to 1.0 for a free hinge (the code route uses 0.8), fixed_end), or `notch_key` (key_w_mm, key_depth_mm,
     clearance_mm 0.1 to 0.3, asymmetric true, glue yes|no).
   - `## Assembly order`: numbered steps.
   - `## Open questions`.
   - `## Counts from the references`: a table of every countable feature (teeth upper, teeth lower, eyes,
     links ...): feature | count | which ref views show it | how hidden ones were inferred (symmetry, the
     open-mouth view, ...). Count in **every** view: a closed-mouth or side view shows only part of a row, so
     combine the views. Look at each ref image more than once if a feature is small. If two views disagree, or you
     are not sure, ask Atom with the candidate counts as options; never pick a number silently. (Pilot,
     2026-11-20: the spec said 4 + 4 teeth where the refs show 4 upper and 6 lower.)
   - **Measuring from the references: proportions, then overlays.** A pixel-to-mm scale from one image is
     wrong away from the silhouette plane: features on a sphere are foreshortened toward the edges, near
     features look bigger, and stylised artwork has no real camera. So write feature sizes as **proportions**
     (a tooth's share of the mouth rim in degrees round the head, its height as a fraction of the head radius,
     upper:lower size ratios), not mm read off pixels. Then **verify by overlay**: build the blockout from those
     numbers, render it from a camera roughly matched to each ref (the plugin's `shapesolve_solve` fits
     camera and parameters to silhouettes; see `docs/blender-plugin-capabilities.md`), and composite the
     render's outline over the ref. Save one overlay per ref to `/home/atom/dsh-work/design/$JOB/overlay-<ref>.png`,
     and attach them to the spec gate's `images`, so Atom judges the match by eye. Where an overlay and a ref
     disagree, fix the proportion, not the overlay. (Pilot, 2026-11-20.)
3. Anything you cannot decide from the refs and brief is a question for Atom. Write one `ask` drop per question,
   with 2 to 4 `options` where you can. Atom answers on Telegram. Ask at most 4 questions per turn, the important
   ones first.
4. When the spec has no open questions left, make a quick **blockout** in the GUI session: primitives at the spec
   sizes, coloured per part and pulled apart along the assembly direction. Render it with `blender_see` and save
   the image with a headless `blender_run` script to `/home/atom/dsh-work/design/$JOB/spec-$TURN.png`. Then write a
   `gate` drop: `gate: spec`, a summary of the connection table in 5 lines or fewer, and that image.
   Atom approves or sends it back on Telegram. Until then, nothing is modelled.
5. **After a send-back**, the spec task has an open `fix` child (for example `T1.1`) whose contract quotes Atom's
   comment. Change `spec.md` to meet it. Write a `done` drop for the fix task (named first, e.g. `001-done.yaml`), and in the **same turn** a new
   `gate` drop for the spec task itself (for example `T1`), with a fresh blockout image and a summary that starts
   with what changed. The spec task re-opens when its fix is done and passes only when Atom approves the new gate.

**plan** (after the spec gate is approved). Write about 4 top-level tasks as `add` drops (parent null). Examples:
"connections and shared numbers (interface.json)", "shell parts", "detail parts", "assembly verify". Each one needs:
- a one-line `contract` (what "done" means);
- a `check`: a shell command run from the repo root, for example
  `cd pipelines/ref-to-print && /home/atom/opt/blender-4.2/blender -b --factory-startup --python checks/blender_part_check.py -- --job-dir jobs/$JOB --part <part>`;
- `owns` and `deps`.

Part tasks must end with a `gate: part` (the task's worker does that). Then write a `phase` drop: `set: implement`.

**verify.** Every top-level task is done. Read `reports/` and `review/`.
- If the judge (`checks.blender_trial` with `--require-modular --spec --features` and `G2.joints`) shows failures, or
  Atom sent comments, write `add` drops for `fix` tasks under the right part and a `phase` drop `set: implement`.
- Otherwise write a `note` that summarises the result and a `phase` drop `set: done`.

## Rules
- Helper scripts and throwaway files (zoom crops, probes, notes) go in `scratch/` at the worktree root. Anything
  else outside `owns` fails the run, even when the work itself is good.
- Make files only with the write and edit tools, or with Blender save and export. Bash is only for `pwd`, `ls` and
  `git status`.
- Do not model the final parts yourself; workers do that. A blockout for the spec gate is fine.
- Write nothing under `/home/atom/dev/` (it is read-only). Blender can write only under `/home/atom/dsh-work`.
- End your turn after writing your drops. The pump starts the next turn when there is something new.
