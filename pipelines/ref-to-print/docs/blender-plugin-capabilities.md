# dsh-blender-plugin capabilities: a working guide for the Chain Chomp head

Written by dsh (card PPB-R01, local `flash` model, 2026-11-19, check passed: 66 real ops cited, none invented), reviewed and lightly corrected by Claude.

Target job: `jobs/chain-chomp-blender` — model the Chain Chomp head from **one side-view reference
image** (`/home/atom/dev/pickup-patchbay/pipelines/ref-to-print/jobs/chain-chomp/refs/ref-side.png`, read-only) and deliver mated, print-ready parts (OBJ + STL + manifests) judged by
`checks/blender_trial.py`. This card says which of the plugin's own tools to call, in what order, and
what the plugin cannot do for you. Sources: the `blender-modeling` skill and its `references/`, the op
catalog (`lib/runtime/catalog/data.js`, 34 families / 228 ops), live read-only calls
(`blender_op(op="catalog")`, `<family>_help`, `blender_inspect` help), plus our own
`docs/blender-route.md` and the judge. Nothing in Blender was created or changed to write this card.

## Tools

Six model tools, one line each on when to use them:

| Tool | Use it for |
|---|---|
| `blender_session` | Session hygiene before anything else: `action="doctor"` / `status` / `attach`, and `action="grant"` to declare write scopes per part prefix. Also `action="txn"` (`snapshot`/`restore`) as the rollback point before boolean work. |
| `blender_op` | The capability layer: `op="catalog"` first, then the 228 plan ops (`audit_*`, `print_*`, `img_*`, `asm_*`, `gate_*`, `deliver_*`, …). Also `action=loop` for parameter search. Execution needs a ready GUI session; `catalog`, `*_help` and read-only ops do not. |
| `blender_py` | "Change one step, look at one step": run Python in the attached GUI session with `see=true` to get a frame back. For geometry the catalog has no op for (a jaw split, a tooth seat). Heavy work (>1 s) must move to `blender_run`. |
| `blender_see` | Look without changing anything: `viewpoint="viewport"|"camera"|"custom"`, `mode="frame"` or `sequence`. Fixed resolution tiers; never moves the user's viewport. |
| `blender_run` | The only job entry point: `action="submit", kind="headless"` (fresh `blender -b --factory-startup --python …`) or `kind="render"`. Returns a jobId immediately; collect with `status`/`wait`/`collect`. This is where per-part build scripts run. |
| `blender_inspect` | Read-only addon command directory (`help`, `get_scene_info`, `get_object_info`, `bpy_api_lookup`). Write commands are gone from it and return `wrong_tool`. |

Hard rules, from the skill's §0.1/§1.2 (these are rework criteria, not advice):

1. **Catalog first, never guess an op.** `blender_op(op="catalog")`, then `args={family:"audit"}` for one
   family, then `<family>_help` for the argument table. A wrong op name returns `did_you_mean`; a wrong
   argument name returns "unknown parameter" and lists what is allowed — fix from the hint instead of guessing twice.
2. **Declare write scopes before writing.** `blender_session(action="grant", scopes=["prefix:CHOMP_"])`
   (or `object:`/`collection:`). Read-only ops are exempt; parallel builders must each own a prefix, and no
   two agents may write the same `.blend` or the same batch of objects.
3. **Read `verdict`, not `ok`.** Every gate (`audit_*`, `asm_gate`, `gate_run`, `print_report`,
   `visualreport_report`) is three-state: `pass` / `fail` / `degraded`. `ok=true` only means the program ran.
   `degraded` means "not fully checked" and must be repaired, not accepted; in `gate_run` a single
   `skipped` or `degraded` gate drags the whole top level to `degraded`.
4. **Numbers must be traceable.** Every mm, `px_per_mm`, bbox, md5 and IoU in a manifest or report has to name
   its source op and call. With no calibration, the pixel size of the head is a ratio, not a millimetre figure.
5. **`bpy`/`bmesh` only as the documented exception**, and only after `catalog` + `help` show there is no op for
   it — then still re-verify through the plugin gates (`audit_mesh`, `asm_gate`, …). In headless runs prefer
   `bpy.data`/`bmesh` over `bpy.ops` (screen/context-dependent operators can fail under `-b`).

## Reference-image workflow

One side view is enough to fix **silhouette and ratios**; it is never enough to fix depth. The plugin
enforces that split, so follow its order.

1. **Draft before measuring** — `shape_draft` then `shape_draft_check`. This S0 step answers only: what it
   is, size class (log bands A–F, no millimetres), how many pieces, which piece is the body, which are
   accessories, hard-surface vs curved, where the bumps and recesses are. The check mechanically rejects
   absolute mm values and mesh counts at this stage; every field carries `confidence` + `source` + a
   `to_confirm` list, which becomes the checklist for what the image must settle.
