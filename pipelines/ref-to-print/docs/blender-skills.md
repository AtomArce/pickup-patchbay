# Blender skill library (reference, read-only)

`~/dev/blender-skills` on the mini (github.com/arjun988/blender-skills, MIT) has ~100 Blender agent skills in
`.claude/skills/<name>/SKILL.md`, plus shared docs in `.claude/skills/references/`. Read it for method; copy nothing.
It's game-art oriented and knows nothing about printing: for print rules this repo's `checks/` is the authority.
Added 11 Dec 2026 after the `super-crown-built` job.

| Use | Skill or doc | Why |
|---|---|---|
| Start a job | `blender-director` | Skill-routing table: a reference-photo prop goes to prop-artist + a style skill |
| Reference match | `references/reference-image-match.md`, `reference-analysis-template.md`, `visual-match-checklist.md` | Reference Analysis first, build in tiers, screenshot-compare loop (max 3 passes) |
| Modelling | `prop-artist`, `blender-modeler`, `hard-surface` | Primitives, modifiers, part logic |
| Procedural | `procedural-modeling`, `geometry-nodes` | Alternative to bpy-scripted shapes (`jobs/super-crown-built/build.py` is scripted) |
| Image to 3D | `meshy-3d` | A mesh from photos via the Meshy API: **costs credits and sends images out, so ask Atom first**. Useful as a measuring stick when there's no downloaded STL. |
| Clean-up | `retopology`, `sculpting` | Only when starting from a generated or scanned mesh |
| Look | `stylized-style`, `cartoon-style`, `materials`, `lookdev` | Shape language, palettes |
| Verdict | `qa-review` | Ship / no-ship template with screenshots |

Not relevant to printed props: genre, worlds, horror packs, engine exports, LOD, collision, rigging.

Worked example: `jobs/super-crown-built/` (`reference-analysis.md`, `compare.md`).
