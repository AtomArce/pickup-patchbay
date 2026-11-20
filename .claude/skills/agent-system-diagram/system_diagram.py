#!/usr/bin/env python3
"""Diagram the dsh + Blender design-agent system, with its live state, as Mermaid.

Stdlib only. Reads (all read-only):
  * the active design jobs (~/dsh-work/design/active.txt) and each job's plan.md via
    `uv run --project pipelines/ref-to-print python -m r2p.cli plan show --json`
  * the pump's bookkeeping (~/dsh-work/design/<job>/pump.json) and the dsh queue (`dsh-queue list --all --json`)
  * service state: the pump timer, the Blender Gateway, the queue worker, the engine model (/health)

Prints a Markdown document (two Mermaid diagrams plus a status table) to stdout, or writes it with --out.
This repo is public: the output names only structure and counts. No tokens, chat ids, hostnames or URLs.

    python3 .claude/skills/agent-system-diagram/system_diagram.py [--out docs/agent-system.md] [--static]
"""

from __future__ import annotations

import argparse
import collections
import json
import os
import subprocess
import urllib.request
from datetime import UTC, datetime
from pathlib import Path

REPO = Path(__file__).resolve().parents[3]
R2P = REPO / "pipelines" / "ref-to-print"
HOME = Path.home()
DESIGN = HOME / "dsh-work" / "design"
DSH = Path(os.environ.get("DSH_DIR", str(HOME / "dev" / "dsh")))


def sh(cmd: list[str], cwd: Path | None = None, timeout: int = 60) -> str:
    try:
        r = subprocess.run(cmd, cwd=cwd, capture_output=True, text=True, timeout=timeout, check=False)
        return r.stdout
    except (OSError, subprocess.TimeoutExpired):
        return ""


def unit_state(name: str) -> str:
    return sh(["systemctl", "--user", "is-active", name]).strip() or "unknown"


def engine_model() -> str:
    try:
        with urllib.request.urlopen("http://127.0.0.1:8080/health", timeout=3) as r:
            m = json.loads(r.read().decode()).get("model", "")
    except (OSError, ValueError):
        return "down"
    return "q4 (UD-Q4_K_XL)" if "q4" in m else ("flash (IQ3_XXS)" if "iq3" in m else (m or "unknown"))


def gateway() -> str:
    try:
        with urllib.request.urlopen("http://127.0.0.1:39877/doctor", timeout=3) as r:
            d = json.loads(r.read().decode())
        return "GUI connected" if (d.get("addon") or {}).get("connected") else "no GUI"
    except (OSError, ValueError):
        return "down"


def active_jobs() -> list[str]:
    f = DESIGN / "active.txt"
    if not f.is_file():
        return []
    return [ln.strip() for ln in f.read_text().splitlines() if ln.strip() and not ln.startswith("#")]


def plan_of(job: str) -> dict:
    out = sh(["uv", "run", "--project", str(R2P), "python", "-m", "r2p.cli", "plan", "show",
              "--job-dir", f"jobs/{job}", "--json"], cwd=R2P, timeout=120)
    try:
        return json.loads(out)
    except ValueError:
        return {}


def queue() -> dict[int, dict]:
    out = sh([str(DSH / "bin" / "dsh-queue"), "list", "--all", "--json"])
    try:
        return {j["id"]: j for j in json.loads(out)}
    except (ValueError, KeyError, TypeError):
        return {}


STATIC = """```mermaid
flowchart LR
  subgraph HUMAN["Atom (human gates)"]
    TG["Telegram: photos, answers,<br/>Approve / Send back"]
    VW["3D viewer: joints, explode,<br/>comments, approve"]
  end
  subgraph HOST["Host (ciara)"]
    BOT["dsh-bot<br/>/design, /v1/design/ask|gate"]
    PUMP["dsh-design pump<br/>(timer, every 2 min)"]
    PLAN[("plan.md<br/>tasks, deps, gates<br/>(r2p plan)")]
    JOB[("job folder<br/>refs, spec.md, cameras.json,<br/>build/*.blend, interface.json")]
    Q["dsh queue + worker<br/>(one run at a time)"]
    ENG["LLM engine<br/>(q4 kept loaded)"]
    JUDGE["host checks<br/>G0 modular/spec, G1 mesh,<br/>G2 fit/mate/joints, G3 features"]
  end
  subgraph DSH["dsh-staging (no network, read-only repo)"]
    LEAD["Lead session<br/>decompose, contracts,<br/>review, spec, verify"]
    W["Worker sessions<br/>study / model / fix tasks"]
    DROP["plan-out/*.yaml drops<br/>add, done, split, ask, gate, note, phase"]
  end
  subgraph BL["Blender (Landlock: writes only ~/dsh-work)"]
    GW["Blender Gateway<br/>(20 GB cap)"]
    GUI["GUI Blender<br/>blender_py, blender_see"]
    HL["headless jobs<br/>blender_run"]
    TOOLS["tools: refmatch (camera overlays),<br/>tooth_row / build_cad (build123d),<br/>blend_export, blender_part_check"]
  end
  TG <--> BOT
  VW -->|comments, verdicts| PLAN
  BOT -->|answers, gate verdicts| PLAN
  PUMP -->|reads ready tasks| PLAN
  PUMP -->|asks, gates| BOT
  PUMP -->|queues lead turn or pulled task| Q
  Q --> LEAD
  Q --> W
  LEAD & W -->|LLM turns| ENG
  LEAD & W -->|tools| GW
  GW --> GUI
  GW --> HL
  HL --> TOOLS
  LEAD & W --> DROP
  DROP -->|ingest after the run| PUMP
  W -->|outputs copied after the run| JOB
  JOB --> JUDGE
  JUDGE -->|reports, contact sheet| TG
  JOB --> VW
```

```mermaid
flowchart LR
  A["Align<br/>refs sorted, blockout, matched cameras,<br/>params tuned by overlay, connection table"] -->|spec gate: Atom| P["Plan<br/>~4 top-level tasks,<br/>contract + check each"]
  P --> I["Implement<br/>workers pull tasks; split when too big;<br/>one .blend per part"]
  I -->|part gate: Atom, per part| I
  I --> V["Verify<br/>lead runs the full judge,<br/>opens fix tasks or done"]
  V -->|fixes| I
  V --> D["Done"]
```"""