2. **Digest the image** — `blender_op(op="img_digest", args={path:"…/ref-side.png"})`. One call returns
   native-resolution bbox, aspect ratio, fill ratio, principal-axis angle, dominant straight lines, hole
   circles, symmetry hints, readability, plus native crops and an annotated overview, and a verdict of
   `ready_for_spec | needs_scale | needs_views | unreadable | degraded`. **With no known length the verdict is
   `needs_scale` and every mm field is `null` — it will not guess.**
3. **Probe what you need** — `img_probe` with `scan_y`/`scan_x` for sub-pixel edges at a chosen height (head
   top and bottom, jaw line, tooth row), `circle`/`holes` for the eye, `distance` for two points, `profile`
   for a section. `img_crop` first if you are looking at a detail: crop to the ROI, then upscale.
4. **Calibrate** — `img_measure` with a `known_len` (a real-world length you can defend: the brief's "about
   100 mm across" is an assumption, so label it as one and record it in `interface.json`) gives `px_per_mm`
   and returns rows `{key, value_mm, expect_mm, delta_mm, delta_pct, verdict}`. `img_calib` is for several
   views: per-view least-squares `px_per_mm` plus cross-view comparison of shared dimensions in mm (it does
   **not** do automatic vanishing points). `img_rectify` (four-corner homography) only fixes the plane you
   picked points on — measured off-plane error grows fast (0.05 m → 52 mm, 0.20 m → 211 mm), so for a solid
   head it is usable for near-plane features only. Perspective error bound is `Δz/(D+Δz)`.
   The plugin's own calibration note is worth repeating: orthographic views do **not** imply one shared
   `px_per_mm` — sharing a scale is an extra assumption that must be stated and checked, and cross-view
   comparison must convert to mm before comparing.
5. **Sections from the silhouette** — `shape_plan(object_class="generic")` (or `rotational`) returns the
   protocol for that class: which views, key ratios, which section path, known traps. Then
   `shape_sections(args={side:"…/ref-side.png", mm_per_px:<calibrated>})` returns `stations[]`,
   `section_shape[]` and a package envelope; `shape_loft` turns the station table into a base solid.
6. **Silhouette fitting** — `shapesolve_solve(args={setup, params:[{name,min,max,init}], views:[{ref,from,look_at,ortho_scale}], iterations:200})`.
   Headless analytic orthographic projection + numpy rasterisation, no render, no GUI timers; returns `best`,
   per-view IoU, sensitivity (`strong | weak | unidentifiable`) and a reproducible script.

What **one view cannot do**, stated by the sources rather than inferred:

- An orthographic silhouette constrains the projected shape only. A size measured along the line of sight
  needs a front view; `shapesolve` marks such a parameter `unidentifiable`. For the head that means the side
  view can fix height, front-back length and the jaw line, but **not** the left-right width — you must assert
  it (head ≈ as deep as it is tall, or symmetric about the sagittal plane) in `interface.json` and mark it unverified.
- `ortho_scale` is absolute world-width of the image; get it wrong and every IoU verdict is wrong — fitting does
  not auto-fit scale to the bbox. Masks come from alpha if present, otherwise Otsu.
- Fitting compares **silhouette union only**: no material, no internal features, no occlusion. The skill's rule:
  never accept the fit objective as acceptance; re-check with a different channel (`qc_render_views` render +
  `visualreport_report`, or `img_measure` on the rendered image).
- IoU is necessary-not-sufficient for "looks like it": it cannot see depth, thickness, internal features or
  surface character, and filling the silhouette inflates it. Our judge only asks IoU ≥ 0.6 on the side view, so
  treat 0.6 as "the outline is not wrong", never as "it resembles Chain Chomp".

## Modelling and print prep

The head is a ball with a hinged jaw, teeth pressed into seats, and two eyes. Family fit:

- **Ball head, jaw shell**: `surface_loft(sections=[{z_mm, points_mm:[[x,y]…]}], degree=2, closed=true,
  tessellation={u:24,v:8})` → `surface_tessellate(spec_or_object=<spec>)` → `surface_validate(...)` (read the
  verdict) is the parameterised route for a spherical upper dome and lower jaw with a flat interface plane. It is
  pure `bpy`+numpy and mm-typed throughout, reproducible from the spec hash; the surface reference states it runs in
  GUI and headless alike, though the catalog routes these two ops through a GUI session (see **Headless vs GUI**).
  Its limits are honest:
  B-spline interpolation between sections with linear z, curvature/thickness are discrete approximations, and
  `surface_fit`, `surface_blend`, `surface_offset` are **not implemented** (they return `ok:false`).
- **Boolean cuts (jaw split, eye sockets, tooth seats)**: there is no `boolean_*` op family; the documented route
  is the geometry kernel — `K.dsh_geo_api` (`boolean(target, cutter, op="DIFFERENCE", solver="EXACT")`,
  `hole_cut(target, holes)`, `slots_cut`, `cyl`, `tube`, `loft`, `prism`, `mirror`, `linear_array`, `bevel`,
  `recalc_normals`) reached from `blender_py` in the GUI session or from a headless script with
  `preload="geo"`. `boolean()` carries a degradation guard: an EXACT boolean on a self-intersecting body can
  silently become a union, so it raises rather than passing quietly — cut primitives separately, then join.
- **Repeated parts (teeth row)**: `generator_save(name="chomp_tooth", code=…, params={…})` then
  `generator_run(name="chomp_tooth", args={n:6}, expect:{objects:6})`; the source argument is `code`, the
  parameters go in `args`, and the compile gate reproduces it in a fresh headless process. For teeth that vary
  individually, plain `bmesh` in the part script is fine (they are not identical repeats).
- **Hinge**: `motion_joints` / `motion_joint` / `motion_infer_axis` / `motion_measure` measure and validate a
  joint axis and its sweep volume (`motion_measure` temporarily drives objects, so it is a write op). Use it to
  check the jaw actually sweeps 0–45° without hitting the upper body; the numbers go back into `interface.json`.
- **Teeth/eye character**: `sculpt_scan` → `sculpt_setup(mode="VOXEL")` → `sculpt_apply(strokes=[{brush:"draw"…}])`
  is the reproducible numpy-brush route for the conical tooth taper if lofting looks too clean. Brush strokes that
  change topology cannot be undone by mark/revert — snapshot first.
- **Assembly and mating**: `asm_manifest(action="init"/"add_part"/"add_interface"/"add_allow"/"seal")` with
  interfaces carrying `nominal_mm`, `tol_mm`, `allow_overlap_mm`, `clearance_min_mm`; then `asm_scan` (all-pairs
  classification: `clash / hidden_ok / contact / gap / float / contained / unresolved`), `asm_repair(policy="safe",
  dry_run=true)` for translate/snap only, and `asm_gate`. For our contract the manifests are ours, not the plugin's,
  so use the plugin as the *scanner and gate* over parts we export ourselves.
- **Repair and decimation**: `fix_repair(args={objects:["CHOMP_body_upper"], actions:["merge_doubles",
  "dissolve_degenerate","delete_loose","recalc_normals"]})` — its receipt carries before/after defect counts and
  returns `ok=false` if nothing actually improved, so "it ran" is not "it fixed". Note `fill_holes` exists but must
  not be used on a shell you intend to keep open. `fix_decimate(args={objects:[…], target_tris:18000,
  mode:"COLLAPSE"})` enforces the 20000-triangle cap; decimating moves UV density, so re-check with `uv_stats`.

Keeping parts watertight and under budget:

- `audit_mesh(args={objects:[…], summary_only:true})` is the single-part gate. Read `state`, then
  `totals.boundary_edges=0`, `nonmanifold_edges=0`, `degenerate_faces=0`, `loose_verts=0`, `loose_edges=0`, and
  **per-shell** normals: `normals_state` ∈ `pass|fail|unknown|n/a` with `normals_shells[]` (`signed_volume`,
  `nested`). `unknown` never counts as pass (it degrades the top level); `n/a` means the mesh is not closed.
  Do not judge by aggregate signed volume — a big outward shell plus a small inverted one still sums positive.
- `audit_mesh` reads the **unevaluated** `ob.data`: unapplied modifiers do not count. The assembly-level ops
  (`audit_connectivity`, `audit_gate`, `audit_measure`, `audit_interference`) use evaluated meshes. To judge "is
  it fixed", apply the modifiers first.
- `audit_scene(args={summary_only:true, top_k:5, self_intersect:true})` — you must pass `self_intersect=true`.
  By default it skips self-intersection for cost and honestly returns `state=degraded`, which is not a pass.
- Triangle budget: count from `audit_scene`/`audit_gate` (`tris`) or the deliver manifest's per-file `triangles`;
  decimate with `fix_decimate(target_tris=…)` before export, then re-run `audit_mesh`.

Clearance and walls:

- **0.3 mm clearance** is the plugin's own default connectivity caliber: `audit_connectivity`'s `micro_gap_mm`
  defaults to 0.3 (3D-print convention), and parts designed with a real gap should use 1–2 mm instead. The
  connectivity gate is a "single body" test, so a normal multi-part assembly reports floaters by design — tune
  `micro_gap_mm` or use `gate_plan(preset="assembly")` rather than "fixing" the report.
- Pair checks: `audit_measure(args={objects:[…], neighbors:true})` gives world bbox plus per-axis gap/overlap in mm
  (`axis_overlap_mm` is a **bbox-level** filter, valid as a rough screen only when the interface normal aligns with a
  world axis); `audit_interference(args={objects_a:[…], objects_b:[…]})` estimates A∩B volume in mm³ by Monte-Carlo
  rays and returns `verdict ∈ supported | refuted | unresolved` — `refuted` = provably no interference,
  `unresolved` = cannot decide (open meshes, inward normals, too few samples), which is **not** a pass. Flush contact
  pairs commonly report `pair_count ≥ 1` and `unresolved`; whitelist intended contacts in the manifest's `allow`
  list with a reason instead of chasing zero.
- **1.2 mm walls**: `print_report(args={objects:["CHOMP_body_upper"], min_mm:1.2, max_angle_deg:45})` runs both print
  gates and is the delivery-gate form; `print_walls` alone reports `min/p05/median/max`, `thin_samples`, `thin_ratio`
  and the worst ten faces. Judge `p05` and `thin_ratio`, not the single minimum, and read `resolution_mm`: if
  `min_mm` is below the mesh's own measurement resolution the receipt warns that the conclusion is unreliable (the
  `print` gate preset turns that into `degraded`). Open shells cannot be thickness-tested — rays escape, and the op
  says so rather than returning a number. Overhang analysis excludes bed-touching faces by default (`bed_area_mm2`
  reported separately) and raises `bed_warning` when the platform-plane decision is uncertain.

