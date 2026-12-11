# Super Crown: built geometry vs the downloaded STL

11 Dec 2026 (rev 2, after Atom's review: balls whole, no grooves; eye highlights longer). Built: `build.py` + `params.json` → `source/{band,cushion,sides,balls,eyes,highlights}.stl`.
Bar: `jobs/super-crown/source/supercrown.stl` (downloaded; used only for measuring and for this comparison).
Both are in the same frame (+Y up, front +Z, mm), so nothing is re-oriented or rescaled before comparing.

**Verdict: all six bar items pass.** The caveats below are things that differ from the original on purpose, plus
two measurement notes.

| # | Bar | Original | Built | Result |
|---|---|---|---|---|
| 1 | Watertight, manifold, no self-intersections, every part | 1 solid: watertight, 0 open / 0 non-manifold edges, 0 self-intersections | 6 parts: all watertight, 0 open / 0 non-manifold / 0 degenerate, 0 self-intersections | **PASS** |
| 2 | Bounding box within ±2 % | 127.51 × 90.70 × 127.52 mm | 127.40 × 90.70 × 127.40 mm (−0.09 / −0.01 / −0.09 %) | **PASS** |
| 3 | Silhouette IoU ≥ 0.95 (front, side, top ortho) | — | front **0.993**, side **0.992**, top **0.983** | **PASS** |
| 4 | Min wall ≥ 1.2 mm | 3.27 mm | thinnest part 1.27 mm (highlights); eyes 1.49, band 1.75 mm | **PASS** |
| 5 | At least as good on manifold faults, loose pieces, triangles (equal fidelity) | 0 faults, 0 loose, 103,450 tris | 0 faults, 0 loose, **91,630 tris (−11 %)** | **PASS** |
| 6 | Side-by-side ortho sheet | `review/ortho-compare.jpg` | | done |

## How each number was measured

Raw outputs are next to this file: `compare.json`, `mesh-check.json`, `assembly-check.json`, `selfx-check.jsonl`.
Re-run them from `pipelines/ref-to-print`:
```bash
/Applications/Blender.app/Contents/MacOS/Blender -b --python jobs/super-crown-built/build.py -- --params jobs/super-crown-built/params.json --out jobs/super-crown-built/source/
```
(run it from the job folder if you use the relative paths in the spec; both work)
```bash
uv run python -m checks.mesh_check --mesh jobs/super-crown-built/source/{band,cushion,sides,balls,eyes,highlights}.stl jobs/super-crown/source/supercrown.stl --min-wall 1.2 --out jobs/super-crown-built/mesh-check.json
```
```bash
uv run python jobs/super-crown-built/compare.py --masks jobs/super-crown-built/review --json jobs/super-crown-built/compare.json
```
```bash
uv run python jobs/super-crown-built/assembly_check.py --json jobs/super-crown-built/assembly-check.json
```
```bash
/Applications/Blender.app/Contents/MacOS/Blender -b --factory-startup --python jobs/super-crown-built/selfx_check.py -- jobs/super-crown-built/source/band.stl jobs/super-crown-built/source/cushion.stl jobs/super-crown-built/source/sides.stl jobs/super-crown-built/source/balls.stl jobs/super-crown-built/source/eyes.stl jobs/super-crown-built/source/highlights.stl jobs/super-crown/source/supercrown.stl
```

### 1. Watertight, manifold, self-intersections
Sources: `checks/mesh_check.py` (watertight, winding, volume > 0), `compare.py` (open, non-manifold and degenerate edge
counts, trimesh), manifold3d (every part loads with `Error.NoError`), and `selfx_check.py` (Blender BVH self-overlap,
the 3D Print Toolbox method).

| Part | Tris | Watertight | Winding | Open / non-manifold / degenerate | Shells | Self-intersections (raw BVH pairs) |
|---|---|---|---|---|---|---|
| band | 39,296 | yes | yes | 0 / 0 / 0 | 1 | 0 (0) |
| cushion | 23,686 | yes | yes | 0 / 0 / 0 | 1 | 0 (16) |
| sides | 10,784 | yes | yes | 0 / 0 / 0 | 2 | 0 (0) |
| balls | 15,120 | yes | yes | 0 / 0 / 0 | 5 | 0 (0) |
| eyes | 1,848 | yes | yes | 0 / 0 / 0 | 2 | 0 (0) |
| highlights | 896 | yes | yes | 0 / 0 / 0 | 2 | 0 (0) |
| *original* | 103,450 | yes | yes | 0 / 0 / 0 | 1 | 0 (0) |

The raw BVH pairs are coplanar neighbours that only share a corner, on a flat area: the cushion cavity's apex. Re-tested in 2D (shrunk 0.1 %), none overlap. Both counts are in `selfx-check.jsonl`.

### 2. Bounding box
Union of the six part STLs vs the original (`compare.json` → `bbox`). Same minimum Y (−0.44). X and Z are 0.11 mm
short: sphere tessellation (56 × 28) at the side balls' outermost points.

### 3. Silhouette IoU
`compare.py` rasterises every triangle orthographically at 0.1 mm per pixel: front looks along −Z, side along −X,
top along −Y. Each image is the union of all parts. The masks are `review/iou-{front,side,top}.png`.

| View | IoU | Original only | Built only |
|---|---|---|---|
| front | 0.9932 | 32.1 mm² | 20.2 mm² |
| side | 0.9921 | 32.5 mm² | 28.7 mm² |
| top | 0.9828 | 4.0 mm² | 158.4 mm² |

What's left in top is a thin blue line along the band between the points (`review/iou-top.png`): the build's rim
edge is slightly fuller there (the rim curve is a two-term fit). Front and side differ only in hairlines.

### 4. Minimum wall
`checks/mesh_check.py --min-wall 1.2` (2,000 area-sampled rays per part):

| band | cushion | sides | balls | eyes | highlights | *original* |
|---|---|---|---|---|---|---|
| 1.75 | 6.01 | 2.45 | 18.94 | 1.49 | 1.27 | 3.27 |

A denser probe (20,000 rays, same method) puts the band's thinnest at **1.30 mm**: still a pass, but that is the
real margin. The original is one fused solid, so its thinnest wall can't be a seam between colours; ours is measured
per part, which is the harder test.

Three thin spots turned up during the build, and each was fixed in the design (none by relaxing the check):
- **Cushion (0.016 mm):** a knife edge where the vertical pink/white boundary met the hollow cone underneath. Below
  z 40 the boundary now runs along the cone's normal, so they meet square (`sides.bend_z`).
- **Band (0.01–0.3 mm):** feathers where the flared band ran into the bottom of each point-ball socket at ~50°. The
  tip now curls in 2 mm under each ball (`band.tip_curl`), so the wall meets the ball at a blunt angle.
- **Highlights (0.99 mm):** seated 1.3 mm deep instead of 1.0.

### 5. Faults, loose pieces, triangles
- Manifold faults: 0 in every part, 0 in the original.
- Loose pieces: **0**. A part may hold several shells by design (2 white sides, 5 balls, 2 eyes, 2 highlights), so
  `assembly_check.py` checks that every shell touches another part: the largest gap is 0.000 mm for all 14 shells.
  The parts don't interpenetrate: the largest pairwise overlap is 0.031 mm³ (band/sides, float32 STL rounding).
- Triangles: 91,630 vs 103,450 (−11 %). On fidelity: the IoU above is ≥ 0.98 in all three views, and the ortho sheet
  shows no faceting beyond the original's under the turntable's flat shading. The balls are ~3k tris each,
  against ~4k on the original's (counted on its surface); no faceting shows at turntable size. Chord error on the 192-step lathes is ≤ 0.01 mm.

### 6. Ortho sheet
`review/ortho-compare.jpg`: the original painted with the round-3 rules (rendered fresh through `viz/turntable.py`'s
ortho stage) above the build with one material per part (same tool, same colours), with the three IoU overlays
below. The turntable is `views/super-crown-built.mp4` (gitignored), built from `turntable/params.json`. It is 8 s, 240
frames at 1080², Cycles at 64 samples on Metal, ~15 min. `checks/turntable_check.py` passes: 240 frames, loop seam
0.00016, background 253 (`turntable-check.json`).

## Where the build differs from the original on purpose
| What | Why |
|---|---|
| **Eyes and highlights are their own solids.** The eyes sit 1.2 mm into pockets in the band; each highlight (a 4 × 10 mm oval, upper half of the eye) sits 1.3 mm into its eye. | The eye-bottom bug can't happen: the black is a part, not a painted region. |
| **White sides are their own solid:** the outer bulge of the two side lobes (r > 36 mm, seam to seam), down to the band. | Atom, round 2: "needs to go down the side". No normal-threshold mask to tune. |
| Band tip curls in 2 mm under each point ball | Removes the seam feather (item 4). Hidden under the balls in every view. |
| Hollow underside stops lower (apex z 66 vs ~75) | Leaves 5 mm of cushion under the top ball's socket, now a separate part. The parts hold **+9.2 %** more volume (329,750 vs 301,907 mm³). It's internal: no silhouette or bbox effect. |
| No fused one-piece STL | Fusing parts whose shared faces are triangulated differently left float32 slivers in manifold3d, so the volume is the sum of the disjoint parts. |

## Tier passes (screenshots in `review/`)
1. **Tier 1, silhouette** (`pass1-tier1-clay.png`): everything from measured params at once: lip, cone wall with a
   linear rim, cushion lathe, five spheres, eye and highlight bosses. IoU front 0.994 / side 0.993 / top 0.969.
   Mesh faults found and fixed: side-cutter edges on lathe meridians (offset the sampling), a 2-triangle lip/wall
   sliver (cleanup pass), and a boolean-order sliver in the sides (cut the sides before the band).
2. **Tier 2, main shapes** (`pass2-colour-angles.png`): the rim is concave, not linear (fitted `rim_lin`,
   `rim_quad`); top IoU 0.969 → 0.982. Compared with the photo at its angle.
3. **Tier 3, features** (`pass3-grooves-vs-photo-angle.png`): ball grooves from the photo. Then the print fixes from
   item 4, and the triangle budget (balls 56 × 28, lip 36).
4. **Atom's review, rev 2** (`rev2-whole-balls-long-highlights.png`): "all the gold sphere have a slot of missing
   geometry that should be filled" → grooves off (`balls.groove.enabled: false`); "the whites of the eyes are too
   small need to be longer" → highlight oval 4 × 5.6 mm → 4 × 10 mm (`highlights.semi_z` 2.8 → 5.0, centre z 29.8 → 28.0).

Visual match vs the ref photo (`visual-match-checklist`, geometry only): silhouette **Match**, proportions **Match**,
depth (lip, rim fillet, lobes, seams) **Match**, hero features (5 balls, V rim, eyes black to the edges with
highlights, white down the sides) **Match**, ball grooves left out at Atom's request (rev 2).

## Determinism
Two headless runs (rev 2; three for rev 1) of `Blender -b --python build.py -- --params params.json --out source/` gave byte-identical STLs:
```
574bdee67819d6c60fedf4f417704387c0520c7c  balls.stl
b50e9f05d3dbeb10f2fe52388366fb085129b94c  band.stl
c77a5f34cf477fda83f82bceb578bf14f8cbe264  cushion.stl
15f76dfa5072fed6b8ddd6c9847de1955d37f188  eyes.stl
545877f8aa1953bbe24d3b7960d39e23549e3be4  highlights.stl
564ffe32318bb0685324672718c13bd262abc2c4  sides.stl
```
Blender's Manifold boolean solver is multithreaded. Its geometry is the same every run but its triangle order isn't,
so `export()` writes triangles in a canonical sorted order. STLs are gitignored (`jobs/*/source/*.stl`); rebuild them
with the command above.

## Not measured / not done
- Print orientation, overhangs, supports, tolerances between parts, slicing: the Fusion 360 stage (see `notes.md`).
  The cavity roof is a ~46° cone, borderline for printing upright without supports.
- The IoU and assembly scripts are new and live in this job folder. They aren't in `checks/` and have no tests yet.
