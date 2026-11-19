---
# One-shot research card: the local model studies how dsh-blender-plugin is meant to be used for
# modelling from a reference and print prep, so the trial cards can follow the plugin's own workflow.
id: PPB-R01
repo: pickup-patchbay
branch: ref-to-print/PPB-R01-blender-plugin-research
owns:
  - pipelines/ref-to-print/docs/blender-plugin-capabilities.md
frozen:
  - pipelines/ref-to-print/dsh/checks/plugin_research_check.py
check: "python3 -I pipelines/ref-to-print/dsh/checks/plugin_research_check.py pipelines/ref-to-print/docs/blender-plugin-capabilities.md /home/atom/opt/dsh-blender-plugin/3.1.0-alpha.1/package"
title: Research dsh-blender-plugin's modelling workflow (skill, catalog, gates)
model: flash
timeout_s: 2700
---
## Goal
Write `pipelines/ref-to-print/docs/blender-plugin-capabilities.md`, in English: a practical guide for
an agent that must model the Chain Chomp head from one side-view reference image and deliver
print-ready, mated parts, using this plugin's own tools rather than hand-written `bpy`.

## Sources (read-only; read them, do not guess)
- The plugin's skill: `/home/atom/opt/dsh-blender-plugin/3.1.0-alpha.1/package/skills/blender-modeling/SKILL.md`
  (1307 lines, Chinese) and its `references/` folder (reference-image SOP, multiview calibration,
  acceptance checklist, surface algorithms, modelling overview).
- The op catalog: `/home/atom/opt/dsh-blender-plugin/3.1.0-alpha.1/package/lib/runtime/catalog/data.js`.
- Live, read-only calls: `blender_op(op="catalog")` and `blender_op(op="catalog", args={family:"<f>"})`
  for the families you cite, `<family>_help` ops, and `blender_inspect` help. You may run `dry_run`
  or `help` calls. **Do not create, change or export anything in Blender** for this card.
- Context: `pipelines/ref-to-print/jobs/chain-chomp-blender/brief.json`, `pipelines/ref-to-print/docs/blender-route.md`,
  `pipelines/ref-to-print/dsh/cards/chomp-blender-loop.md` (the trial card this guide will improve),
  and the judge `pipelines/ref-to-print/checks/blender_trial.py` (G1 mesh, G2 fit and mate, side silhouette IoU >= 0.6).

## Required sections (exact headings)
- `## Tools`: the 6 model tools, one line each on when to use them, plus the hard rules (catalog first,
  `grant` write scopes, read `verdict` not `ok`, numbers must be traceable).
- `## Reference-image workflow`: how to measure a single reference image (image digest, probe, measure,
  calibration, px per mm), and what `shapesolve` or silhouette fitting can and cannot do from one view.
- `## Modelling and print prep`: which families fit a ball head with a hinged jaw, teeth and eyes
  (booleans, assembly, repair, decimate), how to keep parts watertight and under 20000 triangles,
  how to leave 0.3 mm clearance and keep 1.2 mm walls.
- `## Gates, verdicts and export`: the gate ops, `deliver_export` (OBJ and STL), `printcheck`, and how
  they line up with our judge. Note any unit or axis traps (we need millimetres, Z up, OBJ without normals or UVs).
- `## Headless vs GUI`: which ops need a ready GUI session and which run headless. A GUI session is
  connected on ciara; say what that allows.
- `## Recipe for chain-chomp-blender`: a numbered step list (10 to 25 steps) with the exact op names and
  key args an agent should call, from the doctor check to the exported files and manifests, built as the
  per-part scripts described under `## Modular build`.
- `## Modular build`: Atom's design rule is that the design is **modular and its subcomponents are
  independent**. Each part (body_upper, jaw_lower, hinge pins, teeth, eyes) gets its own script
  `jobs/chain-chomp-blender/build/<part>.py` that rebuilds that part alone from a shared data file
  `build/interface.json` (hinge axis, seats, dimensions, clearance) and nothing else. Say which plugin ops
  or `bpy`/`bmesh` patterns suit a standalone, headless, rerunnable part script, and how the hinge and the
  teeth seats stay matched when they are built separately (both derive from interface.json).
- `## Unknowns`: what the sources do not settle.

Put every op name in backticks exactly as the catalog spells it, for example `sculpt_scan`. The check
rejects any backticked name that starts with a catalog family prefix but is not a real op, and needs at
least 12 real ops cited. Translate; do not paste long Chinese passages.

## Check
`plugin_research_check.py`: required sections present, at least 12 real catalog ops cited, no invented ops.