## Gates, verdicts and export

Gate ops, in the order that matches our judge:

| Plugin gate | What it proves | Our judge equivalent |
|---|---|---|
| `audit_mesh` | watertight-ish single part: boundary/nonmanifold/degenerate/loose counts, closed, per-shell normals | G1.mesh (`checks.mesh_check`) |
| `audit_scene(... self_intersect=true)` | whole scene is clean and actually checked | G1.mesh |
| `audit_gate(args={scope:"COL_CHOMP", envelope:[…]})` | connectivity + envelope + unevaluated-state gate | G1/G2 size limits |
| `audit_measure`, `audit_overlap`, `audit_interference` | gaps, overlaps, interference volume and tri-state verdict | G2.mate / G2.fit |
| `asm_scan` + `asm_gate` | all-pairs clash classification; `export_allowed` is true only on `pass` | G2.mate |
| `print_report(min_mm=1.2)` | walls and overhang printable | brief constraints (not judged directly) |
| `qc_render_views` / `visualreport_report` | same-camera silhouette IoU with defect crops and a repair hint field | G2.iou (side view, IoU ≥ 0.6) |
| `gate_plan` → `gate_run` | the project's gates frozen in one spec, run once | mirrors `blender_trial` stages |
| `deliver_export` → `deliver_verify` | files + manifest with md5s, unit block, normalization record | manifest validation |

