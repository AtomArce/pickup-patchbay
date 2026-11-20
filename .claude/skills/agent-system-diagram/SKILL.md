---
name: agent-system-diagram
description: Diagram the dsh + Blender design-agent system (Atom, Telegram and viewer, pump, plan.md, lead and worker sessions, Blender Gateway and tools, checks), with the live state of each active design job (phase, task tree, what is running, what waits on Atom). Use when Atom asks to see, diagram, map or explain the agent system, the design pipeline, how the pieces connect, or "where are we" on a design job.
---

# Agent system diagram

The system is documented in `pipelines/ref-to-print/docs/design-process.md` (the process and contracts) and
`pipelines/ref-to-print/docs/align-recipe.md` (the Align method). This skill turns the system into pictures:
a fixed architecture diagram, plus the live state of each active job read from its `plan.md`, the pump's
bookkeeping, the dsh queue and the services.

## Steps
1. **Generate.** From the repo root:
   `python3 .claude/skills/agent-system-diagram/system_diagram.py --out <scratchpad>/agent-system.md`
   It is stdlib only and read-only, and takes about 10 s. It shells out to `r2p plan show`, `dsh-queue list` and
   `systemctl --user is-active`.
2. **Check the static part is still true.** If the code changed since the diagram was written, update the
   `STATIC` Mermaid in `system_diagram.py`, not the generated file. Look for new pieces (a new tool, a new
   gate, a new service) in `docs/design-process.md`, the cards in `pipelines/ref-to-print/dsh/cards/design-*.md`
   and `~/dev/dsh/src/dshops/design/pump.py`.
3. **Show it.** The terminal does not render Mermaid. When the visualize tools are available (`mcp__visualize__*`):
   call `read_me` with module `diagram` first, then `show_widget` with an HTML page that loads Mermaid from
   `https://esm.sh/mermaid@11/dist/mermaid.esm.min.mjs` (theme `base`, dark mode from `document.documentElement.dataset.mode`) and renders each block with `mermaid.render`. Put the live table first and the architecture below
   it. Without the visualize tools, publish the Markdown as an Artifact page, or send it with SendUserFile.
4. **Explain in 5 lines or fewer:** the phase, what is running now, what waits on Atom, and anything stuck. Signs
   of a stuck job: `failed` tasks, a lead stopped for "no drops", or the pump timer not active.
5. **Commit only the static version.** This repo is public. To refresh the committed doc, run
   `python3 .claude/skills/agent-system-diagram/system_diagram.py --static --out pipelines/ref-to-print/docs/agent-system.md`.
   Never commit the live state, and never add tokens, chat ids, hostnames or URLs to either.

## Reading the diagrams
- **Architecture:**
  - Atom talks only through Telegram (the bot) and the 3D viewer.
  - The pump is the only thing that queues dsh work. It reads `plan.md`, which only the `r2p plan` CLI writes.
  - Sessions change the plan through `plan-out/` drops, and the pump ingests them after each run.
  - Every Blender process is under Landlock and writes only under `~/dsh-work`.
- **Phase flow:** Align (spec gate) → Plan → Implement (part gates) → Verify.
- **Task tree colours:** green done, blue open, yellow claimed, grey blocked (waiting on its children or a re-gate),
  red needs Atom, dark red failed. Solid edges are parent → child (decomposition); dotted edges are deps.