def live_section(jobs: list[str]) -> str:
    q = queue()
    now = datetime.now(UTC).strftime("%Y-%m-%d %H:%M UTC")
    lines = [f"## Live state ({now})", "",
             "| Piece | State |", "|---|---|",
             f"| Engine | {engine_model()} |",
             f"| Blender Gateway | {gateway()} |",
             f"| Queue worker | {unit_state('dsh-queue-worker')} |",
             f"| Pump timer | {unit_state('dsh-design-pump.timer')} |",
             f"| Telegram bot | {unit_state('dsh-bot')} |", ""]
    if not jobs:
        return "\n".join(lines + ["No active design jobs (`~/dsh-work/design/active.txt` is empty)."])
    for job in jobs:
        plan = plan_of(job)
        head, tasks = plan.get("header", {}), plan.get("tasks", [])
        by_status = collections.Counter(t.get("status") for t in tasks)
        by_kind = collections.Counter(t.get("kind") for t in tasks)
        depth = max((t["id"].count(".") + 1 for t in tasks), default=0)
        book = {}
        pf = DESIGN / job / "pump.json"
        if pf.is_file():
            try:
                book = json.loads(pf.read_text())
            except ValueError:
                book = {}
        runs = book.get("runs", [])
        live = [r for r in runs if q.get(r.get("queue_id"), {}).get("state") in ("queued", "running")]
        lines += [f"### Job `{job}`", "",
                  f"- **Phase:** {head.get('phase', '?')}. **Lead:** {head.get('lead', '?')}. "
                  f"**Gates:** {', '.join(head.get('gates') or [])}.",
                  f"- **Tasks:** {len(tasks)} (depth {depth}): "
                  + ", ".join(f"{k} {v}" for k, v in sorted(by_status.items())) + ". Kinds: "
                  + ", ".join(f"{k} {v}" for k, v in sorted(by_kind.items())) + ".",
                  f"- **Runs so far:** {len(runs)} "
                  f"({sum(1 for r in runs if r.get('role') == 'lead')} lead, "
                  f"{sum(1 for r in runs if r.get('role') == 'task')} worker). "
                  + (f"**Now:** {', '.join(str(r.get('role')) + (' ' + r['task'] if r.get('task') else ' turn') for r in live)}."
                     if live else "**Now:** nothing queued or running."), ""]
        waiting = [t for t in tasks if t.get("status") == "needs_human"]
        lines += ["```mermaid", "flowchart TD"]
        for t in sorted(tasks, key=lambda t: [int(x) if x.isdigit() else x for x in t["id"][1:].split(".")]):
            tid = t["id"].replace(".", "_")
            title = (t.get("title") or "").replace('"', "'")[:48]
            lines.append(f'  {tid}["{t["id"]} {t.get("kind")}<br/>{title}"]:::{t.get("status")}')
            if t.get("parent"):
                lines.append(f'  {t["parent"].replace(".", "_")} --> {tid}')
            for d in t.get("deps") or []:
                lines.append(f'  {d.replace(".", "_")} -.->|dep| {tid}')
        lines += ["  classDef done fill:#cfe8cf,stroke:#3a7a3a", "  classDef open fill:#eef,stroke:#557",
                  "  classDef claimed fill:#ffe9b3,stroke:#a77b00", "  classDef blocked fill:#eee,stroke:#888",
                  "  classDef needs_human fill:#ffd1d1,stroke:#b33", "  classDef failed fill:#f4b0b0,stroke:#900",
                  "```", ""]
        if waiting:
            lines += [f"Waiting on Atom: {', '.join(t['id'] + ' (' + str(t.get('gate') or 'question') + ')' for t in waiting)}.", ""]
    return "\n".join(lines)


def main() -> None:
    ap = argparse.ArgumentParser(prog="system_diagram")
    ap.add_argument("--out", help="write the Markdown here (e.g. docs/agent-system.md); default stdout")
    ap.add_argument("--static", action="store_true", help="architecture only, no live state (for committing)")
    a = ap.parse_args()
    doc = ["# Design-agent system: dsh + Blender", "",
           "Generated by the `agent-system-diagram` skill (`.claude/skills/agent-system-diagram/`). The process is "
           "in `pipelines/ref-to-print/docs/design-process.md`; the Align method in `docs/align-recipe.md`.", "",
           "## Architecture", "", STATIC, ""]
    if not a.static:
        doc.append(live_section(active_jobs()))
    text = "\n".join(doc) + "\n"
    if a.out:
        Path(a.out).write_text(text)
        print(f"wrote {a.out}")
    else:
        print(text)


if __name__ == "__main__":
    main()
