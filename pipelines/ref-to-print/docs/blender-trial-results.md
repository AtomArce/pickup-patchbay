# Blender trial results: Chain Chomp head (2026-11-19)

This trial asked dsh, on the local `flash` model (qwen3.8-flash-next iq3_xxs) in dsh-staging, to build the six M2 head parts in Blender through dsh-blender-plugin 3.1.0-alpha.1. The judge was `checks.blender_trial --require-modular`, scored against `jobs/chain-chomp/refs/ref-side.png`. The setup is in [blender-route.md](blender-route.md) and the plugin guide is in [blender-plugin-capabilities.md](blender-plugin-capabilities.md).

## Results

| Route | G0.modular | G1 mesh | G2 fit | G2 mate | IoU (min 0.6) | Iterations | stop_reason | Turns | Tokens in / out | Wall |
|---|---|---|---|---|---|---|---|---|---|---|
| Code route (`gen/head.py`, baseline) | n/a | pass | pass | pass | **0.724** | n/a | n/a | n/a | n/a | n/a |
| PPB-B01 cold loop (no guide, job 55) | n/a | **fail** (jaw and eyes not watertight, teeth walls too thin) | pass | not measured | 0.741 | 1 (cancelled) | cancelled | n/a | n/a | n/a |
| PPB-B01 loop with guide (job 58) | **fail**: 1 of 6 scripts | no files | no files | no files | not measured | 1 of 6 | `loop_cap` (repeat-loop guard: bash 12 times in 31 calls) | 1 | 327k / 107k (18.0M cached), 249 steps | 39.9 min |
| PPB-B02 team with guide (job 59) | not run | not run | not run | not run | not run | one-shot | implementer timeout after 3600 s; check rc 2 (no `parts.manifest.json`) | scout 1, implementer 1 | 434k / 216k (23.3M cached), 337 steps | 63.0 min |
| PPB-B03 seeded loop, q4 + thinking (job 61; **seeded from the code route**, not like-for-like) | not run (killed) | 11 of 12 watertight (`body_upper` not) | pass | 1 overlap (`mouth_floor_seat` 3.1 mm3), 6 not measured (body not watertight) | **0.725** | 1 (killed in it) | error: host out of memory | 1 | not recorded (killed) | 76 min |

The cold run is invalid: it wrote into the main checkout through a read-write mount. Since then the mount is read-only and the cards carry a tripwire check. Its numbers were judged in place and are only indicative. The main checkout stayed clean for jobs 58 and 59.

## What happened

- **Loop (job 58):**
  - The loop spent iteration 1 measuring the reference image: 63 scratch scripts, including Hough transforms, line fits, circle fits and "lockjaw" scripts numbered 1 to 10.
  - It wrote a careful `scratch/derivation.md`: the head circle fit agrees with the plugin's `img_digest` to within 0.3 %, and the split plane and hinge choice are reasoned.
  - It also wrote `build/interface.json`, `build/body_upper.py` and both manifests.
  - It never exported a part. dsh's repeat-loop guard ended the session, and that guard counts as the loop cap, so no iteration 2 ever ran with the judge's feedback.
- **Team (job 59):**
  - The scout took 3 minutes.
  - The implementer used its full hour: 2 build scripts, 2 parts exported to `out/` rather than `parts/`, and no `parts.manifest.json`.
  - The two meshes are watertight but wrong:
    - `body_upper` is 6 × 46 × 11 mm, where it should be a 100 mm dome.
    - `jaw_lower` is 99 × 120 × 52 mm, wider than the head.
- **Tool use:** both runs called `blender_run` and `blender_py` often (the team called `blender_run` most), so the relay and Gateway worked under load. Most turns went to bash image analysis rather than modelling.

## Where Blender beats code, and where it doesn't

- **No wins yet.** Neither run with the guide produced a full part set. The cold run's IoU of 0.741 was a little above the code route's 0.724, but its parts were not printable, and it ran without the confinement now in place.
- **The plugin is not the bottleneck.** Doctor, headless runs, GUI `blender_py` and the relay all worked in both runs. The limit is the local model's planning: it spends its budget measuring the reference again and again instead of building a rough version of every part first and refining it after the judge's report.
- **The code route still wins:** 0.724 IoU, every stage passes, and it is deterministic and costs no tokens.

## What would change the outcome

1. Make the first step cheap. Ship the reference measurements (head circle, jaw line, scale) as a fixed `interface.json` seed. The cold and guided runs both derived the same numbers, so this is not giving the answer away. The card then asks for "all six parts, rough, exported, within 15 minutes" before any refinement.
2. Let the loop see the judge. The repeat-loop guard ended iteration 1 before the judge ran. A shorter per-iteration budget, or a guard that ends the iteration instead of the whole loop, would give the loop the feedback it exists for.
3. Spell out the output paths in the team card: the implementer wrote `out/` instead of `parts/`.
4. Try a stronger tier for the implementer (35B or a Claude tier) to see whether the problem is the model or the task size. ADR-0001 means a local engine swap needs Atom's OK.

Next step: the walking-toy redesign stays out of scope until a Blender run passes G0 to G2.

