"""Check for the dsh research card on dsh-blender-plugin (stdlib only).

    python3 -I plugin_research_check.py DOC PACKAGE_DIR

Passes when DOC has every required section, cites at least MIN_OPS plan ops, and every
backticked name that starts with a catalog family prefix (for example `sculpt_scan`) is a real op
in PACKAGE_DIR/lib/runtime/catalog/data.js. That last rule catches invented ops. Exit 0 pass,
1 fail (reasons printed), 2 bad input.
"""
import re
import sys
from pathlib import Path

SECTIONS = [
    "## Tools",
    "## Reference-image workflow",
    "## Modelling and print prep",
    "## Gates, verdicts and export",
    "## Headless vs GUI",
    "## Recipe for chain-chomp-blender",
    "## Modular build",
    "## Unknowns",
]
MIN_OPS = 12


def catalog(package: Path) -> tuple[set[str], set[str]]:
    text = (package / "lib/runtime/catalog/data.js").read_text(encoding="utf-8")
    prefixes, ops = set(), set()
    for m in re.finditer(r"prefix:\s*'([a-z0-9_]+)'.*?ops:\s*\[([^\]]*)\]", text, re.S):
        prefix = m.group(1)
        prefixes.add(prefix)
        ops.update(prefix + o for o in re.findall(r"'([a-z0-9_]+)'", m.group(2)))
    return prefixes, ops


def main(argv: list[str]) -> int:
    if len(argv) != 2:
        print(__doc__, file=sys.stderr)
        return 2
    doc_path, package = Path(argv[0]), Path(argv[1])
    if not doc_path.is_file():
        print(f"FAIL: {doc_path} does not exist")
        return 1
    try:
        prefixes, ops = catalog(package)
    except OSError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2
    if not ops:
        print("error: no ops parsed from the catalog", file=sys.stderr)
        return 2
    doc = doc_path.read_text(encoding="utf-8")
    problems = [f"missing section {s!r}" for s in SECTIONS if s not in doc]
    cited = set(re.findall(r"`([a-z0-9]+_[a-z0-9_]+)", doc))
    claimed = {c for c in cited if any(c.startswith(p) for p in prefixes)}
    invented = sorted(c for c in claimed if c not in ops)
    problems += [f"`{c}` is not an op in the catalog" for c in invented]
    real = claimed & ops
    if len(real) < MIN_OPS:
        problems.append(f"cites {len(real)} real catalog ops, needs at least {MIN_OPS}")
    print(f"catalog: {len(prefixes)} families, {len(ops)} ops; doc cites {len(real)} real, {len(invented)} invented")
    for p in problems:
        print("FAIL:", p)
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
