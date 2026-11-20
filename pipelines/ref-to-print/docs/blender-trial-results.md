# Blender trial results: Chain Chomp head (2026-11-19)

This trial asked dsh, on the local `flash` model (qwen3.8-flash-next iq3_xxs) in dsh-staging, to build the six M2 head parts in Blender through dsh-blender-plugin 3.1.0-alpha.1. The judge was `checks.blender_trial --require-modular`, scored against `jobs/chain-chomp/refs/ref-side.png`. The setup is in [blender-route.md](blender-route.md) and the plugin guide is in [blender-plugin-capabilities.md](blender-plugin-capabilities.md).

## Results

| Route | G0.modular | G1 mesh | G2 fit | G2 mate | IoU (min 0.6) | Iterations | stop_reason | Turns | Tokens in / out | Wall |
|---|---|---|---|---|---|---|---|---|---|---|
| Code route (`gen/head.py`, baseline) | n/a | pass | pass | pass | **0.724** | n/a | n/a | n/a | n/a | n/a |
| PPB-B01 cold loop (no guide, job 55) | n/a | **fail** (jaw and eyes not watertight, teeth walls too thin) | pass | not measured | 0.741 | 1 (cancelled) | cancelled | n/a | n/a | n/a |
| PPB-B01 loop with guide (job 58) | **fail**: 1 of 6 scripts | no files | no files | no files | not measured | 1 of 6 | `loop_cap` (repeat-loop guard: bash 12 times in 31 calls) | 1 | 327k / 107k (18.0M cached), 249 steps | 39.9 min |
| PPB-B02 team with guide (job 59) | not run | not run | not run | not run | not run | one-shot | implementer timeout after 3600 s; check rc 2 (no `parts.manifest.json`) | scout 1, implementer 1 | 434k / 216k (23.3M cached), 337 steps | 63.0 min |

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
