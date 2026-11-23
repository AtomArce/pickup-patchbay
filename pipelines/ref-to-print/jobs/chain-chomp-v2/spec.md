# Chain Chomp v2 — spec (v5, 2026-11-22 — clevis capture folded in per Atom's answer)

v5 2026-11-22. Atom answered the T7 hinge-capture ask (inbox 2026-11-21 23:06): **option A — move
the lugs inward to Y = ±(11…17)** so the 20 mm tang sits between the lug inner faces and cannot
slide off the axle; pin stays 6.0 × 30. This is the only approved number changed (internal — no
look change); spec gate stays approved, `build/interface.json` (clevis, pin, clevis_capture) and
`part_spec.json` (hinge_pin bbox) are folded to match. Assembly order updated: the jaw hangs on
the pin **before** the pin is pressed into both lug holes.

v4 2026-11-21. Changes since v3 (Atom send-back 2026-11-20 21:18: "a table with every tooth
(upper 1–4, lower 1–6) — height, base width, position along the rim, and which photo each number
comes from"): the **Per-tooth sizes** section is now the fitted table built from the camera-matched
three-quarter overlay — `build/tooth_table.json` dumped from the tuned `tools/tooth_row.py` params
in `build/interface.json`, **never mm read off pixels**. Atom cut the s02-open/f01-open camera
matching on 2026-11-21 ("the three-quarter match is enough for the spec gate"), so all ten teeth
carry three_quarter-01 as their numeric witness; the artwork (side-01 = front-01) contributes the
upper row's *relative* heights by eye only, per the fit contract. Key dimensions now match
`interface.json` (hinge point and mouth plane reconciled; earlier ≈-ranges superseded).
Frame: **+X forward** (mouth faces +X), **+Z up**, **+Y left**. Origin at head centre.
Tooth azimuths run round +Z from +X (left is +Y) — the refmatch/tooth_row frame.

## References

Sorted and counted in `study/refs.md` (T1.2.1, reviewed by the lead against the images).
Views below: **V1** = front-01.jpg / side-01.png (one artwork), **V2** = side-02.jpg,
**V3** = three_quarter-01.jpg.

| ref | kind | view | what it is good for |
|---|---|---|---|
| side-01.png | artwork (stylised official render, no real camera) | open mouth ≈ 45°, head ¾ turned left, camera slightly above | **the count witness**: the whole upper row exposed head-on; upper row's *relative* heights judged here by eye (never measured) |
| front-01.jpg | artwork | **same image as side-01.png** (pixel-verified) | not a second witness — V1 counts once, not twice |
| side-02.jpg | photo (in-game camera, real perspective) | left profile, jaw wide open ≈ 60° | qualitative witness that the **lower row runs deeper toward the hinge** than the upper row ends; supports 0–60° ruling. Camera match cut by Atom 2026-11-21 — contributes **no numbers** |
| three_quarter-01.jpg | artwork (studio close-up on white) | mouth **closed**, front ¾ | **the only camera-matched witness (tq-closed, iou 0.96)** — source of all ten teeth's positions, heights and base widths; interlock band topology |

Per recipe step 1: artwork → trust shape/intent/counts, don't measure; the fitted overlay projects
the *design* onto the ref, so numbers come from the design parameters that make the outlines sit,
not from pixel distances.

## Parts

| part | colour | rough size (mm) | print orientation |
|---|---|---|---|
| body_upper | black | 96 × 96 × 57 upper dome shell, 2.4 wall | mouth plane down on bed, dome up; tree supports on outer dome and clevis lugs |
| jaw_lower | black | 90 × 96 × 40 wedge shell, 2.4 wall | chin side down, tilted onto its chord, mouth face up; supports on mouth face |
| hinge_pin | black | Ø6.0 shaft × 30 long, Ø9 × 2 flange one end | vertical, flange on bed |
| teeth_upper | white | arched strip ≈ 88 × 34 × 29 incl. 23 mm teeth, **4 teeth** | base strip flat on bed, tips up |
| teeth_lower | white | arched strip ≈ 87 × 38 × 35 incl. 29 mm teeth, **6 teeth** | base strip flat on bed, tips up |
| eye ×2 | white | 16 × 12 × 3 oval each | back flat on bed, dome up; two per plate; pupil painted after print |

Assembled head ≈ 96 × 96 × 99 closed including eye domes → inside the 100 × 100 × 100 target
(teeth are internal). Hollow shells at 2.4 mm wall ≈ 90 g total (brief min wall 1.2 respected).

## Key dimensions

- Head sphere **Ø 96** (leaves room in the 100 mm box for the 1.5 mm eye domes).
- **Hinge axis**: along Y through `A = (-30, 0, -2)` mm (reconciled with the fitted blockout's
  `interface.json`; the older draft point (-34, 0, +6) is superseded); pin **Ø 6.0**, length 30
  (shaft y −15…+15 in the assembled frame), flange Ø 9 × 2 (y +15…+17) in a counterbore on the
  outer lug face (flush). Both lug holes are 0.2 press fits — the axle is fixed and supported at
  **both** ends; the jaw turns on the shaft in its 6.8 tang hole (0.8 free).
- **Closed mouth plane P**: `z = 0`, slot half-width 1.5 mm (through the head centre; the mouth
  line reads at mid-height as in front-01). The mouth line's rise toward the far corner in
  three_quarter-01 is the artwork's view angle, not a design pitch.
- **Clevis** (v5, Atom 2026-11-21): two lugs on body_upper, 6 thick, at **Y = ±(11…17)**, pin
  holes Ø 5.8; jaw **tang** 20 wide, hole Ø 6.8, **1 mm side clearance per flank** — the tang sits
  *between* the lug inner faces (±11), so it is captured axially (2 mm total play, cannot fall
  off). The jaw's sector stop cheeks run at the full capture width 22 across the 0–60° zone so the
  stop flats bear flat-on-flat on the lug inner faces at 0° and 60°.
- **Shell**: wall 2.4 mm min (≥ brief min_wall 1.2), halves open at the mouth plane.
  **Hollow confirmed** (Atom, 2026-11-20).
- **Teeth**: **4 upper + 6 lower** (Atom ruling 2026-11-20; view-by-view counts below), following
  the mouth rim over **152° of arc (az ±76°) upper / 164° (az ±82°) lower** — fitted so both rows'
  corner teeth reach the silhouette edge as in three_quarter-01. Full per-tooth numbers in
  *Per-tooth sizes*; tooth outer face flush with the Ø96 sphere.
  - Closed mouth: the 4 upper tips land between lower tips (4:6 stagger — upper az
    ±25.3°/±76° sit in the lower-row gaps at ±16.4/±49.2/±82°), giving the alternating zigzag
    band of three_quarter-01. **The crossing teeth never touch:** the rows are radially
    stacked. Upper tooth band r 42.75–47.25 (OD flush with the Ø96 sphere); the lower band
    passes inside it, lower OD ≤ 42.25 (≥ 0.5 mm radial clearance at every crossing), so the
    lower outer face sits ~5 mm behind the upper — the seam of the closed band in
    three_quarter-01 is exactly this step. The fitted rim_radius 45/44 were centre-lines for
    silhouette matching; splitting the two rings is a part-stage parameter split, not a
    look change. Tooth envelopes stay inside the swept clearance zone (see Motion).
- **Tooth seats**: recess 2.0 deep in the mouth roof / jaw face, glue gap 0.15, perimeter locating
  lip — sized for the 4-tooth and 6-tooth strips respectively.
- **Eyes**: oval 16 × 12, domed 1.5 above the sphere surface; centre direction elevation 38°,
  azimuth ±45° from front; shallow oval pocket 1.2 deep. Pupil is paint after print (Atom,
  2026-11-20).
- **Clearances**: 0.3 mm on all body↔jaw mating faces (brief constraint); pin clearances per
  connection table.

## Motion

- `jaw_hinge`: one rotation about the hinge axis; **closed 0° → open 60°** (Atom, 2026-11-20:
  wider than the brief's 45° guess; side-02's open mouth agrees).
- Hard travel stops: the jaw tang is a sector whose flats hit the lug inner faces at 0° and 60°.
  The stops are at the clevis, so biting forces never load the teeth.
- Collision rule: body_upper interior is trimmed by the (jaw + teeth envelope) swept 0–60° and
  grown 0.3 mm; jaw_lower is trimmed by body_upper grown 0.3 mm. Uniform 0.3 gap through the
  whole swing.
- Open pose: at 60° the jaw front rim swings ~50 mm below the sphere bottom (open silhouette
  ≈ 105 mm tall); the 100³ target box applies to the **closed** head.
- Teeth mesh when closed (4 upper tips staggered between the 6 lower tips, crossing with
  ≥ 0.5 mm radial clearance on the stacked rings, no bonded contact; the visible band reads
  ~flush from the front) and part cleanly within the first ~5° of swing.
- Hinge feel: **free hinge** (Atom, 2026-11-20) — 0.8 mm diametral clearance on the jaw bore, no
  friction fit, no detent. At rest the jaw hangs open under its own weight and swings; the stops
  hold 0° and 60°.
- Chain/stake out of scope (head only, per brief).

## Connection table

| mate | parts | method | numbers | why |
|---|---|---|---|---|
| jaw_hinge_fix | body_upper ↔ hinge_pin | pin | pin_d 6.0; hole_clearance 0.2; fixed_end a (body lugs, both holes); axis A(-30,0,-2) dir (0,1,0) | pin press-fits into both clevis lugs and becomes the fixed axle, supported at both ends (v5 capture) |
| jaw_hinge_free | hinge_pin ↔ jaw_lower | pin | pin_d 6.0; hole_clearance 0.8; fixed_end none | jaw swings freely on the axle (Atom chose free hinge, code-route clearance) |
| teeth_upper_seat | body_upper ↔ teeth_upper | glue_seat | seat_depth 2.0; glue_gap 0.15; locating recess | arched **4-tooth** strip drops into the mouth-roof pocket; lip locates before glue touches |
| teeth_lower_seat | jaw_lower ↔ teeth_lower | glue_seat | seat_depth 2.0; glue_gap 0.15; locating recess | arched **6-tooth** strip in the jaw-face pocket, mirror of the upper row |
| eye_seat | body_upper ↔ eye (×2) | glue_seat | seat_depth 1.2; glue_gap 0.15; locating recess | shallow oval pocket keeps the dome proud 1.5 mm and aligned to the mouth line |

Body_upper ↔ jaw_lower have **no bonded mate** — they meet only through the pin and at the tang
stops (0.3 sliding gap elsewhere).

## Assembly order

1. Slide **jaw_lower**'s tang (Ø 6.8 hole) centred onto the **hinge_pin** shaft (shaft y −15…+15,
   tang 20 wide → 5 mm of shaft stands proud beyond each tang flank).