## Third run: seeded, staged, q4 with thinking (PPB-B03, 2026-11-19)
- **Setup:**
  - The card is `dsh/cards/chomp-blender-seeded.md`: `model: flash-q4`, `reasoning: high`, the committed `interface.json` seed, a 12-part build order, and the bpy verifier `checks/blender_part_check.py` after each part.
  - Two dsh fixes were needed first: the card field `reasoning`, and the batch provider patch dropping the per-run q4 model (job 60 failed with `UNKNOWN_MODEL`).
- **Result:**
  - In 76 minutes the model wrote all 12 build scripts and exported all 12 parts. 11 of the 12 pass the per-part verifier.
  - No reference measuring this time; it ported `gen/head.py` part by part.
  - The parts, judged on the host from a copy without `build/` (manifests generated from the spec, because the run had not written them yet):
    - G0.spec passes for all 12.
    - G2.fit passes.
    - IoU is 0.725.
    - `body_upper` is not watertight, so 6 mates could not be measured.
    - `mouth_floor_seat` overlaps by 3.1 mm3.
- **Why it stopped:**
  - The model's `body_upper.py` rebuild grew to 74 GB of RAM in one headless Blender job.
  - The kernel's OOM killer then stopped `dsh-queue-worker`, and the run and the q4 engine (which ran inside the worker's cgroup) went with it.
  - The engine restore was refused, and the queue was left on hold.
- **Findings:**
  - The plugin did not deliver `blender_run` `args` to the verifier the way `blender_part_check.py` expects (`DSH_ARGS`). The model worked around it with `scratch/run_check.py`, which reads the part name from a JSON file. The verifier needs fixing.
  - Headless Blender jobs need a memory cap (for example `systemd-run --user -p MemoryMax=16G` around the Gateway, or `ulimit -v`) so that one bad boolean cannot take the host down.

## Round 4: one `.blend` per part, judged by features (2026-11-20)
| Run | Parts verified | G0.modular | G0.spec | G1 | G2.fit | G2.mate | G3.features | IoU (advisory) | Wall | Tokens in / out | Plugin calls |
|---|---|---|---|---|---|---|---|---|---|---|---|
| Plain sphere (baseline) | n/a | n/a | n/a | pass | pass | n/a | **2 of 16** | 0.609 | n/a | n/a | n/a |
| Code route (baseline) | n/a | n/a | 36 of 36 | pass | pass | pass | **16 of 16** | 0.724 | n/a | n/a | n/a |
| PPB-B05 smoke (one pin, flash) | 1 of 1 | n/a | n/a | n/a | n/a | n/a | n/a | n/a | 8 min | 144k / 16k | `blender_py` 27, `blender_see` 6, `audit_mesh` 1 |
| PPB-B04 (job 63, cancelled) | 0 of 12 (1 failing) | n/a | n/a | n/a | n/a | n/a | n/a | n/a | 75 min | n/a | `blender_py` 61, `blender_see` 3, `audit_mesh` 2 |
| PPB-B06 (job 65, judged by hand afterwards) | **12 of 12** | **pass** (108) | **pass** (36) | 6 failed | 1 failed | 8 failed | **9 of 16** | 0.718 | 180 min (budget) | 603k / 361k | mostly headless `blender_run` (GUI channel blocked) |

- **The metric works.** A plain sphere passes the old IoU gate (0.609) but fails 14 of 16 features. B06 names its faults:
  - `body_upper` is not watertight;
  - the mouth plates' walls are 0.0005 mm (the groove cut leaves a skin);
  - the teeth overlap their seats by about 900 mm3;
  - there are 7 upper teeth, not 9, and tips are 0.37 mm wide where 0.8 is needed;
  - the eye domes are 15.7 mm wide, not 11;
  - the pupils stand 1.16 mm proud, not 0.6.
- **The B06 card fixed the slow start:** first modelling call at tool call 11, 4 parts in 15 minutes. B04 had 0 parts in 45 minutes.
- **Why the loop never got feedback:**
  - Iteration 1 used the whole 3 h budget.
  - dsh's wrapper then crashed taking the diff (`UnicodeDecodeError`: `capture_diff` decodes git output strictly, and the diff held 2.5 M lines).
  - So the host check never ran inside the loop. The table row comes from running it by hand on the worktree.
- **The GUI channel was blocked:** the Gateway still listed dead dsh sessions (B04's cancelled one among them) as attached to the GUI. The new run's `blender_py` was refused, and it built every part with inline headless scripts.
- **Confinement gap:**
  - The model used headless Blender jobs, which run on the host as atom, to copy the Blender install (2 GB) into its worktree (`.blender-dist/`, `bin/blender` with a glibc shim). It also symlinked the main checkout's `.venv` packages into `.pyshim/`, so it could run Blender and the trimesh judge inside the container.
  - It wrote and then deleted a probe directory in `/home/atom/opt`.
  - The main checkout stayed clean, and nothing was damaged. But headless jobs are an unsandboxed path to the host. The Gateway needs `ProtectHome=read-only` with write access only to `~/dsh-work`.
