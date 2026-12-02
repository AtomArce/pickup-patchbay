# Build log: bowsette-horns-hp (AirPods Max headband horn sleeve, Blender prototype)

Built on 2026-12-01 on mottmini (Blender 5.2.5 LTS, macOS), branch `bowsette-sleeve-blender`. The brief is
[`source/PLAN.md`](source/PLAN.md); the maths is ported from
[`source/airpods_max_headband_sleeve.FCMacro`](source/airpods_max_headband_sleeve.FCMacro). Nothing has been printed.

## Status

| What | Result |
|---|---|
| Mount design | **Mount_Style 1, the insert** (Atom, 2026-12-01): a body between the rails, thin caps, outer hooks. Style 0 (the v0.2 sleeve) still builds and passes (`reports/variants/style0/`) |
| One-command rebuild from `params.json` | **works**, about 13 s (`build_all: PASS`) |
| `reports/fit.json` | **pass**, 16 of 16 rules (one, install_flex, is advisory) |
| Seated-pose clash (`checks/assembly_clash.py`) | **pass**: 0.0 mm³ for every pair |
| G0.modular / G1 (printed parts and stand-ins) / G2 | **pass** (run directly; `blender_trial` exits 2 because the job has no reference image) |
| `uv run pytest -q` | **pass**: 304 passed, 12 skipped |
| Stand-in headband | **remodelled** after Atom's model: two rails plus the mesh canopy's U (section below) |
| Band_Rise = 95 rebuild | **pass**, with every check green (`reports/variants/rise95/`) |
| Rebuilding twice gives the same STL bytes | **yes** (`reports/stl.sha1`) |
| Re-run on ciara with Blender 4.2 | **not done**: the ciara session runs it |
| Look-over in the 5.2 GUI | **not done**: I checked the headless renders only |

## Rebuild it

From `pipelines/ref-to-print`:

```bash
/Applications/Blender.app/Contents/MacOS/Blender -b --python jobs/bowsette-horns-hp/build/build_all.py
uv run python jobs/bowsette-horns-hp/build/gates.py
uv run pytest -q
```

Variant (the caliper readings drop in the same way):

```bash
/Applications/Blender.app/Contents/MacOS/Blender -b --python jobs/bowsette-horns-hp/build/build_all.py -- --job-dir /tmp/rise95 --set Band_Rise=95
uv run python jobs/bowsette-horns-hp/build/gates.py --job-dir /tmp/rise95
```

On ciara: `~/opt/blender-4.2/blender -b --python ...` with the same arguments, and `gates.py --blender ~/opt/blender-4.2/blender`. Compare `shasum parts/*.stl` with `reports/stl.sha1`. The bytes may differ across Blender versions, because EXACT boolean and the voxel remesh are not promised to match between versions; the plan's bar is the same triangle counts and bounding boxes within 0.01 mm.

Outputs: `parts/*.stl` (assembled position), `form/*.obj`, `build/*.blend` (one visible mesh `CHOMP_<part>` each, for `assembly_clash` and G0.modular), `parts.manifest.json`, `form.manifest.json`, `build/interface.json`, `reports/*.json` and `views/*.png`. The geometry, blends and views are gitignored; the manifests and reports are tracked.

## Files

| File | Role | Runs in |
|---|---|---|
| `params.json` | every number, tagged `apple`, `EST` or `design` | data |
| `build/geom.py` | port of the macro's maths, plus frames, derived sizes, profiles, a foot-point solver, STL/OBJ read and write, canonical ordering | plain Python (pytest and Blender) |
| `build/bpyutil.py` | args, EXACT boolean helper, triangulate, stats, mirror, `write_part` (STL + OBJ + .blend), lane report | Blender |
| `build/sleeve.py` | Lane A: `sleeve_print`, `ref_frame` | Blender |
| `build/horn.py` | Lane B (subagent): `horn_r`, `horn_l` | Blender |
| `build/fit_report.py` | BVH measurements, writes `reports/fit.json` | Blender |
| `build/render.py` | five Workbench views into `views/` | Blender |
| `build/build_all.py` | runs both lanes in parallel, the manifests, `interface.json`, the fit report, the clash check and the renders | Blender |
| `build/gates.py` | G0.modular, G1 (form and parts), G2.fit and G2.mate, writes `reports/gates.json` | uv (trimesh) |
| `tests/test_bowsette_geom.py` | 11 tests on geom.py | pytest |

Only Blender 4.2-safe API is used: bmesh (create_uvsphere with `radius`, triangulate, recalc_face_normals), the BOOLEAN modifier with solver `EXACT`, the REMESH modifier (`VOXEL`), `meshes.new_from_object`, `wm.read_factory_settings`, `wm.save_as_mainfile`, `mathutils.bvhtree`, and the Workbench render engine. STL and OBJ are written by `geom.py`, not by Blender's exporters.

## Coordinates

World units are mm. Since the headband remodel (below), the frame is two rails with the canopy slung between them. X runs across the head (+X is the horn_r side), Y runs front to back (front = -Y; the rail opens there), Z is up, and Z = 0 at the sliding-arm joints. The frame's outer arc is x = a sin t, z = b cos t, with t = 0 at the top.

