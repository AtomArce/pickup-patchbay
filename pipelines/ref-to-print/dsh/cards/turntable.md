---
# Pointer card (Dec 2026): turntables now run as ICM workflows in ai-vfx-lab, not from a hand-copied card.
# Cards for the model stages are rendered from the stage contracts by dsh's stage_card.py. This file is kept so
# old links land somewhere; it is not meant to be queued (it has no job and its check always fails).
id: DSG-turntable-pointer
repo: pickup-patchbay
branch: design/turntable-pointer
owns:
  - plan-out/
check: "echo 'turntable runs from ai-vfx-lab/workflows/{lookdev,turntable}: see this card' && exit 1"
title: Turntable (pointer to the lookdev + turntable ICM workflows)
model: flash-q4
timeout_s: 60
---
## Where turntables run now
Two ICM workflows in `~/dev/ai-vfx-lab/workflows/` (one fresh session per stage, files on disk as the handoff):

| Workflow | Stage | Host | Who | What |
|---|---|---|---|---|
| lookdev | 01_probe | mini | script | `viz/probe.py`: STL stats, ranked smooth islands, island sheet |
| lookdev | 02_look | ciara | flash-q4 card | writes `params.json`: materials, colour regions, lights |
| lookdev | 03_preview | mini | script | `turntable.py --quick --do build,ortho,check,render` + `turntable_check --quick` |
| lookdev | 04_review | ciara | flash-q4 card | Atom's notes → numbered param changes; **look gate** |
| turntable | 01_shot | ciara | flash-q4 card | camera, motion, render settings only |
| turntable | 02_render | mini | script | full render + `turntable_check` (about 15 min on Metal) |
| turntable | 03_deliver | mini | script | copies the job into `pickup-patchbay/.../jobs/<job>/` after Atom says ship |

**Blender runs on the mini; the agent runs on ciara.** No model on the mini during this work, so its GPU stays in
VFX mode. Model stages never call Blender: they edit JSON and look at committed JPG sheets.

## Render a stage card
```bash
uv run --project ~/dev/dsh python ~/dev/dsh/workflows/tools/stage_card.py ~/dev/ai-vfx-lab/workflows/jobs/<run>/lookdev/stages/02_look --run <tag>
```
Send it to ciara with `bin/dsh-send <card> --wait --apply`. `stage_card` refuses mini stages: run the `## Check`
command from that stage's contract on the mini (`python3 workflows/tools/blender_stage.py <probe|preview|render|deliver>`).

## What changed from the cuff-era card (8 Dec)
- The model no longer runs `blender_run` on ciara's Gateway (Blender 4.2, 2-minute job cap). Blender is the mini's
  5.2.5 with Metal, run by `workflows/tools/blender_stage.py`.
- Colour judgement uses the 6-view ortho sheet (`--do ortho`), not four 3/4 check frames.
- Single-solid models get colour from `regions` (islands, rules, two-tone masks), learned on the super-crown.
- A `--quick` preview and Atom's look gate come before any full render.

The full params reference and the history of the three jobs: `docs/turntable-workflow.md`.
