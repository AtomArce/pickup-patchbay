# Reference Analysis: Super Crown (built from the reference)

Written before any geometry, 11 Dec 2026 (template: `blender-skills/.../reference-analysis-template.md`, trimmed to what
a printed prop needs).

**Reference:** `jobs/super-crown/refs/ref-photo.jpg` (Atom's printed crown on a foam head, 3/4 front, slightly above),
Atom's brief (`ai-vfx-lab` `icm/turntable-run1`: `workflows/jobs/super-crown-r1/inputs/brief.md`), and his round-2
review notes ("the black patch is not taking up the whole eye", "the whites ... need to go down the side").
**Measuring stick:** `jobs/super-crown/source/supercrown.stl`, used only for numbers (below), never imported into the build.
**Target:** printable multi-colour prop, 5+ separate solids, one colour each.
**Match goal:** close match of silhouette (IoU ≥ 0.95 in front, side and top), proportions within ±2 %.

## 1. Subject
- **Type:** prop. A toy crown: gold band with a rolled base lip, four points with balls, a pink pillow inside, a ball on top.
- **Style:** stylised, smooth, rounded (game-asset look). No wear, no texture.
- **Axes:** export frame = the original's: **+Y up, front +Z** (eyes face +Z). In Blender the build is Z-up, front -Y,
  rotated to the export frame on write. Turntable keeps `up_axis: +Y`, so after its orientation front = -Y.
- **Size:** 127.5 × 90.7 × 127.5 mm (X × Y-up × Z), from the STL's bounding box.

## 2. Silhouette and proportions (measured on the STL, mm, Y up)
Four-fold symmetric about the Y axis: points and balls at azimuth 0/90/180/270° (+X, +Z, -X, -Z), valleys at 45°.

| Mass | Measured | How it was measured |
|---|---|---|
| Base lip | rolled ring, y -0.44 → ~10.5; r 30.7 (inner) → 44.2 (outer), widest at y ≈ 4.5 | horizontal sections every 2 mm |
| Band wall | cone; outer r = 41.3 + 0.39 (y − 12.5); inner r ≈ 37.8 + 0.345 (y − 12.5); wall 3.5 → 5 mm | sections + radial rays |
| Rim | triangle wave in azimuth: 36.5 at the valleys (45°) → ~55 at the points (0°), straight edges | highest band hit per azimuth |
| Point balls (4) | R ≈ 9.5, centre r ≈ 54.2, y ≈ 61.5 | radial max 63.75 at y 61–62, top 71.0 at r 54 |
| Top ball | R ≈ 9.5, centre y ≈ 80.8 on the axis | top 90.26, r 9.4 at y 80.5 |
| Cushion | pillow: centre dome y 75 (r 10) dipping to 72 (r 24–26), ring lobe 72.6 (r 30), outer bulge r 50.3 at y 51, down to the band inside at y ≈ 37 | top-down and radial rays |
| Cushion lobes | four lobes centred under the point balls, shallow seams at 45° (0.6 mm narrower, 1.6 mm lower) | radial rays at 0–45° |
| Underside | hollow cone cavity from below, r 40.6 at y 28.5 → apex near y 75 | upward rays |
| Eyes (2) | raised upright capsules on the front band: centre x = ±12.1, y 12.6 → 34.5 (22 tall), 9 wide, 2.0 proud, domed edge | forward rays on a 1 mm grid |
| Highlight | small embossed oval at the top of each eye (< 30 mm² island) | `super-crown/params.json` notes |

**Shape language:** all curved; a revolved base with an azimuth-dependent rim; spheres; a quilted pillow.

## 3. Camera
Ref: 3/4 front from slightly above, ~50 mm lens feel, crown small in frame (on a head). Comparison views are orthographic
front, side and top (the bar), plus the turntable camera from `super-crown/params.json` (elev 15°, az 35°, 50 mm).

## 4. Lighting
Ref: soft studio, white sweep, key upper left, soft shadows. Turntable keeps the hand-made job's light rig (key 50° elev).

## 5. Colour palette (round-3 linear values → sRGB hex)
| Role | Linear | Hex | Part |
|---|---|---|---|
| Gold | 0.95, 0.60, 0.02 (rough 0.35, metal 0.3) | #F9CB27 | band, balls |
| Pink | 0.87, 0.33, 0.45 (rough 0.55) | #F09BB3 | cushion |
| White | 0.85 (rough 0.55) | #EDEDED | cushion side patches |
| Black | 0.02 (rough 0.45) | #272727 | eyes |
| Highlight | 0.85 (rough 0.4) | #EDEDED | eye highlights |

## 6. Materials
Satin plastic/paint. Gold slightly metallic. No weathering. One material per solid, so no region rules are needed.

## 7. Hero features (must include; ticked after the build, see `compare.md`)
- [x] Rolled base lip, flared band, four straight-edged points (V valleys)
- [x] Five gold balls: four on the points, one on top
- [x] Pink quilted cushion that bulges over the valleys, four lobes, centre dome
- [x] White patches on the side lobes (±X), running **down the side** to the band (Atom, round 2)
- [x] Two black capsule eyes on the front, **black edge to edge and top to bottom** (Atom, round 2): eyes are their own
      solids, seated in pockets in the band, so the black can't miss
- [x] A white highlight on each eye, its own solid seated in the eye
- [x] Not in the STL, seen in the photo: a groove round each ball. First left out; added in tier 3 (1.2 × 1.2 mm
      ring groove, `balls.groove`). Silhouette cost: none measurable.

## 8. Gap vs the hand-made job (what this build fixes)
| Area | Reference | `super-crown` (STL + paint rules) | Priority |
|---|---|---|---|
| Eye colour | black to the bottom | painted by outline; gold showed at the eye bottoms for 3 rounds | P0 |
| Side whites | white down the side | normal-threshold mask, tuned twice | P1 |
| Part split | multi-colour print | one merged solid, 103k triangles | P1 |

## 9. Skills read
`reference-image-match`, `reference-analysis-template`, `visual-match-checklist`, `prop-artist`, `qa-review`
(blender-skills, read-only). Print checks come from this repo (`checks/mesh_check.py`), which those skills lack.

## 10. Plan
1. Tier 1, silhouette: band (lip, cone, rim wave), cushion volume, five balls → screenshot vs ref.
2. Tier 2, main shapes: lip profile, rim thickness, cushion lobes and seams, underside cavity → screenshot.
3. Tier 3, features: eye pockets and eye solids, highlights, white side solids → screenshot.
4. Everything kept goes into `build.py` + `params.json`; then the bar checks (`compare.py`) and a turntable.