2. Put the clevis over the axle: press the pin tip through the −Y lug hole (Ø 5.8), then press the
   flange end **flange-first** into the +Y lug hole and counterbore until the flange sits flush at
   y = 17 (0.2 interference). The pin is now fixed to body_upper at both ends.
3. Check the hinge: ~1 mm side play per flank, stops touch flat-on-flat at 0° and 60°, swing 0–60°
   a few times to bed it.
4. Glue **teeth_upper** (4 teeth) into the mouth-roof recess of body_upper (dry-fit first, mouth
   closed, to confirm tip alignment across P).
5. Glue **teeth_lower** (6 teeth) into the jaw recess; close the jaw to set the 4:6 stagger, keep
   closed until cured.
6. Glue the two **eye** domes into their side pockets (last, so they stay clean for painting the
   pupils).

## Open questions

None open. Resolved with Atom on 2026-11-20/21/22:

- **Q1 (T2) — hinge feel** → **free hinge**: 0.8 mm diametral clearance, loose, easy print.
- **Q2 (T3) — solid vs hollow** → **hollow**, 2.4 mm wall (~90 g).
- **Q3 (T4) — eyes** → **single eye part**, pupil painted after print (6 parts total).
- **Q4 (T5) — jaw range** → **0–60°** (wider than the brief's 45° guess).
- **Q5 (gate send-back 20:13) — tooth counts** → **4 upper + 6 lower** (Atom ruling; cross-checked
  in every ref view, see Counts below).
- **Q6 (gate send-back 21:18) — tooth sizes** → table below, fitted on the tq-closed overlay.
  Method agreed with Atom: when camera matching stalled (4 of 5 attempts), Atom cut it
  (2026-11-21): "the three-quarter match is enough for the spec gate."
- **Q7 (ask on T7) — tang capture on the pin** → **option A** (Atom, 2026-11-21 23:06): lugs move
  inward to Y = ±(11…17), everything else stands; see Key dimensions *Clevis* and
  `interface.json clevis_capture`.

## Counts from the references

Counted at full resolution plus per-row zoom tiles with a pixel ruler (`study/refs.md` T1.2.1 —
the authority for this table; lead re-checked V2 and V3 against the images on 2026-11-20).
V1 and side-01 are the **same artwork** (pixel-verified), so they are one witness, not two.

| feature | count | which ref views show it | how hidden ones were inferred |
|---|---|---|---|
| teeth upper | **4** | V1: all 4 down-tips across the open mouth fully exposed, leftmost edge-on at the lip — **the view that rules**. V2: 3 distinct + the rear one merging into the mouth corner → 4. V3: 4 down-apexes on the band (last two compressed toward the far corner) | None hidden: V1 faces the open mouth head-on and nothing behind the row shows a 5th upper tip in any view |
| teeth lower | **6** | V1: 4 up-tips clear; rear tips occluded by the swung-down right mouth corner. V2: 5 distinguishable (edge-on front fang, 2 bright, 1 shadowed, corner flake) **and the row visibly continues toward the hinge past the last lit tooth, deeper than the upper row ends**. V3: 5 up-tips interleaved 1-per-gap with the 4 uppers, + a 6th wedge fused into / wrapped behind the near corner (≥5 clearly, not 6 unambiguously) | **No single view counts 6.** 6 = V2's row running deeper toward the hinge (the qualitative witness that lower > upper) + V3's interlock band (4 uppers fitting ≥5–6 lower gaps) + Atom's ruling 2026-11-20. No view contradicts 4 + 6 |
| eyes | **2** | Each ref shows exactly one eye in full; the other is over the far side of the sphere at these angles | Bilateral symmetry of the head; brief lists `eye, count: 2`; Atom Q3: one eye part per side, pupil painted |
| chain links | n/a (out of scope) | V1: ~4 links + shackle to the stake ring; V2: 5–6 round rings, last leaves frame | Not modelled — head only per brief assumptions |
| stake | n/a (out of scope) | V1: stake top at the right edge, chain anchored to it | Not modelled — head only per brief assumptions |
| hinge pin / clevis lugs / jaw tang | 1 / 2 / 1 | none — internal parts | Design decisions (connection table), not visible in any ref |

**Honesty note (from T1.2.1):** V3's band shows ~9–10 triangles but only **4 down + 4 up apexes
are unambiguous** at native resolution; the far quarter compresses ~5 triangles into a short run
and the 6th lower tip is a wedge fused at the corner. V3 is consistent with 4 + 6 but does **not**
prove 6 lower teeth on its own — that rests on V2's deep row plus Atom's ruling. Don't cite V3 as
"all 10 visible". Artwork caveat: V3's triangle chords are wider than the ruling lower-tooth chord
would project at this scale — trust its counts and interlock, never its mm.

## Per-tooth sizes (fitted 2026-11-21 — Atom send-back of 21:18)

Method (docs/align-recipe.md steps 2–5, as Atom directed): blockout at the brief's scale →
tq-closed camera match (iou 0.96) → tooth rows as `tools/tooth_row.py` param blocks in
`build/interface.json` → tuned on `overlay-tq-closed.png` until the outlines sit on the teeth →
`build/tooth_table.json` dumped **from the same parameters the blockout uses** (cannot drift).
**No mm were read off pixels.** Azimuth 0° = mouth centre line (+X); + toward the chomp's left;
heights are mm at the approved Ø96 scale and as a fraction of head radius R = 48.
Lead re-checked the fit at native resolution on 2026-11-21 (`overlay/band_zoom.png`): seam edges
agree within ~2° over the near and middle of the band.

| tooth | az along rim (°) | share of rim (pitch) | height (mm) | height / R | base width (mm) | which photo the numbers come from |
|---|---|---|---|---|---|---|
| upper 1 | −76.0 | 152° arc / 4 → 50.7° pitch | 14.0 | 0.292 | 29.8 | three_quarter-01 (tq-closed fit); right corner tooth |
| upper 2 | −25.3 | " | **23.0** | 0.479 | 29.8 | three_quarter-01; right central canine — relative size 14:23:23:13 cross-checked **by eye** on side-01/front-01 artwork (V1: two big central canines, smaller outer) |
| upper 3 | +25.3 | " | **23.0** | 0.479 | 29.8 | " left central canine |
| upper 4 | +76.0 | " | 13.0 | 0.271 | 29.8 | three_quarter-01; left corner tooth |
| lower 1 | −82.0 | 164° arc / 6 → 32.8° pitch | 8.0 | 0.167 | 21.4 | three_quarter-01; right corner stub (see caveat) |
| lower 2 | −49.2 | " | 19.0 | 0.396 | 21.4 | three_quarter-01 |
| lower 3 | −16.4 | " | **29.0** | 0.604 | 21.4 | three_quarter-01; right central fang — tallest tooth |
| lower 4 | +16.4 | " | **29.0** | 0.604 | 21.4 | " left central fang |
| lower 5 | +49.2 | " | 19.0 | 0.396 | 21.4 | three_quarter-01 |
| lower 6 | +82.0 | " | 8.0 | 0.167 | 21.4 | three_quarter-01; left corner stub (see caveat) |

Base widths are uniform per row by construction (tooth pitch × base_frac 0.75 upper / 0.85 lower);
the rows are symmetric by design — mirrored left/right. The 4 upper tips land in the 6 lower gaps
(4:6 stagger), reproducing the closed-band interlock.

**Uncertainty and honesty (do not oversell these numbers):**
- **Azimuths carry a systematic yaw error up to ±15°.** A sphere's silhouette is blind to yaw;
  at the fitted az_deg = 2 the far-eye oval projects onto bare black in three_quarter-01 (true
  yaw likely +15…+45°). Atom cut the yaw re-check (2026-11-21) and ruled tq "enough for the spec
  gate", so rim positions are reported as fitted. **Relative pitch and the interlock are robust;
  absolute rim azimuths and far-corner registration are not** (drift up to ~1 tooth width toward
  the far corner). If per-corner mm placement ever matters (it does not for printability or the
  look), revisit yaw with Atom first.
- **Heights and base widths are the robust outputs** — they set the teeth's look and are insensitive
  to yaw at the fit's centre.
- **Corner teeth (lower 1/6 at 8 mm) are the weakest numbers**: every ref shows them only as
  slivers at the mouth corners; the fit seats their outlines at the silhouette edge. Conservative
  stubs; refine at part review if Atom wants them bigger.
- side-02 (V2) confirms qualitatively that the lower row reaches deeper toward the hinge than the
  upper row ends (its unmatched camera contributes no numbers); V1's open mouth confirms the upper
  row's relative heights by eye.
