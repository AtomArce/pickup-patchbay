# Instructions for Claude Code in pickup-patchbay

Owner: Atom. Pickup Patchbay is Atom's independent, local-first project: a router agent and local models plugged into
VFX production software. The pipeline here is `pipelines/ref-to-print/` (reference images to 3D-printable parts).

## Working rules
- **This repo is PUBLIC** and has a project page (`index.html`). Never commit private hostnames, tailnet addresses,
  personal data, client or employer material, secrets or model weights. Keep drafts in `private/` (gitignored).
- Ask Atom when something is unclear. Label claims **verified** (it was run) or **unverified**.
- Setup and tests run from `pipelines/ref-to-print` (Python 3.11 or newer, uv): `uv sync && uv run pytest -q`
  (about 2.5 min; tests that need Blender or build123d skip when those are missing).
- Viewer logic test, same folder: `node --test web/r2p-viewer/test-viewer-core.mjs`.
- Jobs are in `jobs/<job>/`. Reference images and generated geometry are not committed; see the `.gitignore` files.
- Checks are in `checks/` (exit 0 pass, 1 fail, 2 bad input); file formats between stages are in `contracts/`.
- Docs: the pipeline `README.md` and `docs/`. Skills: `skills/` in the pipeline and `.claude/skills/` at the root.
- To drive a job, run `uv run python -m r2p status <job>` and follow `skills/ref-to-print/SKILL.md`. Never edit
  `job.state.json`, a manifest or a report by hand.
- Units are millimetres. The pipeline imports no code from other repos and calls no paid API.

## Shared routine
- Start with `uname -s` and `git status -sb`. One writer per branch.
- End with: Result, Checked, Where, Next. Label claims verified or unverified.
- Ask before you push, merge, delete or spend money, unless Atom already asked for it.
- Log failures in docs/failure-log.md and decisions in decisions/.
- Ask before running a trial or experiment nobody asked for, in the cloud too: research reads and proposes. A repository's normal tests on your own code change don't need asking.
- After an update or trim, check that it works. Don't compare or measure unless asked.
- Use Sonnet for easy tasks and subagents; keep the larger model for hard work.
- T3 Code is the window, dsh is the agent and Qwen4 is the model. When it matters, confirm which worker and which machine.