A gate spec is worth writing for this job (`gate_plan(args={spec_path:"…/gate.json"})`, then
`gate_run(args={spec_path:…, out_json:…})`): each entry has `op`, `args`, a restricted `pass_if` expression,
optional `degrade_if` (criteria true but evidence untrustworthy) and `echo` (pull the real reading — e.g.
`detail.walls.objects.0.resolution_mm` — into the receipt). Presets `assembly`, `print`, `delivery` exist; running
`gate_run(preset="assembly")` with no interference sources is **correctly** `degraded`, and to make it pass you must
supply `overrides={"no_clash":{"objects_a":[…],"objects_b":[…]}}`.

Export:

- `deliver_export(args={objects:["COL_CHOMP"], dir:"…/export", name:"chomp_head", fmt:"obj", normalize:false,
  manifest:true})` writes OBJ (+MTL) or binary STL with a `<name>_manifest.json` carrying per-file md5/bytes/triangles,
  a units block (`millimeters_per_unit`, `scale_length`) and the normalization record. **`normalize` defaults to
  `true`** with `target_half_extent=1.0`: it rescales the model into a unit box and records
  `p_orig = p_out / scale + center`. For our contract we need true millimetres, so pass `normalize:false` or you will
  have to undo the scale. `fmt:"stl"` is binary single-file STL and drops materials. `require_gate=true` refuses to
  write unless a gate passes; `gate_deliver(args={dir:…, spec_path:…, name:…, fmt:"obj", verify:true})` is the
  one-shot "gate first, then export" path — verdict ≠ `pass` means `blocked` and nothing is written, and a
  `degraded` delivery needs an explicit `allow_degraded=true` (or `force=true` with a `reason`).
- `deliver_verify(args={path_or_dir:…, manifest:"auto"})` re-checks md5s, face counts, groups/usemtl lines, units and
  reversibility of the normalization.

Unit and axis traps for our contract (millimetres, Z up, OBJ without normals or UVs):

- Plugin convention is **1 Blender unit = 1 m** (`unit_settings.scale_length=1`) and every mm-typed threshold is
  converted through `scale_length`. Our route uses **1 BU = 1 mm**. Set the scene deliberately — either
  `scale_length=0.001`, or keep 1 BU = 1 mm and pass `mm_per_unit=1` to `print_*` and read the returned `units` block
  instead of assuming. Mixing the two is how a 100 mm head becomes a 100 m head.
- `deliver_export` writes **Blender world Z-up, no Y-up conversion** — that matches our `up_axis: "Z"`. Good.
- `deliver_export`'s OBJ writer emits `v`/`vn`/`f v//vn` with face normals and per-object `g` + `usemtl`. Our verified
  finding is that an OBJ **with normals or UVs has split vertices and reads as not watertight** in `checks.mesh_check`.
  So `deliver_export`'s OBJ is fine for viewing/archiving, but the judged `form/<part>.obj` must come from
  `bpy.ops.wm.obj_export(..., export_normals=False, export_uv=False, export_materials=False)`. STL from
  `bpy.ops.wm.stl_export` needs nothing special. There is **no import op** in the plugin; read files with `bpy`.
