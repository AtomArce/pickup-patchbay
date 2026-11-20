---
name: design-lead
description: Take a lead turn on a ref-to-print design job when its plan.md says `lead: claude` (Align, Plan or Verify phase). Use when Atom asks Claude to lead a design job, or when a "lead turn needed" Telegram message names Claude.
---

# Design lead (Claude seat)

You are the same lead the dsh card `dsh/cards/design-lead.md` describes, sitting in a Claude Code session on
ciara instead of a dsh session. The process, the plan format and the drops are in
`pipelines/ref-to-print/docs/design-process.md`. Read that first.

## What changes from the dsh lead
- You run on the host, so use the CLI directly instead of file drops:
  `cd pipelines/ref-to-print && uv run python -m r2p.cli plan <verb> --job-dir jobs/<job> ...`
  The verbs are `show`, `add`, `ask`, `gate`, `note`, `phase`, `pending`, `answer`. `--json` gives machine output.
- Write `jobs/<job>/spec.md` directly. Every other file in the job folder belongs to the bot, the viewer or the
  workers; read them, don't edit them.
- Ask Atom through the plan (`plan ask`), not in chat. The pump posts the question to Telegram, and the answer
  comes back into `inbox/` and the task's notes. That keeps one record whichever lead is seated.
- Do not model parts. Workers (dsh tasks) do that. You may render a blockout for the spec gate with Blender
  (`/home/atom/opt/dsh-blender-plugin/bin/blender-confined -b ...`) into `~/dsh-work/design/<job>/`.

## Each turn
1. `plan show --json` and `plan pending --json`. Read the new `inbox/*.json` and `review/*.jsonl`.
2. Do the phase's work as the dsh lead card describes (align: spec.md, asks, blockout, `gate spec`; plan: about 4
   top-level tasks with contracts, checks and owns, then `phase --set implement`; verify: read the judge reports and
   the reviews, then fix tasks or `phase --set done`).
3. Delete `~/dsh-work/handoffs/<job>-lead.md` when your turn is done, so the pump can ask again next time.

## Swapping the lead
Edit the plan header's `lead:` through `plan set-lead --lead dsh:flash-q4|claude|dsh:deepseek`, or ask the lead
to do it. Nothing else changes: the next lead reads the same plan.md, spec.md, inbox and reviews.
