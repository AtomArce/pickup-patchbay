# Design process v1: lead, one plan.md, pulled tasks, human gates

**Status:** contract, 2026-11-20. Lanes A to D build against this file, and they do not change it without the lead (Claude, this session).

## Why
In round 4 (`docs/blender-trial-results.md`), dsh built all 12 Chain Chomp parts, but nobody agreed how the parts connect. The only feedback was a single check after a 3-hour iteration.

This process makes the design explicit and interactive. It is deliberately boring:
- **Roles:** a lead agent decomposes the job, writes each task's contract and verifies.
- **State:** one shared `plan.md` is the state.
- **Pulled work:** tasks are pulled, not assigned.
- **Phases:** Align → Plan → Implement → Verify.
- **Human gates:** two of them block the work: **Spec/Align** and **per-part review** (Atom, 2026-11-20).

## Folder layout of a design job
```
jobs/<job>/
  brief.json            # S0 contract (now with joints[] and assembly_order[])
  spec.md               # Align output: parts, dimensions, motion, connection table, assembly order
  plan.md               # THE state file (format below)
  refs/<view>-NN.jpg    # reference photos; view = front|side|top|back|three_quarter|detail
  inbox/*.json          # messages from Atom (Telegram replies, photo notices); written by the bot
  review/comments.jsonl # comments pinned to a part or joint (viewer or Telegram)
  review/approvals.jsonl# gate verdicts
  build/<part>.blend    # one per part (docs/blender-route.md, round 4 contract)
  parts/, form/, *.manifest.json, reports/, views/
```

## plan.md format
A free-text Markdown header for people, then a `## Header` block and one `## Tasks` section of fenced YAML blocks. Only `r2p plan` (lane A) rewrites the header and task blocks, atomically under a flock (`jobs/<job>/.plan.lock`). Nothing else edits them by hand. People and agents act through the CLI, the bot or file drops.

````markdown
# Design plan: chain-chomp-v2
(free text: goals, notes; r2p plan keeps everything above "## Header" unchanged)

## Header
```yaml
job: chain-chomp-v2
phase: align            # align | plan | implement | verify | done
lead: dsh:flash-q4      # dsh:flash-q4 | dsh:flash | dsh:deepseek | claude
gates: [spec, part]     # blocking human gates
budget: {max_tasks: 300, max_depth: 10}
created: 2026-11-20T14:00:00Z
```

## Tasks
```yaml
id: T1
parent: null
title: Connection design
kind: spec              # spec|question|study|model|check|review|fix|verify  (lead: spec, question, verify; workers: the rest)
contract: spec.md has a connection table row for every mate in brief.motion, each with method and numbers
check: cd pipelines/ref-to-print && uv run python -m r2p.speccheck --job-dir jobs/chain-chomp-v2   # shell, run from the repo root (host and dsh alike), or "human"
owns: [jobs/chain-chomp-v2/spec.md]
deps: []
status: open            # open|claimed|done|failed|needs_human|blocked
claimed_by: null        # e.g. "dsh-queue:71" or "claude"
gate: null              # spec|part when this task waits for Atom
result: null            # one line; details in the run dir
notes: []               # appended lines "YYYY-MM-DDTHH:MMZ who: text"
```
````

Rules:
- **`id`:** dotted. A child of `T1.2` is `T1.2.N`. Depth is the number of parts, so `T1.2.3` has depth 3. The maximum depth is `budget.max_depth`, and the maximum number of tasks is `budget.max_tasks`. `add` refuses beyond either.
- **Ready:** a task is ready when its `status: open`, every id in `deps` is `done`, its parent is not `blocked`, and the phase allows it. `spec` and `question` tasks may run in `align`, and every kind may run in `implement`.
- **`next`:** returns the ready task with the smallest id, in natural sort order (`T2` < `T10`).
- **Split instead of done:** a task whose worker split it gets `status: blocked`, with `result: split into T1.1..T1.4`. It turns `done` by itself when all of its children are done.
- **`needs_human`:** set by `ask` or by a gate. It never shows in `next`. `answer` or `gate` moves it on.

## File drops: how a session changes the plan
Sessions have no network and cannot run host commands, so they write YAML files into **their worktree** at `plan-out/NNN-<verb>.yaml`. The host runs `r2p plan ingest --job-dir jobs/<job> --from <worktree>` after the run, applies the files in name order, and deletes them.

| verb | fields | effect |
|---|---|---|
| `add` | `parent`, `title`, `kind`, `contract`, `check`, `owns`, `deps` | new child task(s); a list is allowed. The ids are assigned by ingest |
| `done` | `id`, `result` | marks the task done; ingest re-runs its `check` first, and a failure means `failed` |
| `split` | `id`, `result` | marks the task `blocked`; its children come in the same drop |
| `ask` | `id`, `question`, `options` (optional list) | the task becomes `needs_human`; the bot posts the question |
| `gate` | `id`, `gate` (spec\|part), `summary`, `images` (paths under `~/dsh-work` or the job), `link` | the task becomes `needs_human`; the bot posts the gate with buttons |
| `note` | `id`, `text` | appends to `notes` |
| `phase` | `set` (align\|plan\|implement\|verify\|done) | changes the plan header's phase; lead turns only (a run with no `--task`) |

A drop that names an unknown id, exceeds the budget, or tries to edit a task outside the run's own task subtree is rejected. Ingest writes the reason to `jobs/<job>/inbox/ingest-errors.json`, and the rest of the drops still apply.