- Cycles must stay CPU-only on this host (never touch the GPU engine).

## Headless vs GUI

The catalog marks each family `G` (needs a ready GUI session) or `L` (host-local, no session). Concretely:

- **Runs without any session**: `catalog`, every `*_help`, and the read-only ops the host exempts from the lease gate
  — including `audit_mesh`, `audit_scene`, `audit_connectivity`, `audit_measure`, `audit_gate`,
  `audit_interference`, `audit_overlap`, `print_walls`, `print_overhang`, `print_report`, `img_scan`,
  `img_digest`, `img_probe`, `img_measure`, `img_calib`, `shape_draft`, `shape_draft_check`, `shape_plan`,
  `shape_sections`, `shape_revolve`, `asm_manifest`, `asm_scan`, `asm_gate`, `gate_plan`, `gate_preflight`,
  `visualreport_report`, `deliver_verify`, `motion_joints`, `motion_status`, `uv_stats`, `clear_check`,
  `surface_help`. `args.dry_run=true` calls also need no session. The only fully `L` families are `ext`
  (`gltf_validate`, `ext_mesh_check`) and the render-guard family (lock/status only).
- **Needs a ready GUI session**: everything that executes or writes — `fix_repair`, `fix_decimate`, `blockout_base`,
  `blockout_refsheet`, `qc_render_views`, `deliver_export`, `gate_run`, `gate_deliver`, `asm_merge`, `asm_repair`,
  `sculpt_setup`/`sculpt_apply`, `surface_loft`/`surface_tessellate`, `shapesolve_solve`, `shape_loft`,
  `generator_save`/`generator_run`, `motion_measure`, and the `gui_*` family (frame/shading/open literally need a
  `VIEW_3D` area). Without a session `blender_op` returns `session_required` — it will not auto-start Blender and
  will not silently downgrade to headless.
- **Always headless**: `blender_run(action="submit", kind="headless")` spawns a fresh `blender -b --factory-startup
  --python <tmp>` from the Gateway (needs `DSH_BLENDER_EXE` and a writable `DSH_BLENDER_WORKDIR`). Queue is bounded
  (pending 64, GPU 1, CPU 2); submit returns a jobId immediately and `wait` does not cancel on timeout. Long jobs must
  be resumable: name outputs by index in a fixed `outdir`, skip existing files, print progress with measured s/step.
  Note the two registries are separate — a `blender_run` jobId is collected with `blender_run(action="collect")`, not
  with the generic job tool. A plugin module can be loaded into such a script with `preload="audit,printcheck"`, and
  if the Gateway/backend is down the plugin ships an official offline bootstrap (`runtime/py/core/offline_bootstrap.py`)
  that exposes the same module APIs inside plain `blender -b`.

A GUI session **is connected on ciara**, and that unlocks the interactive half of the plugin: one `attach`, then
`blender_py` (≈50–150 ms per step with a frame back), `blender_see` for angle checks, executing plan ops in place
(`blockout_base`, `qc_render_views`, `fix_repair`, `deliver_export`, `gate_run`), and the loop search
(`blender_op(action="loop")`) which only runs inside a GUI session. It also means write scopes and txn snapshots are
live, so topology changes are reversible. What it does **not** buy you: heavy work still goes to `blender_run`, and
the per-part build scripts under `build/` must run headless anyway because the judge runs them that way.

## Recipe for chain-chomp-blender

Steps 1–8 freeze the contract; 9–20 build each part with its own script (see **Modular build**); 21–24 assemble,
gate and export. Every op name below is exactly as the catalog spells it.

1. `blender_session(action="doctor")` then `blender_session(action="status")`. If doctor is not ok, stop and write
   nothing (the card says so). Confirm the Gateway answers `/health` and that a GUI instance is attachable.
2. `blender_op(op="catalog", args={family:"audit"})`, `args={family:"print"}`, `args={family:"img"}`,
   `args={family:"shapesolve"}`, `args={family:"assembly"}`, then `audit_help`, `print_help`, `img_help`,
   `shapesolve_help`, `asm_help`, `deliver_help` — copy the argument tables into your notes rather than guessing.
3. `blender_op(op="gate_preflight")`: scene name, unit system, `scale_length`, object/triangle counts and which
   modules are available. Decide and record the unit convention (1 BU = 1 mm for our exports) here, before geometry.
4. `blender_session(action="grant", scopes=["prefix:CHOMP_"], ttl_ms=…)`: one prefix owns every object this job makes.
5. `blender_op(op="shape_draft")` → fill the record (T1 identity/size class, T2 build units with body vs accessories,
   T3 form per part, T4 bumps/recesses/seats) → `blender_op(op="shape_draft_check", args={record:…})`. No mm, no counts.
6. `blender_op(op="img_digest", args={path:"/home/atom/dev/pickup-patchbay/pipelines/ref-to-print/jobs/chain-chomp/refs/ref-side.png"})` — expect
   `verdict=needs_scale` with all mm fields null; keep the bbox, aspect, principal axis, hole circles and native crops.
