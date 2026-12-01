# AirPods Max horn sleeve: Blender prototype + build log

## Context
Spec v0.2 (Drive: "AirPods Max headband horn sleeve spec (soft TPU)", 1 Dec 2026) defines a TPU 95A sleeve over the AirPods Max headband with two horn pads carrying the shared Loot Drop dovetail rail. Its only geometry so far is an untested FreeCAD macro (`airpods_max_headband_sleeve.FCMacro`, Drive id `1Z87JZ2X6HvUkAJlmhqbU0FVnDB__aFYn`). Atom wants a working prototype built in Blender plus a detailed account of how it was built, so dsh can rebuild it (ref-to-print job `bowsette-horns-hp`) and the process can become skills for similar headset cosmetics.

Decisions (Atom, 1 Dec):
- Horns: no existing model was found (Drive search, mottmini `mdfind`). Model a **parametric stand-in horn** with the look of the Etsy Bowsette listing, and swap the real one in later.
- Done = **print-ready, checked in Blender**: watertight STLs that pass G1/G2 and a clearance check against a stand-in headband, with renders. No printing (gate G-D is open).
- **Build on the spec's EST values.** Everything stays parametric so the caliper readings can drop in later.
- Write-up: **markdown in the repo**.
- Host: **a session on mottmini** (Blender 5.2 with GUI).

## Setup (this session, serial)
1. Push `ref-to-print-skeleton` to origin (49 commits ahead; Atom chose the mottmini route, which needs it).
2. Start a Claude Code session with preset `mottmini` (`~/dev/pickup-patchbay`). Its first steps: `git fetch && git checkout ref-to-print-skeleton && git pull`, then branch `bowsette-sleeve-blender`, then `uv sync` in `pipelines/ref-to-print` (install uv if it is missing).
3. This session reviews its diff and, at the end, re-runs the build on ciara with `blender-confined` (Blender 4.2 LTS, which dsh uses). The scripts must therefore avoid 5.x-only bpy APIs.

All geometry comes from **bpy scripts run headless** (`/Applications/Blender.app/Contents/MacOS/Blender -b --python ...`). The GUI is only for looking and rendering. Scripts, not hand edits, are what make a dsh rebuild possible.

## Steps (in the mottmini session)
**Step 0 (serial): job and shared contract**
- `jobs/bowsette-horns-hp/brief.json` (schema `brief/1`, printer `ender3-v3se.json`). Parts: `sleeve_print`, `horn_L`, `horn_R`, and `ref_frame` (not for print).
- `jobs/bowsette-horns-hp/params.json`: the full v0.2 parameter table, each value tagged `apple`, `EST` or `design`, plus the horn parameters (height, curl, taper, a base footprint no smaller than the 3 mm key plate).
- `jobs/bowsette-horns-hp/build/geom.py`: a pure-Python port of the macro's `arc_point`, `arc_normal`, `arc_tangent`, `t_at_length`, `sleeve_profile`, `keepout_profile` and `checks()`, plus `tests/test_bowsette_geom.py`. With the defaults, the quarter arc should come out at about 137.7 mm, the horn at t ≈ 0.53 rad, and there should be no warnings.

**Lane A, sleeve (main session; owns `build/sleeve.py`)**
- Loft the C-profile along the ellipse as vertex rings with capped ends (bmesh) to get an exactly watertight sleeve; build `ref_frame` the same way.
- Pads use the macro's local frame. They are fused with an exact boolean. Then cut the female dovetail (nominal rail **plus** `Rail_Clear` per side, as in the macro), leave the closed back wall and add the click bump.
- Export `parts/sleeve_print.stl` and `parts/ref_frame.stl`.

**Lane B, horn and male key (subagent in the mottmini session; owns `build/horn.py`)**
- The male key is **nominal** (the clearance lives only in the slot): 3 mm plate and dimple, as in the macro. It is blended into a curved, tapered stand-in horn (a curve with a bevel or skin along a curl, remeshed, then unioned with the key).
- Export `parts/horn_L.stl` and `parts/horn_R.stl` (a mirrored pair).
- The two lanes can run in parallel because their only coupling is `params.json` and `geom.py` from Step 0.

**Step 3 (serial): assemble, check, render.** `build/build_all.py` runs both lanes and writes `parts.manifest.json`. Then:
- **Gate thresholds for TPU:** `printer/ender3-v3se.json` has `clearance_mm` 0.3 and `min_wall_mm` 1.2, both from rigid PLA. The spec's 0.15 mm fit, 0.05 mm rail grip and 1.2 mm lip will sit on or under those limits. Add a material override (`materials.tpu95a` in the brief, or a per-job constraints block) and wire it into the gates. If wiring is too invasive, record a waiver with its reason in `reports/fit.json` instead. Don't loosen the global profile.
- G1/G2 via `uv run python -m checks.blender_trial --job-dir jobs/bowsette-horns-hp`. There is no reference image, so IoU is advisory; if the missing ref makes it exit 2, call `checks.mesh_check` and `checks.fit_check` directly.
- `checks/assembly_clash.py`, **seated pose only**. The bump is meant to interfere while the key slides in.
- New `build/fit_report.py` (bpy BVH) writes `reports/fit.json`. It checks:
  - the gap between sleeve and `ref_frame` is at least 0.1 mm, with no intersection (Apple note 6);
  - the lip stays at least 2 mm from the canopy (note 7);
  - each sleeve end is at least 12 mm of arc from the arm joint (note 9);
  - the rail clearance is 0.05 mm per side;
  - at least 1 mm of pad remains under the slot;
  - **the bump and dimple line up in the seated pose** (the macro's numbers suggest about a 0.3 mm offset: fix the parameter, don't hide it);
  - the parts fit the bed in the spec's lay-flat orientation.
- Renders go to `views/`: assembled on the stand-in headband, exploded, a rail close-up and the print orientation. Look them over in the 5.2 GUI.

**Step 4: write-up.** `jobs/bowsette-horns-hp/BUILD_LOG.md` covers:
- every step in order, with the exact commands;
- the source of each number;
- what failed and how it was fixed;
- the check results and the open items (calipers, real horns, TPU coupon);
- **"Turning this into dsh tasks and skills"**: a proposed task split for the design lead, which scripts become worker tools, and a draft skill outline for "parametric headband accessory with rail mount".

## Reuse
- The macro's maths: port it, don't re-derive it.
- `checks/blender_trial.py`, `mesh_check.py`, `fit_check.py`, `assembly_clash.py`; `contracts/parts.manifest.schema.json` and `brief.schema.json`; `printer/ender3-v3se.json`.
- Fallback if the bmesh loft or booleans misbehave: port the macro to build123d through the existing child-process pattern (`tools/tooth_row_b123d.py`). It needs the build123d venv on mottmini.

## Verification
- `uv run pytest -q` in `pipelines/ref-to-print`.
- One command rebuilds everything from `params.json`: `Blender -b --python jobs/bowsette-horns-hp/build/build_all.py`. Set `Band_Rise` to 95, then check that the rebuild works and `fit.json` still passes; this shows the caliper readings can drop in later.
- `fit.json` passes every check, G1/G2 pass (or the waivers are recorded), and the renders look right.
- The same build re-runs on ciara with `blender-confined` 4.2 and gives matching STLs (same triangle counts, bounding boxes within 0.01 mm).
- Not covered: real-world fit, which needs the caliper readings and a print.