## Human loop
**The bot (lane B, dsh repo):**
- `/design <job>` sets the chat's active job; `/design new <job>` creates `jobs/<job>/` with a stub `brief.json`.
- **Photos:** a photo sent while a job is active gets view buttons (front, side, top, back, three_quarter, detail). It is saved as `refs/<view>-NN.jpg`, and `inbox/<ts>-photo.json` records it.
- **Questions:** `POST /v1/design/ask {job, task, question, options?}` sends the question. Options become buttons, and free text works too. The answer arrives by button, or by a Telegram reply to the question message (`reply_to_message_id`, kept in `~/dsh-work/design/<job>/messages.json`). The bot writes `inbox/<ts>-answer.json {task, text, by}` and runs `r2p plan answer`.
- **Gates:** `POST /v1/design/gate {job, task, gate, summary, images[], link}` sends the photo(s), the summary and the 3D link, with **[Approve]** and **[Send back]** buttons. Approve runs `r2p plan gate --task T --verdict approve`. Send back asks for a comment and then runs `r2p plan gate --task T --verdict revise --comment "..."`.

**The viewer (lane C):** click a part or joint, then **Comment**, **Approve** or **Send back**.
- `POST /api/review {job, part, joint?, xyz?, text?, verdict?, task?}` appends to `review/comments.jsonl` or `review/approvals.jsonl`, and a verdict also runs `r2p plan gate`.
- It needs a per-run token: `serve` prints it, and it is added to the deep link as `&t=`.

**What `r2p plan gate` does:**
- `approve` marks the waiting task done.
- `revise` adds a `fix` child task whose contract quotes Atom's comment, and puts the waiting task back to `blocked` until that fix is done.

`approvals.jsonl` lines are `{"ts","job","task","gate","part","verdict":"approve|revise","comment","by":"telegram|viewer|cli"}`.

## Joints (lane C; contracts and checks)
`parts.manifest.json` `mates[]` gains an optional `joint` object:

| method | fields | meaning |
|---|---|---|
| `glue_seat` | `seat_depth_mm` (≥ 0.8), `glue_gap_mm` (0.1 to 0.2), `locating`: `lip`\|`recess` | part b sits in a recess or lip on part a, with a glue gap |
| `pin` | `pin_d_mm`, `hole_clearance_mm` (diametral: 0.2 to 0.4 for a pin fixed by friction, up to 1.0 for a free-running hinge; the code route uses 0.8), `fixed_end`: `a`\|`b`\|`none`, `axis_origin`, `axis_direction` | a separate pin part, or a pin on one part, in a hole |
| `notch_key` | `key_w_mm`, `key_depth_mm`, `clearance_mm` (0.1 to 0.3), `asymmetric`: true, `glue`: true\|false | a key on b fits a notch in a; it fits one way only |

The brief gains:
- `joints[]`: `{mate, method, why}`;
- `assembly_order[]`: a list of step strings.

Joint fields are optional, so old manifests stay valid. `checks.joint_check` measures each declared joint on the meshes and is wired into the judge as `G2.joints`.

## Phases and who does what
| Phase | Lead does | Gate |
|---|---|---|
| align | reads refs and brief, asks questions (`ask`), writes `spec.md` (connection table, assembly order, key dimensions), renders an exploded view, posts `gate spec` | **spec** (blocking) |
| plan | writes about 4 top-level tasks with contracts and checks (`add`), then sets the phase to implement | none |
| implement | none: workers pull tasks; a part task ends with `blender_part_check` passing, a render, and `gate part` | **part** (blocking, per part) |
| verify | runs the full judge (G0 to G3, `G2.joints`, `G3.features`), opens `fix` tasks or sets the phase to done, sends Atom the final sheet | none (info only) |

## The lead seat (swappable)
All state is files plus the `r2p plan` CLI, so the lead is whatever agent drives it. The `lead:` header picks the route:
- **`dsh:flash-q4` (default) and `dsh:flash`:** `dsh-design pump` queues `dsh/cards/design-lead.md`, rendered for the phase, with `model: flash-q4` and `reasoning: high`.
- **`dsh:deepseek`:** the same card with the DeepSeek model id. It needs that provider in the staging patch; until then `pump` refuses it with a clear message.
- **`claude`:** `pump` posts "lead turn needed" to Telegram and writes `~/dsh-work/handoffs/<job>-lead.md`. A Claude Code session runs `skills/design-lead/SKILL.md` with the same CLI.

Worker tasks (`model`, `check`, `fix`) always go to dsh through `dsh/cards/design-task.md`.

## Pump: pulling the work (lane D)
`dsh-design pump --job <job>` runs one step:
1. Ingest the finished runs.
2. Post new asks and gates to the bot.
3. If no design job of this job is queued or running: if the phase needs the lead, queue the lead card; else take `r2p plan next`, mark it claimed, render a task card and queue it.

It runs from a systemd user timer every 2 minutes, for the jobs listed in `~/dsh-work/design/active.txt`. It never queues more than one job per design job, because the GPU is shared and there is one engine (ADR-0001).

## Safety (from round 4)
- **Landlock:** every Blender the Gateway starts goes through `~/opt/dsh-blender-plugin/bin/blender-confined`, which allows writes only under `~/dsh-work`, `/tmp`, `~/.config/blender` and `~/.cache`. The GUI Blender is launched through it too.
- **Gateway memory cap:** 20 GB.
- **Stale sessions:** `bin/dsh-blender-reset` (dsh) runs before every design run and clears dead sessions from the Gateway.
- **dsh `owns`:** solo and loop runs now fail when they edit outside `owns`.