7. `blender_op(op="img_probe", args={path:…, scan_y:[…], circle:{…}})` for head top/bottom, jaw line, eye circle and
   tooth-row extent in pixels. Crop first with `img_crop` if a detail is small.
8. `blender_op(op="img_measure", args={path:…, known_len:{…}, expect_mm:{head_width:100}})` → the single
   `px_per_mm` for this view, with `delta_pct` against the brief's assumed 100 mm. Write `px_per_mm`, its source call
   and the assumption into `build/interface.json`. No calibration, no mm.
9. `blender_op(op="shape_plan", args={object_class:"generic"})`, then `blender_op(op="shape_sections", args={side:…,"mm_per_px":<calibrated>})`
   to get the station table for the head envelope; sanity-check it against `img_probe` numbers.
10. Draft the envelope numerically with `blender_op(op="shapesolve_solve", args={setup:"def apply(p): …", params:[{name:"head_d",min:80,max:120,init:100}, …], views:[{ref:"…/ref-side.png", from:[-400,0,50], look_at:[0,0,50], ortho_scale:260}], iterations:200})`.
    Read `sensitivity`: any depth-axis parameter will be `unidentifiable` — that is expected from one view, and it is
    the reason the depth value becomes an asserted entry in `interface.json`. Re-check the best parameters with a render
    (`qc_render_views`) rather than trusting the fit score.
11. Write `jobs/chain-chomp-blender/build/interface.json`: `px_per_mm`, head diameter, depth assertion, hinge axis point
    and direction, jaw interface plane, seat positions/radii, eye positions, `clearance_mm: 0.3`, `min_wall_mm: 1.2`,
    `max_triangles_per_part: 20000`, units and `up_axis: "Z"`. This file is the only shared artifact.
12. `blender_op(op="gate_checkpoint", args={label:"before_boolean_work"})` (or `blender_session(action="txn", op="snapshot")`)
    so topology changes are reversible.
13. Build **body_upper** alone: `blender_run(action="submit", kind="headless", script_file="build/body_upper.py",
    args="--interface …/interface.json --out <dir>", preload="geo,printcheck")`, then `blender_run(action="collect", id=…, tail:…)`.
14. Build **jaw_lower** alone the same way (`build/jaw_lower.py`), with the hinge bore and the jaw interface plane taken
    from the same `hinge` block of `interface.json`.
15. Build **hinge_pin** alone (`build/hinge_pin.py`) — a cylinder whose radius is `hinge.bore_mm/2 - clearance_mm/2`
    read from the interface file, so it can never disagree with either bore.
16. Build **teeth_upper** and **teeth_lower** (`build/teeth_upper.py`, `build/teeth_lower.py`): each reads
    `interface.json`'s seat list (positions, radii, depths) that the corresponding body script also reads. Optionally
    register the repeated tooth as a recipe with `blender_op(op="generator_save", args={name:"chomp_tooth", code:…, params:{…}})`
    and re-check it with `generator_run(args={name:"chomp_tooth", args:{n:6}, expect:{objects:6}})`.
17. Build **eye** (`build/eye.py`) from `interface.json`'s eye block; the socket in `body_upper.py` is cut at the same
    centre with radius `eye.r_mm + clearance_mm/2`.
18. Per part, in the GUI session: `blender_op(op="audit_mesh", args={objects:["CHOMP_<part>"], summary_only:true})` —
    require `state=pass`, all zero counts, `closed=true`, `normals_state=pass`. If not, snapshot then
    `blender_op(op="fix_repair", args={objects:[…], actions:["merge_doubles","dissolve_degenerate","delete_loose","recalc_normals"]})`
    and re-audit; `ok=false` means it did not actually improve anything.
19. Per part: `blender_op(op="audit_measure", args={objects:["CHOMP_<part>"]})` against the interface numbers, and
    `blender_op(op="print_report", args={objects:["CHOMP_<part>"], min_mm:1.2, max_angle_deg:45})` — require
    `thin_samples_total=0`, `walls_ok=true`, and no `warnings` (a warning means the wall conclusion is not trustworthy).
20. Per part: if `tris > 20000`, `blender_op(op="fix_decimate", args={objects:["CHOMP_<part>"], target_tris:18000, mode:"COLLAPSE"})`
    then re-run step 18. Never decimate a part you have not already audited as clean.
21. Mate check in the GUI session: `blender_op(op="audit_interference", args={objects_a:["CHOMP_body_upper"], objects_b:["CHOMP_jaw_lower"]})`
    at jaw-closed and, via `motion_measure`, at 45° open; `verdict=refuted` for the clearance pairs. Intended press-fit
    overlaps (teeth in seats) go into an allow list with a stated `max_depth_mm`/`max_volume_mm3` and a reason — never a
    global threshold, and never widen it just to make a scan green.
