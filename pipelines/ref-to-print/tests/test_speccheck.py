"""Tests for r2p.speccheck."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from r2p import speccheck

BRIEF = {"motion": [{"name": "head_body", "type": "link", "parts": ["head", "body"]}],
         "joints": [{"mate": "ear_head", "method": "glue_seat", "why": "x"}]}
GOOD = """# Spec
## Connection design
| Mate | Method | Numbers |
|---|---|---|
| `head_body` | pin | pin_d 3.0, clearance 0.3 |
| ear_head | glue_seat | depth 1.0, gap 0.15 |

## Assembly order
1. Glue ears to the head.
2. Pin the head to the body.
"""


def job(tmp_path: Path, spec: str | None, brief: dict | None = BRIEF) -> Path:
    if brief is not None:
        (tmp_path / "brief.json").write_text(json.dumps(brief))
    if spec is not None:
        (tmp_path / "spec.md").write_text(spec)
    return tmp_path


def test_pass(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    assert speccheck.main(["--job-dir", str(job(tmp_path, GOOD))]) == 0
    assert "PASSED" in capsys.readouterr().out


def test_missing_spec(tmp_path: Path) -> None:
    assert speccheck.check(job(tmp_path, None)) == ["spec.md: file is missing"]
    assert speccheck.main(["--job-dir", str(tmp_path)]) == 1


@pytest.mark.parametrize("spec,needle", [
    (GOOD.replace("## Connection design", "## Joints"), "no heading containing 'Connection'"),
    (GOOD.split("| Mate")[0] + "\n## Assembly order\n1. x\n", "no Markdown table"),
    (GOOD.replace("| Numbers", "| Notes"), "missing column(s) numbers"),
    (GOOD.replace("| Method", "| How"), "missing column(s) method"),
    (GOOD.replace("| `head_body` | pin |", "| `neck` | pin |"), "mate head_body: no row"),
    (GOOD.replace("| pin |", "| fixed |"), "mate head_body: method 'fixed'"),
    (GOOD.replace("| pin |", "| hinge |"), "mate head_body: method 'hinge'"),
    (GOOD.replace("pin_d 3.0, clearance 0.3", "snug"), "mate head_body: no numbers"),
    (GOOD.replace("## Assembly order", "## Notes"), "no heading containing 'Assembly order'"),
    (GOOD.replace("1. Glue", "- Glue").replace("2. Pin", "- Pin"), "no numbered step"),
])
def test_failures(tmp_path: Path, spec: str, needle: str, capsys: pytest.CaptureFixture[str]) -> None:
    fails = speccheck.check(job(tmp_path, spec))
    assert any(needle in f for f in fails), fails
    assert speccheck.main(["--job-dir", str(tmp_path)]) == 1
    assert "FAIL" in capsys.readouterr().out


def test_table_in_other_section_does_not_count(tmp_path: Path) -> None:
    spec = "## Connection\ntext only\n\n## Parts\n" + GOOD.split("## Connection design\n")[1]
    assert any("no Markdown table" in f for f in speccheck.check(job(tmp_path, spec)))


def test_bad_input(tmp_path: Path) -> None:
    assert speccheck.main(["--job-dir", str(tmp_path / "nope")]) == 2
    assert speccheck.main(["--job-dir", str(job(tmp_path, GOOD, brief=None))]) == 2
    (tmp_path / "brief.json").write_text("{bad")
    assert speccheck.main(["--job-dir", str(tmp_path)]) == 2
