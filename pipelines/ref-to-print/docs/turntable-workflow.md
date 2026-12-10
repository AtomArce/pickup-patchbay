# Turntable tools: looped product videos from STLs

The tools that turn a job's STLs into a seamless looped turntable on a white background. **How a job is run**
(stages, hosts, gates) lives in the ICM workflows `~/dev/ai-vfx-lab/workflows/{lookdev,turntable}`; this page is
the reference for the tools those stages call. Blender runs on the mini; the agent runs on ciara.

## The pieces

| Piece | Path | What it does |
|---|---|---|
| Params | `jobs/<job>/params.json` (`turntable.params/1`) | Everything a job decides: parts, materials and colour regions, orientation, motion, camera, lights, render |
| Script | `viz/turntable.py` | Job-agnostic. Stages `build`, `ortho`, `check`, `render`; `--quick` for a preview |
| Probe | `viz/probe.py` | Before params exist: STL stats, ranked smooth islands and an island-coloured ortho sheet |
| Check | `checks/turntable_check.py` | MP4 frame count and size, loop seam (frame 1 vs N+1), white corners; `--quick` for the preview |
| Card | `dsh/cards/turntable.md` | A pointer to the ICM workflows (the cuff-era card is retired) |

## Running the tools directly (on the mini)
```bash
/Applications/Blender.app/Contents/MacOS/Blender -b --factory-startup --python viz/probe.py -- --job-dir jobs/<job>
```
```bash
/Applications/Blender.app/Contents/MacOS/Blender -b --factory-startup --python viz/turntable.py -- --job-dir jobs/<job> --do build,ortho,check,render --quick
```
```bash
uv run python -m checks.turntable_check --job-dir jobs/<job> --quick
```
Drop `--quick` for the final. Outputs land in `jobs/<job>/views/`:

| Stage | Quick | Final |
|---|---|---|
| build | `views/<job>.blend` | same |
| ortho | `quick-ortho.jpg` (300 px tiles) | `ortho.jpg` (400 px tiles) |
| check | `quick-####.png`, `quick-sheet.jpg` | `check-####.png`, `check-sheet.jpg` |
| render | `<job>-quick.mp4` (540², 24 samples) | `<job>.mp4` (1080², 64 samples) |

The ortho sheet is the rest pose from 6 orthographic views: front (-Y), right, back / left, top, three-quarter.
**Judge colour from it**, not from 3/4 frames. Through the Blender MCP or dsh `blender_run`, where args do not
arrive, use the `runpy` snippet in `turntable.py`'s docstring.

## params.json reference
- **parts**: `name`, `stl` (`source/<file>.stl`), `role` (`body`, or `attached` for parts sitting on it),
  `material`, optional `placement: seats` (a print layout of loose pieces, seated on the body's flat seats; the
  piece count must equal the seat count) and optional `regions`.
- **material**: `base` (linear RGB 0-1), `roughness`, `metallic`, `specular`.
- **orientation**: `flat` (the ring axis vertical), `upright` (on edge) or `as_is` with `up_axis` (`+Z`, or `+Y`
  for a Y-up export).
- **regions** (colouring one solid): `crease_deg` (30), optional `fine_crease_deg` (15), `materials` and `rules`.
  - Each face takes the first rule whose `where` is true, else the part's own material.
  - Names in `where`, in mm after orientation (on the ground, centred, **front = -Y**): `x y z`, `r` (from the spin
    axis), `az` (degrees, -90 = front), `nx ny nz`, `rank`/`area` (its smooth island's size rank, 0 = largest,
    and mm²), `frank`/`farea` (the same at the fine crease), `span` (the face's longest edge), and `abs min max`.
  - A material may be `{"two_tone": {"a": spec, "b": spec, "mask": expr, "width": w}}`. The mask is evaluated per
    vertex (same names, vertex normals) and the shader blends `a` → `b` across mask = ±`width`, so a colour edge
    that is not a modelled edge comes out smooth.
- **motion**: `frames`, `fps`, `spin_turns`, `spin_direction`, `bounces`, `bounce_amp_frac` (0.02-0.06),
  `lift_frac`.
- **camera**: `lens_mm`, `azimuth_deg`, `elevation_deg`, `margin` (bounding sphere × margin fills the frame).
- **lights**: `key_w`, `fill_w`, `rim_w`, `world_light`, and per light `<name>_az`, `<name>_el`, `<name>_size`
  (defaults key -35/45, fill 145/30, rim 90/60, size 2 × subject).
- **render**: `engine` (`CYCLES`), `samples`, `resolution`, `check_frames` (include 1 and frames+1 for the seam
  check), `out_blend`, `out_video`, `out_check_prefix`.

What `build` does, in order: import the STLs (mm → metres), seat loose pieces, check attached parts sit on the
body, orient and put the assembly on the ground at the origin, apply regions, rig `PIVOT` (bounce) → `SPIN`
(rotation) → meshes, key the spin linearly over frames 1 to N+1 and the bounce every frame, then light (a world
that is white to the camera but dim for lighting, three area lights, a shadow-catcher floor) and frame the camera.
Cycles renders on the GPU it finds (Metal, OptiX, CUDA, HIP); every rendering process re-enables it.

## The jobs so far (Dec 2026)

| Job | Model | How it got there | Final |
|---|---|---|---|
| `chunli-cuff` | Black cuff + 6 loose white spikes | `placement: seats` puts each spike on a seat; `flat`; one spin, two bounces | 8 s loop |
| `coin-bank` | Single gold solid | `as_is`, one material; camera tried at 5/12/20°, 20 kept | 8 s, 972 s render, seam 0.00011 |
| `super-crown` | Single solid, four colours | `up_axis +Y`; regions: cushion = island rank 1 as a two-tone pink/white (mask on `abs(nx)` with a seam fade), eyes by capsule outline + `span < 4`, white highlights first; key light raised to 50°, fill 0.2 for shape; camera 15°, margin 1.05 | 8 s, 902 s render, seam 0.00017 |

The crown's colour took six rounds with Atom (white shape twice, eye bottoms, highlights, lighting, camera). That
loop is now lookdev 02 → 03 → 04, and its lessons are the dated lines in `lookdev/_config/pitfalls.md`.
