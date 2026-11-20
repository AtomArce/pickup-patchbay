"""spec.md gate check: `python -m r2p.speccheck --job-dir DIR`.

Exit 0 when spec.md has a connection table covering every mate of the brief, each with an
allowed method and numbers, and an "Assembly order" section with a numbered step.
Exit 1 with named failures otherwise; exit 2 on bad input (no job dir, unreadable brief).
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path

METHODS = {"glue_seat", "pin", "notch_key"}  # "fixed" (a hinge-free rigid joint) is not allowed


def sections(text: str) -> list[tuple[int, str, list[str]]]:
    """(level, heading, body lines) for each Markdown heading."""
    out: list[tuple[int, str, list[str]]] = []
    for line in text.splitlines():
        m = re.match(r"^(#{1,6})\s+(.*?)\s*#*\s*$", line)
        if m:
            out.append((len(m.group(1)), m.group(2), []))
        elif out:
            out[-1][2].append(line)
    return out


def section_body(text: str, word: str) -> list[str] | None:
    """Body of the first heading containing `word`, including its sub-headings' text."""
    secs = sections(text)
    for i, (lvl, head, body) in enumerate(secs):
        if word in head.lower():
            lines = list(body)
            for lvl2, head2, body2 in secs[i + 1:]:
                if lvl2 <= lvl:
                    break
                lines += ["#" * lvl2 + " " + head2] + body2
            return lines
    return None


def cells(line: str) -> list[str]:
    return [c.strip() for c in line.strip().strip("|").split("|")]


def parse_table(lines: list[str]) -> tuple[list[str], list[list[str]]] | None:
    rows = [cells(ln) for ln in lines if ln.strip().startswith("|")]
    rows = [r for r in rows if not all(re.fullmatch(r":?-{2,}:?", c) or not c for c in r)]
    return (rows[0], rows[1:]) if rows else None


def clean(cell: str) -> str:
    return re.sub(r"[`*_ ]", "", cell).lower() if cell else ""


def brief_mates(brief: dict) -> list[str]:
    names = [m["name"] for m in brief.get("motion") or [] if "name" in m]
    names += [j["mate"] for j in brief.get("joints") or [] if "mate" in j]
    return list(dict.fromkeys(names))


def check(job_dir: Path) -> list[str]:
    """Named failures; empty when the spec passes. Raises ValueError on bad input."""
    if not job_dir.is_dir():
        raise ValueError(f"{job_dir} is not a folder")
    try:
        brief = json.loads((job_dir / "brief.json").read_text())
        assert isinstance(brief, dict)
    except (OSError, ValueError, AssertionError) as e:
        raise ValueError(f"cannot read brief.json in {job_dir}: {e}") from e
    spec = job_dir / "spec.md"
    if not spec.is_file():
        return ["spec.md: file is missing"]
    text = spec.read_text()
    fails: list[str] = []

    body = section_body(text, "connection")
    table = parse_table(body) if body is not None else None
    if body is None:
        fails.append("connection_table: no heading containing 'Connection'")
    elif table is None:
        fails.append("connection_table: no Markdown table under the Connection heading")
    else:
        head = [clean(h) for h in table[0]]
        col = {k: next((i for i, h in enumerate(head) if k in h), None) for k in ("mate", "method", "number")}
        missing = [k for k, v in col.items() if v is None]
        if missing:
            fails.append("connection_table: missing column(s) " + ", ".join(
                {"number": "numbers"}.get(k, k) for k in missing))
        else:
            rows = table[1]
            for mate in brief_mates(brief):
                row = next((r for r in rows if len(r) > max(col.values())
                            and re.search(rf"(?<![a-z0-9]){re.escape(mate.lower())}(?![a-z0-9])", clean_keep(r[col["mate"]]))), None)
                if row is None:
                    fails.append(f"mate {mate}: no row in the connection table")
                    continue
                method = clean_keep(row[col["method"]]).strip()
                if method not in METHODS:
                    fails.append(f"mate {mate}: method '{row[col['method']]}' is not one of "
                                 + ", ".join(sorted(METHODS)))
                if not re.search(r"\d", row[col["number"]]):
                    fails.append(f"mate {mate}: no numbers in the numbers column")

    steps = section_body(text, "assembly order")
    if steps is None:
        fails.append("assembly_order: no heading containing 'Assembly order'")
    elif not any(re.match(r"^\s*\d+[.)]\s+\S", ln) for ln in steps):
        fails.append("assembly_order: no numbered step (1. ...)")
    return fails


def clean_keep(cell: str) -> str:
    """Cell text lowercased with Markdown marks removed but underscores kept (mate names use them)."""
    return re.sub(r"[`*]", "", cell).lower()


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(prog="r2p.speccheck", description="Check spec.md of a design job.")
    p.add_argument("--job-dir", required=True, type=Path)
    a = p.parse_args(argv)
    try:
        fails = check(a.job_dir)
    except ValueError as e:
        print(f"bad input: {e}", file=sys.stderr)
        return 2
    for f in fails:
        print(f"FAIL {f}")
    print("speccheck: " + ("FAILED" if fails else "PASSED"))
    return 1 if fails else 0


if __name__ == "__main__":
    sys.exit(main())