22. Freeze the gates: write `gate.json` (`units:"mm"`, gates over `audit_scene` with `self_intersect:true`,
    `audit_mesh` per part, `print_report`, `audit_interference` pairs) then `blender_op(op="gate_plan", args={spec_path:…})`
    and `blender_op(op="gate_run", args={spec_path:…, out_json:"…/gate_out.json"})`. Any `skipped` or `degraded` must be
    repaired with `overrides` before you continue.
23. Silhouette check: `blender_op(op="qc_render_views", args={views:[{name:"side", from:[-400,0,50], look_at:[0,0,50]}], res:[1280,720], outdir:"…/qc"})`
    (pass `ref_path` to get IoU per image), then `blender_op(op="visualreport_report", args={ref:"…/ref-side.png", render:"…/qc/side.png", px_per_mm:<calibrated>, iou_fail:0.55, iou_pass:0.8})`.
    Feed the `top_defects` crops and the receipt's repair hint back into the part scripts; do not hand-tune from the picture alone.
24. Export both contracts from a headless script (`preload="deliver"` or plain `bpy`): `form/<part>.obj` with
    `bpy.ops.wm.obj_export(..., export_normals=False, export_uv=False, export_materials=False)`, `parts/<part>.stl` with
    `bpy.ops.wm.stl_export`, both in millimetres (1 BU = 1 mm), Z up; write `form.manifest.json` and
    `parts.manifest.json` against `contracts/`, including the `jaw_hinge` mates. Keep an archive copy made by
    `deliver_export(args={dir:"…/export", name:"chomp_head", fmt:"obj", normalize:false, manifest:true})` plus
    `blender_op(op="deliver_verify", args={path_or_dir:"…/export"})` for the md5 trail.
25. Run the judge (`uv run python -m checks.blender_trial --job-dir jobs/chain-chomp-blender --require-modular`) and fix
    the named failures first; only then re-run steps 18–24 for the parts it names.

## Modular build

Atom's rule: the design is modular and its subcomponents are independent. Each part gets
`jobs/chain-chomp-blender/build/<part>.py` that rebuilds **that part alone** from `build/interface.json` and nothing
else — no sibling imports, no `importlib`/`runpy`/`exec(open(`, no mention of another part's `.stl`/`.obj`, no `parts/`
or `form/` paths. The judge enforces this as `G0.modular`: static rules first, then each script run in a fresh temp
folder containing only that script and `interface.json`, via

```
<blender> -b --factory-startup --python build/<part>.py -- --interface <path>/interface.json --out <dir>
```

and compares `<part>.stl` with `parts/<part>.stl` (bbox within 0.05 mm per axis, volume within 1 %). `interface.json`
must stay under 16 KiB — shared numbers only, never geometry.

Which plugin capabilities suit a standalone, headless, rerunnable part script:

- **The geometry kernel verbs**, not the plan ops. `preload="geo"` (or `offline_bootstrap`) gives `box`, `cyl`, `tube`,
  `prism`, `loft`, `stack`, `boolean`, `hole_cut`, `slots_cut`, `mirror`, `linear_array`, `join`, `bevel`,
  `recalc_normals`, `solid`, plus `mm2u`/`u2mm`, `tri_count`, `bbox_all`. These take explicit coordinates and own no
  shape defaults, which is exactly what a part script needs. `boolean()`'s guard raises on a silent union degradation —
  keep cutters as separate primitives and join after cutting.
- **`bmesh` over `bpy.ops`.** Under `-b` there is no window context, so screen/context-dependent operators can fail;
  build with `bmesh.new()` / `bmesh.ops.create_*` / `create_cone`, name objects explicitly (`CHOMP_jaw_lower`) instead of
  using "currently selected", and make each script idempotent (delete-and-rebuild by name, so a rerun is safe).
- **`surface_loft` → `surface_tessellate`** as the reproducible spec→mesh step for the dome and jaw shell: mm-typed spec,
  same spec hash ⇒ same vertices, no randomness, no `bpy.ops`. The catalog routes these two ops through a GUI session, but
  the surface reference states the module is pure `bpy`+numpy and runs headless too — so in a part script either call the
  module API directly (`preload="surface"`) or reproduce the loft with `geo.loft`/`bmesh`, and validate with
  `surface_validate` before trusting it. Remember thickness/curvature there are approximations — the print gate is still
  `print_report`.
- **Self-checks inside the script**: after building, call the same kernel APIs (`geo.mesh_stats`, `tri_count`,
  `bbox_all`) and assert boundary edges = 0, triangles ≤ the interface's cap, bbox matches the interface numbers. Then
  confirm externally with `audit_mesh` and `print_report` in the GUI session. A part script that fails its own asserts
  is cheaper than a judge failure.
- **Not usable from a part script**: anything needing a GUI session (`fix_repair`, `fix_decimate`, `blockout_base`,
  `deliver_export`, `gate_run`, `qc_render_views`, `asm_merge`) and the `gui_*` ops. Keep repair/decimation in the GUI
  loop, or re-implement it as plain `bmesh` inside the script so the script stays self-sufficient — if you do that, note
  in the receipt why no plugin op was used.

