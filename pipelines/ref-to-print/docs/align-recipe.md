# Align recipe: how the lead turns references into an approved spec

This is how a 3D modeller works: sort the references, block out the big form at the brief's scale, match a camera to each reference, model the design's intent as a few numbers, and tune those numbers by looking at overlays. Precision comes from the engineering pass (joints, tolerances), never from pixels. It came out of the chain-chomp-v2 pilot (2026-11-20): the lead read mm off pixels, and perspective made that wrong.

## 1. Sort the references
Write a `## References` table in `spec.md`: ref | kind (photo or artwork) | view | what it is good for.
- **Artwork** (stylised, no real camera): trust its shapes, design intent and counts; don't measure it.
- **Photo** (real lens): trust how the form reads once the camera is matched.
- Two refs that are the same image count as one witness. In the pilot, `front-01.jpg` was the same artwork as `side-01.png`.
- Note which ref answers which question: the open mouth for counts, the closed mouth for interlock, three-quarter for eye position.

## 2. Block out the big form at the brief's scale
The ball's diameter comes from the brief (for example 96 to 100 mm), never from an image. Then place the mouth line, the eyes and the hinge as **angles on the ball**, not mm: the mouth's height as an elevation angle, how far round the head the mouth wraps, and the eye's elevation and azimuth.

## 3. Match a camera to each reference
`tools/refmatch.py` (Blender-side) projects the model through a camera matched to the ball in each reference, and outlines each part over the image. `jobs/<job>/cameras.json` holds one entry per ref:
```json
{"ref": "/abs/.../refs/three_quarter-01.jpg", "az_deg": 30, "el_deg": 5, "lens_mm": 50, "radius_mm": 48,
 "head": "auto", "name": "tq"}
```
- **View angles:** `az_deg` 0 looks at the face (+X), 90 is the left side (+Y), and `el_deg` > 0 is from above.
- **Distance and centring:** these come from the ball (`head`: `auto` finds it, or give `center_px` and `radius_px`).
- **Artwork:** use `"ortho": true`.
- **Tuning the camera:** change `az_deg` and `el_deg` until the eyes and mouth corners line up. That is the modeller nudging the camera. Tune the camera before the design numbers.

Run it through the plugin with an inline script, because `blender_run` drops `args` and `env`:
```
blender_run(action="submit", kind="headless", file="<W>/.../blockout.blend",
  script="import sys, runpy\nsys.argv=[sys.argv[0],'--','--cameras','<abs cameras.json>','--out','/home/atom/dsh-work/design/<job>/overlay']\nrunpy.run_path('<W>/pipelines/ref-to-print/tools/refmatch.py', run_name='__main__')")
```
It writes `overlay-<name>.png` per ref and a `refmatch.json` (per-part pixel boxes and the silhouette IoU, which is a sanity number only).

## 4. Model the design intent as parameters
Repeated features are one element plus an array. For teeth, use `tools/tooth_row.py` (one tooth arrayed round the mouth rim, joined to a base strip, watertight):
```json
{"name": "CHOMP_teeth_upper", "n": 4, "arc_deg": [-55, 55], "rim_radius": 44, "thickness": 5,
 "z_base": 6, "direction": "down", "heights": [11, 14, 14, 11], "tip_width": 1.0}
```
**CAD variant (installed 2026-11-20):** `tools/tooth_row_b123d.py` builds the same row from the same parameters with build123d, an exact BREP CAD kernel. It gives true arcs, filleted tips, a STEP export and the matching **glue-seat cutter** (the strip grown by `glue_gap`; measured gap 0.150 mm when 0.15 was asked). Subtract the cutter from the mouth plate, so the seat fits by construction. From Blender, use `ns["build_cad"](params, workdir)` (after `ns = runpy.run_path(".../tools/tooth_row.py")`), which returns `(row, seat_cutter)` imported into the scene.
- **Where it runs:** build123d lives in its own venv, `/home/atom/opt/b123d-venv` (Python 3.12, numpy 2). It runs as a child process of Blender, so Blender's numpy 1.24 is never touched, and the child inherits the Landlock sandbox. `workdir` must be under `/home/atom/dsh-work`.
- **Cost:** about 5 s per row against 0.7 s for `build`.
- **Which to use:** `build_cad` for engineered features (tooth rows and their seats, later pins and keys), and plain Blender for organic shapes.

The lower row is the same with `direction: "up"` and its own `n`, `heights`, and `stagger` (0.5 puts its tips between the upper tips). Keep these parameters in `build/interface.json` (shared numbers), so the modelled parts use exactly what Atom approved.

## 5. Tune by looking
Loop: change one parameter → rebuild → rerun refmatch → look at every overlay. Stop when the outlines sit on the reference features in **every** view. If two views disagree, the camera is off (go back to step 3) or the references disagree (ask Atom). Also look from an angle no reference shows (`blender_see`), to check it still reads as the character.

## 6. Show Atom the blockout, not numbers
The spec gate's `images` (up to 4): one blockout render plus up to 3 overlays, the most telling views first. Its summary states the design as intent ("4 large upper teeth over 110°, 6 smaller lower teeth staggered between them") and what changed since the last gate. Atom approves the look here. Joints and tolerances are designed after this, in the spec's connection table.

## 7. Engineering after the look
The connection table (glue seats, pins, notches) and assembly order use the clearances in `docs/design-process.md`. Before the full print, print a joint test piece with `gen/coupon.py`: a pin in its hole, one tooth in its seat.