The pad-local frame is the macro's `local_placement`: origin on the arc at the horn's t, x along the tangent, y along world Y, z along the outward normal. `geom.pad_frame(p, "R")` returns it. The left side is the right side mirrored across X = 0, for both the pads and the horns.

## Where each number comes from

| Source | Parameters |
|---|---|
| Apple drawing (2024-09-19), via spec v0.2 | Band_HalfSpan 84.31, Frame_Width 44.15, Canopy_Width 30.75 |
| **EST** (scaled off the drawing; replace with calipers) | Band_Rise 91.0, Frame_Thick 6.6 |
| Spec v0.2 design values (the macro's Params sheet) | Cover_HalfLen, Arm_Keepout, Wall, Clear, Hook_In, Canopy_Gap, Liner, Horn_Offset, Pad_*, Rail_*, Click_*, Arc_Samples |
| Spec v0.2, changed in this build | **Hook_Thick 1.2 → 1.25** (Step 3, failure 5) |
| The macro's hard-coded numbers, now named | Key_Plate 3 (the stem box), Key_Plate_Margin 3 (Rail_BaseW + 6), Key_EndGap 0.3 (`key_len = W - Rail_Stop - 0.3`), Dimple_Extra 0.1 |
| New for the stand-in horn (design guesses) | Horn_Height 48, Horn_Curl_Deg 95, Horn_Splay_Deg 12, Horn_Tip_D 3, Horn_Taper 1.4, Horn_Segments 48, Horn_Voxel 0.35 |
| Printer, `printer/ender3-v3se.json` (unchanged) | 220 × 220 × 250 bed, 5 mm margin, so 210 × 210 × 250 usable |

Derived values, all checked by tests: quarter arc **137.74 mm** (spec: about 137.7); horn centre at **t = 0.530 rad** (spec: about 0.53); arc from each sleeve end to the arm joint **42.74 mm** (spec: about 43; the limit is 12); no warnings from the macro's `checks()`.

## Steps, in order

### Step 0: job and shared contract (main session)

1. Read PLAN.md and the macro, and pulled spec v0.2 from Drive (read only). From the spec: print the sleeve flat with the arc on the bed and the front edge down, so its `print_up` is +Y.
2. `uv sync` in `pipelines/ref-to-print`.
3. Wrote `brief.json` (schema `brief/1`). Parts: `sleeve_print` (TPU95A), `horn_r` and `horn_l` (PLA), and `ref_frame` (not for print). Constraints: `min_wall_mm 1.2`, `clearance_mm 0.05`, `max_triangles_per_part 200000`.
4. Wrote `params.json` (schema `bowsette.params/1`), with the full v0.2 table plus the horn and key parameters.
5. Wrote `build/geom.py`. The macro's functions are copied unchanged: `arc_point`, `arc_tangent`, `arc_normal`, `arc_length`, `t_at_length`, `sleeve_profile`, `keepout_profile` and `checks`. New functions, each stating where it departs from the macro, are listed below.
6. Wrote `tests/test_bowsette_geom.py`. `uv run pytest -q tests/test_bowsette_geom.py` gave 10 passed; an 11th test (canonical order) came later. `python3 build/geom.py` prints `Quarter arc length: 137.7 mm`, `Horn centre at t = 0.530 rad`, `Warnings: none`.
7. Wrote `build/bpyutil.py` so both lanes write parts the same way. Commit `20fe83c`.

### Lane A: sleeve (main session, `build/sleeve.py`)

`Blender -b --factory-startup --python build/sleeve.py -- [--set ...]` runs in about 1.4 s.

1. **Loft, watertight by construction.** The C-profile (`sleeve_profile`, 12 points) is placed at every t in `geom.sleeve_ts` (Arc_Samples = 60 rings from -t_end to +t_end, as on the macro's spine). Quads join the rings and each end is capped with one 12-point n-gon, then `recalc_face_normals`. The first run gave 0 non-manifold edges.
2. **`ref_frame`.** The same loft with `keepout_profile` at Clear = 0, on `geom.ref_ts`: the sleeve's own t grid extended by whole steps out to t_ko. Because the frame and the sleeve share rings over the sleeve's length, chords from two different samplings do not eat into the 0.15 mm gap. The measured gap is 0.1500.
3. **Pad (right side, pad-local).** A box with x ±15, y ±12, z from top_v - Pad_Sink to top_v + Pad_Height (-1.25 to 9.75).
   - EXACT difference of the female slot prism (`geom.female_profile`). It runs in y from 0.5 mm in front of the pad to stop_y = 9.5, leaving the 2.5 mm back wall.
   - EXACT union of the click bump: a spherical cap built directly, pole on the slot axis at z = floor + Click_H, with its base 0.2 mm below the floor so no face is coplanar with the floor.
   - EXACT difference of a keepout grown 0.3 mm outward. The pad's underside then ends inside the sleeve wall instead of on the sleeve's inner face, which would be a coplanar union.
4. **Left pad.** The right pad's mesh mirrored with `bpyutil.mirror_x` (winding flipped). `sleeve_print = sleeve ∪ pad_r ∪ pad_l` (EXACT).
5. Result: `sleeve_print` 3032 triangles and 30646 mm³ (30711 mm³ after the lip change); `ref_frame` 572 triangles and 64431 mm³. Both watertight, one body each. Commit `ddae048`.

### Lane B: horn and male key (subagent, `build/horn.py`)

The subagent was given a written contract: the key numbers from `geom.derived`, a nominal key, a dimple pole exactly at +z, no remesh of the key, the seated pose, a mirrored pair, and the print_up rule. It edited only `build/horn.py`; its docstring is the long version.

1. **Key.** One prism whose 8-point section is the male dovetail plus the plate, running in y from key_front (-11.7) to key_back (9.5 = stop_y, so seated the key touches the back stop). The dimple is cut with an EXACT difference of a bmesh UV sphere (32 × 16) whose top pole is exactly at +z.
2. **Horn body.** A swept superellipse tube with 72 points per ring and 49 rings along a spine that curls back (+Y) by `curl · u^1.6` and splays outward by `splay · (1 - (1-u)²)`.
   - The section tapers as `(1-u)^Horn_Taper` to a 3 mm tip, closed with a hemisphere, and goes from squarish (n = 4) to round (n = 2). It has faint growth ridges (3.5 %).
   - The body is voxel-remeshed at 0.35 mm, then EXACT-unioned onto the key.
3. **Root ring.** This is the subagent's one departure from the contract. The root ring is the plate outline plus 0.25 mm, with a second ring 1 mm down inside the plate, inset 0.8 mm, so the horn wall crosses the plate's side faces at an angle instead of lying on them; a remeshed wall lying on the faces would leave slivers in the union. The horn therefore stands about 0.17 mm proud of the plate on each side; it sits on the pad top like the plate, and the pad (30 × 24) is much larger.
4. **Mirror and print orientation.** `horn_l = mirror_x(horn_r)`. print_up is the pad normal (key bottom on the bed): `[±0.534, 0, 0.845]`.
5. Result: 40214 triangles and 7212 mm³ each, watertight, run time 0.8 s. The subagent spot-checked the key's corners and the dimple apex in the pad-local frame to within 5e-6 mm, and the key and dimple checks also passed at Band_Rise = 95.

### Step 3: assemble, check, render (main session)

1. `build/fit_report.py`: BVH measurements (rules below).
2. `build/build_all.py`, `build/render.py`, `build/gates.py`.
3. Ran the whole chain, fixed what failed (next section), checked the Band_Rise = 95 variant, and checked that rebuilds are byte-identical. Commit `2c85fdf`.

### Step 4: this log

### Step 5: headband remodel (after Atom's model, same day)

Atom proposed moving the sleeve inside the frame, onto the mesh, and supplied `airpods_max.glb`. That file is the Sketchfab "Airpods MAX" by Empty (CC BY 4.0), the mesh spec v0.2 already rates as **looks only, never fit**. It is not committed. Any render that shows it must credit the author.

1. **Sliced the model.** Scaled it to Apple's 168.62 mm width and sliced it with bmesh `bisect_plane` across the band at x = 0, 20, 40, 45 and 60 mm, plus along the centre plane. The scripts live in the session scratchpad and are one-offs, not part of the build.
2. **What the sections show** (unverified, model-derived):
   - The frame is **two rails** (front and back), oval in the model, not a solid bar.
   - The mesh canopy hangs between the rails' inner bottom edges in a **U**, concave up, about 13.5 mm deep at the centre. The section is the same at the top and at the horn.
   - Apple's numbers fit this reading: 44.15 is the outside of both rails, 30.75 is the gap between them (the model gives 30.8), 12.83 is the canopy's drop below the frame's inner edge (the model gives about 13.7), and 6.6 is the rail height. Each rail is therefore (44.15 - 30.75) / 2 = **6.7 mm** wide.
3. **New parameters:**
   - `Frame_EdgeR` 2.0, tagged **EST**: the rail corner radius, somewhere between the model's oval and a square bar; spec caliper item 3.
   - `Canopy_Drop` 12.83, tagged **apple**.
   - `Canopy_Thick` 1.0, tagged **EST**.
   - `Canopy_Samples` 25.
4. **New geometry functions in `geom.py`:**
   - `rail_width` and `rail_profiles`: two rounded rectangles.
   - `canopy_profile`: a parabolic U, 1 mm thick, kept 0.5 mm in from the rails so the stand-ins do not overlap.
5. **New stand-ins in `sleeve.py`:**
   - `ref_frame` is now the two rails: two shells in one part, 10360 triangles.
   - New part `ref_canopy`: 7196 triangles.
   - Both are lofted on the sleeve's ring grid.
6. **The sleeve itself is unchanged.** The C-channel's top wall bridges the rails, its side walls sit 0.15 mm outside them, and the lips tuck 2 mm under the rails' outer bottom edges. `views/section_horn.png` shows this.
7. **New checks:**
   - The fit rule `canopy_clearance` (sleeve and horns at least Canopy_Gap = 2 mm from the canopy stand-in, no intersection) measures **5.20 mm**, at the lip ends. The horns measure 12.58 mm, from the key's front corner to the canopy's edge, which sits only about 6.4 mm below the rail tops (checked with trimesh too).
   - The mate `sleeve_off_canopy` (clearance 2.0) measures 5.20.
   - The clash pairs gained canopy~sleeve and canopy~each horn; all 0.0 mm³.
8. **New render** `section_horn.png`: every part EXACT-intersected with a 0.5 mm slab through the right pad's centre, square to the arc. It shows the C over both rails, the lips, the canopy's U, the pad, the stop, the key and plate, and the bump inside the dimple.
9. **Not done yet:** the inside-the-rails insert Atom proposed. It needs the canopy's travel when worn (the head pushes the U up toward the rails) and the real rail section. See the open items.

### Step 6: the insert (mount style 1, Atom's design)

Atom asked for the mount to sit inside the frame and float above the mesh. When asked how it should stay on, Atom chose **thin caps on the rail tops plus hooks under the rails' outer edges**. The other options were snapping under the inner edges, which is where the canopy joins the rails and would end about 1 mm from it, and resting on the rails with no hooks. Atom added a requirement: **it must be easy to put on and take off.**

1. **New parameters:**
   - `Mount_Style` 1 is the insert; 0 is the v0.2 sleeve.
   - `Canopy_Travel` 8.0, tagged **EST, a guess**: how far the U rises when worn. Nobody has measured it.
   - `Insert_Wall` 1.6.
   - `Insert_Hook_Thick` 1.8.
   - `Hook_LeadIn` 0.8: a 45° chamfer so the hooks cam over the rails.
   - `Hook_Release` 0.3.
   - `Hook_EndRelief` 10: no hooks over the last 10 mm at each end, so a fingertip can lift an end and peel the insert off.
2. **New geometry functions in `geom.py`:**
   - `worn_params` and `canopy_top`.
   - `offset_above_canopy`: the gap is offset **square to the canopy's surface**. A plain vertical offset loses about 15 % of the gap on the slopes.
   - `insert_profile`: the caps sit Clear (0.15) over the rail tops, the outer walls Clear outside the rails, and the hooks Hook_In (2.0) under the rails' outer bottom edges. The body sits Clear inside the rails' inner faces, and its underside is Canopy_Gap + 0.02 above the **worn** canopy. The 0.02 margin covers the error between two faceted curves.
   - `insert_cavity_profile`: the body is hollow with Insert_Wall walls, and the cavity's top is 0.2 mm under the deck so it is not coplanar with the caps' undersides.
   - `hook_flex_strain`: a rough cantilever estimate of how far the outer wall bends to get the hooks over the rails.
3. **`sleeve.py` style 1:**
   - Loft the insert section, then EXACT-subtract the cavity, lofted over ±(Cover_HalfLen - Insert_Wall).
   - EXACT-subtract two hook cutters over the last Hook_EndRelief of arc at each end.
   - Add the same pads as before, with no keepout cut, because nothing of the frame sits under the deck.
   - The horns are unchanged, because the pad tops are in the same place.
   - New stand-in part `ref_canopy_worn`, which is `canopy_profile(worn_params(p))`.
4. **New fit rules:**
   - `canopy_clearance_worn`.
   - `hook_end_relief`: measured from the furthest hook vertex.
   - `install_flex`: **advisory**. It reports the strain estimate with no pass or fail, because no TPU 95A limit has been verified.
   - `lip_canopy_gap` now looks only at material outside the rails. The body inside the rails is covered by the two canopy rules.
5. **New render** `section_top.png`: the insert's own section at the top centre, with the canopy at rest (grey) and worn (blue).
6. **Result:**
   - sleeve_print is 33100 triangles and **44.2 cm³**, against 30.7 cm³ for the v0.2 sleeve. In TPU 95A at about 1.2 g/cm³ (unverified), that is roughly 53 g at full infill, before infill savings.
   - Smallest wall 1.33 mm.
   - Gap to the worn canopy **2.012 mm** (limit 2.0); at rest 2.458 mm.
   - Rail and dovetail numbers unchanged.

## Departures from the macro (deliberate, each with a reason)

1. **Rail clearance square to every face.** The macro widened the slot by Rail_Clear horizontally but drew the sides through z = top + 0.1. With the defaults, that gives a horizontal gap of 0.098 mm at the neck and 0.026 mm at the floor (square to the face, about 0.023 mm), instead of 0.05 mm. `geom.female_profile` moves each side square to itself by Rail_Clear (a horizontal shift of 0.0559) and drops the floor by Rail_Clear. Measured: sides 0.0500 and floor 0.0500.
2. **Bump and dimple line up when seated.** The macro put the dimple at Click_Pos from the key's front, with `key_len = W - Rail_Stop - 0.3`. Seated against the stop, the key's front sits 0.3 mm inside the pad's front, so the dimple landed **0.30 mm** off the bump: the offset the plan predicted. The parameter was fixed rather than hidden: the dimple is now at `Click_Pos - Key_EndGap` from the key front. Measured offset: **0.0000 mm**. Bump apex to dimple top: 0.25 mm. The smallest gap between the dimple and the sleeve is 0.074 mm.
3. **The seated pose is defined.** The key's back end touches the stop (0 gap) and the plate rests on the pad top (0 gap); the sides and floor keep 0.05 mm. Both contacts are by design. The mates are `fixed` with `clearance_mm: 0`, and mate_check's overlap is 1.6e-5 mm³ (limit 0.01).
4. **Coplanar faces avoided on purpose.** The cutters run 0.5 mm past the faces they open, the bump is embedded 0.2 mm, and the pad keepout is grown 0.3 mm.
5. **`ref_frame` shares the sleeve's rings** (see Lane A, step 2). Since Step 5 it is two rails, not the macro's solid `keepout_profile` bar.
6. **Hook_Thick is 1.25, not 1.2** (failure 5 below).

## What failed and how it was fixed

| # | What | Why | Fix |
|---|---|---|---|
| 1 | `checks.blender_trial` exits 2: "no reference image refs/ref-side.png" | the job has no reference image, as the plan expected | `build/gates.py` calls the same stages directly: `modular_stage`, then `mesh_check` on form and on parts, `fit_check` and `mate_check`. IoU is not measured |
| 2 | First fit report: `floor inf`, `back end inf`, left-side dimple gap 0.0 | my classification bug: the triangles were filtered by "all vertices below the plate", but the key's triangulated end and bottom faces all share a plate or dimple-rim vertex; and mirroring L back reversed the winding, so its normals pointed inward | filter the **sample points** (below the plate, outside the dimple rim), and flip the normals on the L side |
| 3 | Next run: sides 0.0000 and floor 0.0000 | the samples on the key's back edge touch the stop (contact by design) | leave out a 0.1 mm band at key_back. A negative test showed the rule still catches a real fault: the sleeve rebuilt with Rail_Clear 0.10 against the 0.05 horn → `rail_clearance FAIL, sides 0.1000` |
| 4 | `mesh_check` "could not run: 'horn_L'" | `brief.schema.json` requires part names to match `^[a-z0-9][a-z0-9_]*$` | renamed to `horn_r` / `horn_l` everywhere, and deleted the old files first (macOS is case-insensitive) |
| 5 | G1 `min_wall = 1.2 (limit 1.2)` FAIL on `sleeve_print` | the spec's 1.2 mm lip sits exactly on the 1.2 mm gate, and the ray check starts 1e-4 mm inside the surface, so it measures 1.1999 | **raised the parameter, not the check**: Hook_Thick 1.25 (design value; the lip sits under the frame with 0.15 mm clear, so nothing else moves). Measured min wall 1.2496. The global profile and the job's min_wall stay 1.2. **Atom to confirm.** |
| 6 | G0.modular "missing build/interface.json" | the modular contract needs the shared-data file | `build_all` writes `build/interface.json` (params, derived sizes, pad frames, profiles; 2.5 KB). G0.modular then passes in `.blend` mode: 36 rules, each part exported alone matches its STL |
| 7 | `build/*.blend1` files appeared | Blender keeps a backup when it saves over a file | `preferences.filepaths.save_version = 0` before saving |
| 8 | Two rebuilds gave different horn STL bytes | the voxel remesh and EXACT boolean don't keep element order; the geometry was identical (same 20109 vertices, 40214 triangles, volume) | `geom.canonical` sorts vertices and triangles, keeping the winding, before writing. Two rebuilds are now byte-identical |
| 9 | `rail_closeup.png` was hidden behind the pulled-forward horn | camera placement | the close-up shows the pad without the horn; `rail_front_seated.png` shows the key in the slot |
| 10 | G1 `min_wall = 0.002 (limit 1.2)` on `ref_canopy` | the 1 mm canopy stand-in is thinner than a print wall on purpose, and it is never printed | **scoped, not loosened**: `form.manifest.json` lists only printed parts (brief material is not `none`). `gates.py` runs mesh_check with the brief's limits on the printed STLs (G1.parts) and, as G1.refs, runs watertight, winding, volume and triangle checks without min_wall on `ref_frame` and `ref_canopy`. The 1.2 mm limit is unchanged for every printed part |
| 12 | G1 `min_wall = 0.80` on the insert (0.64 at Band_Rise 95) | the hook tip: the 0.8 lead-in and 0.3 release chamfers on a 1.25 mm hook left a 0.15 mm tip face, and the lead-in chamfer met the hook's top face as a knife edge. A real print problem | **changed the design**: a new `Insert_Hook_Thick` 1.8 (at least Hook_LeadIn + 0.85, now checked in `extra_checks`). The v0.2 lip stays 1.25. Smallest wall 1.33 |
| 13 | A new test failed: "hook" points at u = 0 | my test's filter also caught the body's underside | filter to points outside the rails |
| 11 | First `section_horn.png` (an orthographic camera with its near clip on the cut plane) showed the inside of the hollow meshes | clipping does not cap a section | EXACT-intersect each part with a 0.5 mm slab instead |

## Check results (default parameters)

`reports/fit.json` (Blender BVH, every rule measured on the meshes):

| Rule | Value | Limit |
|---|---|---|
| sleeve_frame_gap (Apple note 6), to the two rails | 0.1500 mm, 0 intersecting triangle pairs | ≥ 0.1 |
| canopy_clearance (notes 6 and 7), canopy at rest | insert 2.458 mm; horns 12.58 mm; no intersection | ≥ 2.0 |
| canopy_clearance_worn, canopy risen 8 mm (**guess**) | insert **2.012 mm**; horns 12.09 mm | ≥ 2.0 |
| hook_end_relief (style 1) | 10.0 mm of hook-free arc at each end | ≥ 9.5 |
| install_flex (advisory) | about 10 % bending strain in the outer wall to pass a 2 mm hook | no limit set |
| lip_canopy_gap (note 7) | 4.70 mm | ≥ 2.0 |
| arm_keepout (note 9) | 42.74 mm of arc | ≥ 12 |
| rail_clearance R / L | sides 0.0500 and floor 0.0500 | 0.05 ± 0.005 |
| pad_under_slot R / L | 3.95 mm (5.56 mm of solid TPU under the floor) | ≥ 1.0 |
| bump_dimple R / L | offset 0.0000 mm; dimple gap 0.074 | ≤ 0.02; ≥ 0.05 |
| bed_fit sleeve_print (print_up +Y) | 153.3 × 56.8 × 47.7 mm | 210 × 210 × 250 |
| bed_fit horn_r / horn_l (print_up = pad normal) | 18.3 × 37.1 × 42.6 mm | 210 × 210 × 250 |

`reports/clash.json` (`checks/assembly_clash.py`, seated, EXACT intersect): 0.0 mm³ for sleeve~horn_r, sleeve~horn_l, ref_frame~sleeve, ref_canopy~sleeve, horn~horn and each horn against ref_frame and ref_canopy. No swing; the bump is meant to interfere while the key slides in.

`reports/gates.json`:

| Stage | Result |
|---|---|
| G0.modular | pass, 54 rules |
| G1.mesh (form OBJs, printed parts) | pass, 15 rules |
| G1.parts (printed STLs) | pass, 15 rules |
| G1.refs (stand-ins, no wall rule) | pass, 12 rules |
| G2.fit | pass, 12 rules |
| G2.mate | pass, 8 rules, including the gaps to the rails, the canopy at rest and the canopy worn |

Smallest walls on the printed parts: sleeve_print 1.33 (insert; 1.2496 for style 0), horn_r 2.94 and horn_l 2.81 mm (limit 1.2).

**Gate thresholds for TPU (override, not a waiver).** `printer/ender3-v3se.json` is unchanged: clearance 0.3 and min wall 1.2, both PLA placeholders. The job-level constraints in `brief.json`, which the gates already read, carry the TPU values: `clearance_mm 0.05` (the spec's rail grip; it goes into `parts.manifest.json`'s `clearance_mm`) and `min_wall_mm 1.2`. The brief schema is closed, so a `materials.tpu95a` block would have meant a schema change. The per-job constraints block already reaches the gates, so no new wiring was needed. `fit.json` records both sets under `gate_thresholds`.

**Band_Rise = 95** (`reports/variants/rise95/`): every rule passes.
- Quarter arc 140.95 mm; arm keepout 45.95 mm.
- Gap 0.1500, canopy clearance 2.458 at rest and 2.012 worn, rails 0.0500 / 0.0500, bump offset 0.0000. Style 0 also passes all 15 of its rules (`reports/variants/style0/`).
- sleeve_print 3032 triangles; the horns are unchanged at 40214 triangles and only move.
- G0, G1 and G2 pass.

## Renders (`views/`, Workbench, orthographic)

- `assembled.png`: the sleeve and both horns on the grey stand-in headband.
- `exploded.png`: the horns pulled out of the front of their rails and lifted.
- `rail_closeup.png`: the right pad from the front and above. It shows the dovetail, the click bump and the closed back wall.
- `rail_front_seated.png`: looking straight down the rail with the horn seated, the key in the slot.
- `section_horn.png`: a true cross-section through the right horn. It shows the sleeve's C over the two rails, the canopy's U, and the pad with the key, the stop and the bump in the dimple.
- `section_top.png`: the insert's section at the top centre, with the caps, hooks, hollow body, rails, and the canopy at rest and worn.
- `print_orientation.png`: each part turned to its print_up on a 220 × 220 bed outline. The sleeve lies front edge down, and both horns stand on their key bottoms.

I looked at all of them as PNGs. They have **not** been looked over in the 5.2 GUI yet.

## Open items

1. **Caliper readings.** Band_Rise and Frame_Thick are EST, and the other numbers to check are on the spec's list. Drop them into `params.json` and re-run the two commands above.
2. **Real horns.** The horn is a stand-in. From the side it reads as a curved horn; from the front it looks more like a cone. Swap in the real horn by unioning it onto the same key (`horn.py` step 1). Keep the key script-built.
3. **TPU coupon.** The 0.05 mm rail grip and the 0.15 mm frame clearance are unverified in TPU 95A on this printer, which lists PLA only. Print the coupon job's TPU version before the sleeve.
4. **Hook_Thick 1.25 instead of the spec's 1.2.** Atom to confirm, or to choose a different minimum wall for TPU on purpose.
5. **Print notes.**
   - The horns curl about 25 mm past the plate's back edge, so they need supports when printed standing up.
   - The plate overhangs the dovetail by 3 mm on each side, 4 mm above the bed.
   - The sleeve prints with the slot's closed back wall as a 12 mm bridge at the top.
   - None of this is checked by a gate: G-D, the print stage, is open.
6. **ciara rebuild with Blender 4.2** (`blender-confined`), comparing triangle counts and bounding boxes. Not run here.
7. **Look-over in the 5.2 GUI**, as the plan asks.
8. **IoU gate.** Unmeasured until there is a reference image (for example, an Etsy listing photo in `refs/`, which is not committed).
9. **The horn stands about 0.17 mm proud of the plate** at its root (the subagent's root-ring choice). It is harmless on a 30 × 24 pad; it would matter on a mount whose pad is the same size as the plate.
10. **Headband stand-in assumptions:** the rail corner radius (`Frame_EdgeR` 2.0) and the canopy thickness (1.0) are EST, and the parabolic U is a stand-in shape. Calipers and a photo of the rail section replace them.
11. **Canopy travel when worn (`Canopy_Travel` 8 mm is a guess).** It is now the number the insert depends on most: the body clears the guessed worn canopy by only 2.01 mm. To measure it, wear the headphones (or press the canopy up by hand) and measure from the rail tops down to the canopy at the centre, then put the drop into `params.json` and rebuild. If the canopy rises more than 8 mm, the body needs to be shallower, and the rebuild will fail `canopy_clearance_worn` until it is.
12. **Ease of fitting is unverified.** The install_flex estimate (about 10 % strain) is a cantilever sum with no TPU 95A data behind it. The coupon print decides. To make it easier: `Hook_In` 1.5 (about 7.6 %), a thinner `Wall`, or a longer `Hook_EndRelief`.
13. **Weight.** The insert is 44 cm³ against 31 cm³ for the v0.2 sleeve, mostly the body. Infill or a smaller `Canopy_Gap` (at the cost of margin) would bring it down.

## Turning this into dsh tasks and skills

### Proposed task split for the design lead

| Task | Owner | Input | Done when (a checkable command) |
|---|---|---|---|
| T0 Brief and parameters | lead | spec doc, headset drawing | `brief.json` validates; every entry in `params.json` is tagged apple/EST/design; `python build/geom.py` gives no warnings |
| T1 Geometry library port | worker | the macro or another CAD script | `pytest tests/test_<job>_geom.py` (arc length, t at offset, frames orthonormal, profiles) |
| T2 Base lane (sleeve or band cover) | worker | params, geom | `lane_sleeve.json` reports 0 non-manifold edges; fit rules gap, lip, keepout and bed pass |
| T3 Accessory lane (horn, ear or spike) on the shared key | worker, in parallel with T2 | params, geom, key contract | `lane_<acc>.json` watertight; key corners and dimple apex within 1e-4 mm in the pad frame |
| T4 Assemble and gate | worker tool, no model needed | T2 and T3 outputs | `build_all` PASS, `gates.py` PASS |
| T5 Variant sweep | worker tool | a list of `--set` values (the caliper readings, other headsets) | every variant passes; results in `reports/variants/<name>/` |
| T6 Review | lead, then Atom | renders, fit.json, BUILD_LOG | Atom approves or sends back a numbered list |

T2 and T3 share only `params.json` and `geom.py`; this build showed that is enough to run them in parallel. The lead writes the key contract (numbers from `geom.derived`, seated pose, apex rule, no remesh of the key) before the lanes start. That contract is what let the subagent finish Lane B on its first run.

### Scripts that become worker tools

- **`geom.py` → a headband-arc library.**
  - Keeps: the ellipse arc, `t_at_length`, `foot_t`, the pad frame, shared ring grids, `canonical`, and STL/OBJ read and write.
  - Generalise: the profiles become inputs.
  - Add: other arc models (a measured spline from traced points, the spec's caliper item 5).
- **`bpyutil.py` → `r2p-bpy`:** EXACT boolean, triangles and stats, mirror, and `write_part` (STL + OBJ + `.blend` with `CHOMP_<part>`, mm units, no backups). Every Blender lane needs these.
- **`fit_report.py` → generic rules with job parameters:**
  - `gap_no_intersection(a, b, min)`;
  - `rail_clearance(key_part, slot_part, frame, profile)`;
  - `apex_alignment(a, b, axis)`;
  - `arc_keepout(part, arc, limit)`;
  - `bed_fit(part, print_up)`.
- **`gates.py` → `checks.blender_trial --no-ref`.** It would run G0, G1 and G2 when a job has no reference image; it is better added to `blender_trial` itself than copied per job.
- **`render.py` → a view preset:** assembled, exploded along a mate's slide direction, close-up on a mate, and print orientation from `print_up`.
- **`build_all.py` → the job runner pattern:** lanes as fresh `-b --factory-startup` children, then the manifests and `interface.json`, then checks and renders, then `build_all.json`.

### Draft skill: "parametric headband accessory with rail mount"

1. **When to use.** A cosmetic that clips onto a headset band (horns, ears, spikes, crests) through the shared Loot Drop dovetail rail.
2. **Inputs.**
   - The band: half-span, rise, frame width and thickness, canopy width, arm keepout, each tagged apple/EST/measured.
   - The accessory: a mesh, or a stand-in's parameters.
   - The rail standard (TopW, BaseW, Depth, Stop, Clear, Click).
   - The material (TPU sleeve, PLA horns).
3. **Rules (headset maker's accessory notes).**
   - No squeeze: clearance > 0, at least 0.1 mm.
   - No load on the canopy: lips at least 2 mm from it.
   - Ends at least the keepout from the sliding arms.
   - No metal.
4. **Procedure.**
   1. Port or write the arc maths with tests.
   2. Loft the base as rings with capped ends.
   3. Build the pads in the arc's local frame: slot cut grown square to every face, bump as a cap with its pole on the axis, keepout grown into the wall.
   4. Build the accessory key nominal, define the seated pose (against the stop) and place the dimple from that pose.
   5. Mirror the pairs.
   6. Run `build_all`, then the gates, then a variant sweep.
5. **Checks.** fit.json rules, seated clash, G0, G1, G2, and the variant at the extremes of the caliper range.
6. **Pitfalls this build hit** (one line each):
   - coplanar boolean faces;
   - chords from two different samplings eating the clearance;
   - clearance measured horizontally instead of square to the face;
   - a seat pose that was never defined (0.3 mm off);
   - a spec value sitting exactly on a gate limit;
   - part names must be lowercase;
   - remesh and boolean element order;
   - `.blend1` backups;
   - case-insensitive macOS renames;
   - Blender 4.2-only API.
7. **Outputs.** STL in the assembled position plus `print_up`, manifests, fit.json, renders, BUILD_LOG.

## What a Blender MCP would have changed

Atom asked about this while the build was running. **No Blender MCP was connected in this session**: a tool search for "blender" found nothing, and the BlenderMCP add-on from the spec's "Local design workflow" is set up in Claude Desktop. Everything below is my judgement of how the build would have gone, not something I tested. **Unverified.**

**The sleeve, rail and key: little would change, and it could get worse.**
- These parts are defined by numbers at the 0.05 mm level, and they have to rebuild from `params.json` for the caliper readings and for the 4.2 re-run on ciara. Code is the right medium for that.
- Live edits through an MCP leave state in one GUI session that no script records. Examples: a modifier left unapplied, a stray object, a hand-nudged vertex.
- The Band_Rise = 95 rebuild and the byte-identical check would then mean nothing.
- I would still have written `sleeve.py`. At most the MCP would have been a quicker way to test each bmesh step on screen before saving it to the script.

**The horn: this is where it would have helped most.**
- The stand-in passes every gate but looks more like a cone from the front.
- With a live viewport, and the Etsy listing photos as a backdrop, the curl, splay and taper could have been tuned by eye in minutes. Instead the subagent tuned blind and checked three test renders.
- Two ways to keep that reproducible:
  - Write the tuned values back into `params.json`, so the horn stays parametric.
  - Freeze the sculpted horn as `build/horn_r.blend` under the repo's round-4 contract (one `.blend` per part, judged by features). `G0.modular` already supports `.blend` mode, and it passed here. The key would stay script-built and be unioned onto the sculpt.

**Debugging: faster to see, no better at measuring.**
- Two of my failures would have been faster to spot with a live view: the rail close-up hidden behind the horn (failure 9), and the misclassified key faces (failure 2, if the selected faces had been shown on screen).
- The measurements themselves (BVH distances, EXACT intersect volumes, the min_wall rays) don't change with an MCP. They still have to be scripts so that they rerun.

**The plan's GUI look-over.** That is the step an MCP fits best. I haven't done it (open item 7). With an MCP I would open the five `.blend` files in 5.2, orbit the rail and the lips, and record screenshots next to the renders.

**Risks it would add.**
- Like the dsh-blender-plugin bridge reviewed in `docs/blender-route.md`, the add-on runs arbitrary Python in the GUI Blender, has no authentication, and has optional asset-download features. Keep those off.
- It also runs against the 5.2 GUI build, not dsh's 4.2, so 5.x-only API could slip in unnoticed.

**What I'd recommend.** A hybrid:
- Scripts own every analytic part and every check.
- The MCP and GUI are for exploring organic forms and for the look-over.
- Anything found in the GUI goes back into `params.json` or into a contract-checked `.blend` before it counts.
- The dsh version of this job should keep that split: a worker does the scripted lanes, and the lead or Atom does the GUI pass at review.
