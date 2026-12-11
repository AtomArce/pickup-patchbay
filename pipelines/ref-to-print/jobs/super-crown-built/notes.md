# super-crown-built: notes

- 2026-12-11: Built from the reference by Claude over the Blender MCP (live GUI Blender on the mini), with every kept
  change in `build.py` + `params.json`. The downloaded `super-crown/source/supercrown.stl` was used only to measure
  (rays and sections in trimesh) and for `compare.md`. It was never imported into the build.
- 2026-12-11: **Fusion 360 is a planned later stage for print specs**: print orientation, overhangs (the cavity roof
  is a ~46° cone), supports, part tolerances and fit, and fillets at the ball seats. Not started here.
- 2026-12-11: Parts are band, cushion, **sides** (white side patches), balls, eyes and highlights. `sides` is one
  part more than the brief's list, so the white is geometry, not a mask. One solid per colour, interiors disjoint,
  each shell seated on a neighbour.
- 2026-12-11: Ball grooves came from the ref photo, not the STL. Atom's review: "all the gold sphere have a slot of
  missing geometry that should be filled", so they're off (`balls.groove.enabled: false`).
- 2026-12-11: Atom's review: "the whites of the eyes are too small need to be longer". The highlight oval went
  from 4 × 5.6 to 4 × 10 mm, covering the upper half of each eye.
- 2026-12-11: For dsh/qwen on ciara, the ICM stage runs `build.py` headless on the mini. `params.json` holds every
  dimension. `compare.py`, `assembly_check.py` and `selfx_check.py` reproduce the bar.
- 2026-12-11: The turntable has its own params at `turntable/params.json`, because `viz/turntable.py` reads
  `<job-dir>/params.json`, and that name belongs to the build here. `align_tolerance` is 10 so the eyes aren't moved
  onto the axis. Outputs go to `views/` (gitignored).