How the hinge and the tooth seats stay matched when parts are built separately: **both sides derive from one entry in
`interface.json`, and neither side may invent its own number.** The file is plain data, e.g.

```json
{
  "units": "mm", "up_axis": "Z", "px_per_mm": 4.12,
  "head": {"diameter_mm": 100.0, "depth_mm": 96.0, "depth_asserted": true},
  "hinge": {"axis_point_mm": [-38.0, 0.0, 34.0], "axis_dir": [0, 1, 0],
            "bore_radius_mm": 3.2, "open_deg_max": 45},
  "seats": {"teeth_upper": [{"at_mm": [x, y, z], "r_mm": 3.6, "depth_mm": 6.0}],
            "teeth_lower": [{"at_mm": [x, y, z], "r_mm": 3.4, "depth_mm": 5.0}],
            "eye": [{"at_mm": [x, y, z], "r_mm": 5.0}]},
  "clearance_mm": 0.3, "min_wall_mm": 1.2, "max_triangles_per_part": 20000
}
```

Rules that make this hold:

- `jaw_lower.py` cuts its bore at `hinge.axis_point_mm`/`axis_dir` with radius `bore_radius_mm`; `body_upper.py` cuts
  the matching bore and lug from the *same* keys; `hinge_pin.py` builds a cylinder of radius
  `bore_radius_mm - clearance_mm/2`. Three scripts, one source number.
- A tooth seat is written once (`seats.teeth_upper[i]`); `body_upper.py` cuts a socket of radius `r_mm + clearance_mm/2`
  and depth `depth_mm`, `teeth_upper.py` builds a tenon of radius `r_mm - clearance_mm/2`. Same for the eye: socket from
  `seats.eye[i].r_mm + clearance_mm/2`, sphere at `r_mm`.
- Clearance is never hard-coded per script: every script reads `clearance_mm` and applies it on its own side, so a loop
  iteration that changes clearance rebuilds all parts consistently.
- If a mate mismatch survives, fix `interface.json` and rebuild both parts — never patch one part against another's mesh
  (that is what `G0.modular` forbids, and the plugin says the same thing: interface changes go back to the spec/manifest,
  not into "looks connected").
- After rebuilding, verify the pair through the plugin rather than by eye: `audit_interference` for the clearance pairs
  (`refuted`), `audit_measure(neighbors:true)` for seat engagement, `asm_scan(args={manifest:…})` if you also build a
  plugin manifest, and `motion_measure` to prove the jaw actually sweeps 0–45° about `hinge.axis_dir`.

## Unknowns

What the sources do not settle for this job:

- **Absolute scale.** One uncalibrated side view cannot give a defensible `px_per_mm`; the brief's "about 100 mm across"
  is an assumption. Until a real-world length is asserted, every mm figure is derived from that assertion, and
  `img_digest` will honestly return `needs_scale`.
- **Depth of the head.** No plugin op recovers depth along the line of sight from one orthographic silhouette;
  `shapesolve` reports such parameters `unidentifiable`. The left-right width stays an asserted value.
- **Hinge range and geometry.** `range_deg: [0, 45]` is a guess in the brief. `motion_measure` can verify whatever axis
  you choose but cannot tell you the true range; `motion_infer_axis` infers an axis from existing objects, not from a photo.
- **Triangle cap and IoU threshold** (20000 per part, 0.6) come from our brief/judge, not from the plugin, and the plugin
  has no gate that combines them into one verdict — `gate_run` covers mesh/print/interference gates, silhouette IoU lives
  in `visualreport_report`/`qc_render_views`, which use their own defaults (`iou_pass=0.95`, `iou_fail=0.85`). Reconciling
  0.6 with those defaults is our decision, and a `degraded` between the thresholds is not a pass.
- **Whether `deliver_export`'s OBJ satisfies `checks.mesh_check`.** The plugin writes `v//vn` faces (normals present) while
  our verified finding is that normals or UVs split vertices and read as non-watertight. The plugin's export path is not a
  supported "no-normals" mode, so the judged OBJ must come from `bpy.ops.wm.obj_export` with those flags off; whether an
  alternative archive export should also be judged is undecided.
- **Manifest schema mapping.** The plugin's `asm_manifest` (`dsh-assembly-manifest/1`) and deliver manifest are not our
  `contracts/form.manifest.schema.json` / `parts.manifest.schema.json`. Nothing in the sources shows a converter, so we
  keep writing our own manifests and use the plugin only for scanning and gating.
- **Plan ops executing on this host.** The Gateway runs on Node 24.22.3 on ciara (the plugin inside dsh loads on
  Node 22). This card used read-only catalog and help calls only, so whether every plan op executes here is still to be seen.
- **Organic tooth character.** The catalog explicitly says it does not cover creature/organic modelling; `sculpt_*` gives
  reproducible displacement brushes but no reference-driven organic shaping, so "tooth that looks like Chain Chomp's" is a
  judgement call plus silhouette verification, not something an op settles.
