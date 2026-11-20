"""Tests for r2p.plan: store, rules, gates, ingest, CLI. Checks are real `true`/`false` commands."""

from __future__ import annotations

import json
import multiprocessing
import subprocess
import sys
from pathlib import Path

import pytest
import yaml

from r2p import cli, plan
from r2p.state import UserError


@pytest.fixture
def jd(tmp_path: Path) -> Path:
    d = tmp_path / "jobs" / "demo"
    d.mkdir(parents=True)
    plan.init(d, "claude", ["spec", "part"], {"max_tasks": 300, "max_depth": 10})
    return d


def task(jd: Path, tid: str) -> dict:
    return plan.load(jd).get(tid)


def mk(jd: Path, title="t", kind="model", parent=None, **kw) -> str:
    return plan.add(jd, parent, {"title": title, "kind": kind, **kw})[0]["id"]


def test_header_roundtrip_keeps_free_text(jd: Path) -> None:
    text = plan.plan_path(jd).read_text()
    text = text.replace("(free text", "Goal: a *chomp*.\n\n  indented  line é\n(free text")
    plan.plan_path(jd).write_text(text)
    pre = text[:text.index("## Header")]
    mk(jd)
    plan.set_phase(jd, "implement")
    new = plan.plan_path(jd).read_text()
    assert new.startswith(pre)
    p = plan.load(jd)
    assert p.header["phase"] == "implement" and p.header["created"].endswith("Z")
    assert p.header["budget"] == {"max_tasks": 300, "max_depth": 10}
    assert plan.parse(new).render() == new


def test_parse_contract_example() -> None:
    text = ("# Plan\nfree\n\n## Header\n```yaml\njob: x\nphase: align\ncreated: 2026-11-20T14:00:00Z\n```\n\n"
            "## Tasks\n```yaml\nid: T1\nparent: null\ntitle: A\nkind: spec\ncontract: c\ncheck: human\nowns: []\n"
            "deps: []\nstatus: open\nclaimed_by: null\ngate: null\nresult: null\nnotes: []\n```\n")
    p = plan.parse(text)
    assert p.header["created"] == "2026-11-20T14:00:00Z" and p.tasks[0]["id"] == "T1"
    assert p.preamble == "# Plan\nfree\n\n"


def test_deps_and_phase_readiness(jd: Path) -> None:
    a = mk(jd, kind="spec")
    b = mk(jd, kind="spec", deps=[a])
    m = mk(jd, kind="model")
    assert plan.next_task(jd)["id"] == a  # align: spec only
    plan.claim(jd, a, "w")
    assert plan.next_task(jd) is None  # b waits on a, m wrong phase
    plan.done(jd, a, "ok")
    assert plan.next_task(jd)["id"] == b
    plan.set_phase(jd, "implement")
    plan.done(jd, b)
    assert plan.next_task(jd)["id"] == m
    plan.set_phase(jd, "plan")
    assert plan.next_task(jd) is None
    with pytest.raises(UserError):
        plan.set_phase(jd, "bogus")


def test_natural_sort(jd: Path) -> None:
    plan.set_phase(jd, "implement")
    ids = [mk(jd) for _ in range(10)]
    for i in ids[:9]:
        plan.done(jd, i)
    assert plan.next_task(jd)["id"] == "T10"
    assert sorted(["T10", "T2", "T1.10", "T1.2"], key=plan.natural_key) == ["T1.2", "T1.10", "T2", "T10"]


def test_ids_and_depth_cap(jd: Path) -> None:
    assert (mk(jd), mk(jd)) == ("T1", "T2")
    assert mk(jd, parent="T1") == "T1.1" and mk(jd, parent="T1") == "T1.2"
    cur = "T1"
    for _ in range(9):
        cur = mk(jd, parent=cur)
    assert cur.count(".") == 9  # depth 10
    with pytest.raises(UserError, match="max_depth"):
        mk(jd, parent=cur)


def test_budget_max_tasks(tmp_path: Path) -> None:
    d = tmp_path / "j"
    plan.init(d, "claude", [], {"max_tasks": 3, "max_depth": 10})
    for _ in range(3):
        mk(d)
    with pytest.raises(UserError, match="max_tasks"):
        mk(d)
    assert len(plan.load(d).tasks) == 3


def test_add_validation(jd: Path) -> None:
    with pytest.raises(UserError):
        plan.add(jd, None, {"kind": "model"})
    with pytest.raises(UserError, match="kind"):
        plan.add(jd, None, {"title": "x", "kind": "nope"})
    with pytest.raises(UserError, match="unknown"):
        plan.add(jd, "T9", {"title": "x"})
    with pytest.raises(UserError, match="unknown"):
        plan.add(jd, None, {"title": "x", "deps": ["T9"]})


def test_done_runs_check(jd: Path) -> None:
    ok = mk(jd, check="true")
    bad = mk(jd, check="echo boom >&2; false")
    hum = mk(jd, check="human")
    assert plan.done(jd, ok, "r")["status"] == "done"
    t = plan.done(jd, bad, "r")
    assert t["status"] == "failed" and "boom" in t["result"]
    assert plan.done(jd, hum, "r")["status"] == "done"
    skip = mk(jd, check="false")
    assert plan.done(jd, skip, "r", run_check=False)["status"] == "done"
    with pytest.raises(UserError):
        plan.done(jd, ok)  # already done


def test_check_runs_in_repo_root(jd: Path) -> None:
    """Same cwd as a dsh card check in its worktree (the pickup-patchbay root)."""
    t = mk(jd, check="test -f pipelines/ref-to-print/r2p/plan.py")
    assert plan.done(jd, t)["status"] == "done"


def test_fail_and_claim(jd: Path) -> None:
    a = mk(jd)
    plan.claim(jd, a, "dsh-queue:7")
    assert task(jd, a)["claimed_by"] == "dsh-queue:7"
    with pytest.raises(UserError):
        plan.claim(jd, a, "x")
    assert plan.fail(jd, a, "broke")["status"] == "failed"


def test_split_and_auto_done(jd: Path) -> None:
    plan.set_phase(jd, "implement")
    p = mk(jd)
    with pytest.raises(UserError, match="no children"):
        plan.split(jd, p)
    k1, k2 = mk(jd, parent=p), mk(jd, parent=p)
    t = plan.split(jd, p)
    assert t["status"] == "blocked" and t["result"] == "split into T1.1..T1.2"
    assert plan.next_task(jd)["id"] == k1  # blocked parent does not block its children
    plan.done(jd, k1)
    assert task(jd, p)["status"] == "blocked"
    plan.done(jd, k2)
    assert task(jd, p)["status"] == "done"


def test_auto_done_cascades(jd: Path) -> None:
    g = mk(jd)
    p = mk(jd, parent=g)
    k = mk(jd, parent=p)
    plan.split(jd, p)
    plan.split(jd, g)
    plan.done(jd, k)
    assert task(jd, g)["status"] == "done"


def test_ask_answer(jd: Path) -> None:
    a = mk(jd, kind="question")
    plan.ask(jd, a, "which size?", ["s", "m"])
    t = task(jd, a)
    assert t["status"] == "needs_human" and t["ask"] == {"question": "which size?", "options": ["s", "m"]}
    assert plan.next_task(jd) is None
    pend = plan.pending_human(jd)
    assert pend[0]["id"] == a and pend[0]["ask"]["options"] == ["s", "m"] and pend[0]["gate_payload"] is None
    plan.answer(jd, a, "m", "telegram")
    t = task(jd, a)
    assert t["status"] == "open" and "ask" not in t and "telegram: answer: m" in t["notes"][-1]
    assert plan.next_task(jd)["id"] == a
    assert plan.pending_human(jd) == []
    with pytest.raises(UserError):
        plan.answer(jd, a, "again")


def test_gate_approve(jd: Path) -> None:
    a = mk(jd)
    plan.request_gate(jd, a, "part", "looks ok", ["x.png"], "http://v")
    p = plan.pending_human(jd)[0]
    assert p["gate"] == "part" and p["gate_payload"]["images"] == ["x.png"] and p["ask"] is None
    with pytest.raises(UserError):
        plan.answer(jd, a, "x")
    plan.gate(jd, a, "approve", None, "telegram")
    assert task(jd, a)["status"] == "done"
    line = json.loads((jd / "review" / "approvals.jsonl").read_text().splitlines()[0])
    assert line["verdict"] == "approve" and line["task"] == a and line["gate"] == "part"
    assert line["by"] == "telegram" and line["job"] == "demo" and {"ts", "part", "comment"} <= set(line)


def test_gate_revise(jd: Path) -> None:
    plan.set_phase(jd, "implement")
    a = mk(jd, title="Head", contract="a head", check="true", owns=["build/head.blend"])
    plan.request_gate(jd, a, "part", "s")
    plan.gate(jd, a, "revise", "teeth too small", "viewer")
    t = task(jd, a)
    fix = task(jd, a + ".1")
    assert t["status"] == "blocked" and fix["kind"] == "fix" and fix["status"] == "open"
    assert "teeth too small" in fix["contract"] and fix["owns"] == ["build/head.blend"]
    assert plan.next_task(jd)["id"] == fix["id"]
    lines = (jd / "review" / "approvals.jsonl").read_text().splitlines()
    assert json.loads(lines[0])["verdict"] == "revise" and json.loads(lines[0])["comment"] == "teeth too small"
    plan.done(jd, fix["id"])
    # the fix finishing never passes the gate: the task is open again and needs a new gate from Atom
    t = task(jd, a)
    assert t["status"] == "open" and "regate" not in t and "re-gate" in t["notes"][-1]
    plan.request_gate(jd, a, "part", "fixed: bigger teeth")
    plan.gate(jd, a, "approve", by="telegram")
    assert task(jd, a)["status"] == "done"


def test_gate_errors_and_nolog(jd: Path) -> None:
    a = mk(jd)
    with pytest.raises(UserError):
        plan.gate(jd, a, "approve")  # not waiting
    plan.request_gate(jd, a, "spec")
    with pytest.raises(UserError, match="comment"):
        plan.gate(jd, a, "revise")
    with pytest.raises(UserError):
        plan.gate(jd, a, "maybe")
    plan.gate(jd, a, "approve", log=False)
    assert not (jd / "review" / "approvals.jsonl").exists()
    with pytest.raises(UserError):
        plan.request_gate(jd, mk(jd), "bogus")


def test_set_lead(jd: Path) -> None:
    plan.set_lead(jd, "dsh:flash")
    assert plan.load(jd).header["lead"] == "dsh:flash"
    with pytest.raises(UserError):
        plan.set_lead(jd, "gpt")


# ---------------------------------------------------------------- ingest

def drops(wt: Path, **files: object) -> None:
    out = wt / "plan-out"
    out.mkdir(parents=True, exist_ok=True)
    for name, doc in files.items():
        (out / f"{name.replace('_', '-', 1)}.yaml").write_text(yaml.safe_dump(doc))


def test_ingest_all_verbs(jd: Path, tmp_path: Path) -> None:
    plan.set_phase(jd, "implement")
    root = mk(jd, title="root", check="true")
    q = mk(jd, parent=root)
    g = mk(jd, parent=root)
    s = mk(jd, parent=root)
    d = mk(jd, parent=root, check="true")
    wt = tmp_path / "wt"
    drops(wt, **{
        "001_add": [{"title": "a1", "kind": "model", "check": "true"}, {"title": "a2", "parent": root}],
        "002_note": {"id": q, "text": "hello"},
        "003_ask": {"id": q, "question": "why?", "options": ["a", "b"]},
        "004_gate": {"id": g, "gate": "part", "summary": "s", "images": ["i.png"], "link": "http://l"},
        "005_split": {"id": s, "children": [{"title": "c1"}, {"title": "c2"}]},
        "006_done": {"id": d, "result": "fine"},
    })
    res = plan.ingest(jd, wt, task=root)
    assert res["rejected"] == [] and res["applied"] == 6
    p = plan.load(jd)
    assert p.get("T1.5")["title"] == "a1" and p.get("T1.6")["parent"] == root
    assert "hello" in p.get(q)["notes"][0] and p.get(q)["status"] == "needs_human"
    assert p.get(g)["gate_payload"]["link"] == "http://l"
    assert p.get(s)["status"] == "blocked" and p.get(s + ".2")["title"] == "c2"
    assert p.get(d)["status"] == "done" and p.get(d)["result"] == "fine"
    assert list((wt / "plan-out").glob("*.yaml")) == []
    assert not (jd / "inbox" / "ingest-errors.json").exists()


def test_ingest_done_reruns_check_and_skips_human(jd: Path, tmp_path: Path) -> None:
    bad = mk(jd, check="false")
    hum = mk(jd, check="human")
    emp = plan.add(jd, None, {"title": "e", "check": ""})[0]["id"]
    wt = tmp_path / "wt"
    drops(wt, **{"001_done": {"id": bad, "result": "x"}, "002_done": {"id": hum, "result": "y"},
                 "003_done": {"id": emp, "result": "z"}})
    plan.ingest(jd, wt)
    assert task(jd, bad)["status"] == "failed"
    assert task(jd, hum)["status"] == "done" and task(jd, emp)["status"] == "done"


def test_ingest_rejections(jd: Path, tmp_path: Path) -> None:
    root, other = mk(jd), mk(jd)
    wt = tmp_path / "wt"
    drops(wt, **{
        "001_done": {"id": "T99", "result": "x"},               # unknown id
        "002_note": {"id": other, "text": "nope"},              # outside subtree
        "003_add": {"title": "x", "parent": other},             # outside subtree
        "004_bogus": {"id": root},                              # unknown verb
        "005_phase": {"set": "done"},                           # phase needs the lead
        "006_note": {"id": root, "text": "ok"},                 # still applies
    })
    (wt / "plan-out" / "007-note.yaml").write_text("{{ not yaml")
    res = plan.ingest(jd, wt, task=root)
    assert res["applied"] == 1 and len(res["rejected"]) == 6
    errs = json.loads((jd / "inbox" / "ingest-errors.json").read_text())
    assert [e["file"] for e in errs][:2] == ["001-done.yaml", "002-note.yaml"]
    assert "T99" in errs[0]["error"] and "outside" in errs[1]["error"]
    assert task(jd, other)["notes"] == [] and plan.load(jd).header["phase"] == "align"
    assert list((wt / "plan-out").glob("*")) == []


def test_ingest_budget_and_atomic_drop(tmp_path: Path) -> None:
    d = tmp_path / "j"
    plan.init(d, "claude", [], {"max_tasks": 3, "max_depth": 10})
    root = mk(d)
    wt = tmp_path / "wt"
    drops(wt, **{"001_add": [{"title": "a"}, {"title": "b"}, {"title": "c"}], "002_add": {"title": "d"}})
    res = plan.ingest(d, wt, task=root)
    assert res["applied"] == 1 and len(res["rejected"]) == 1  # 001 over budget leaves nothing; 002 fits
    assert len(plan.load(d).tasks) == 2


def test_ingest_lead_and_phase_drop(jd: Path, tmp_path: Path) -> None:
    mk(jd)
    b = mk(jd)
    wt = tmp_path / "wt"
    drops(wt, **{"001_note": {"id": b, "text": "n"}, "002_phase": {"set": "implement"},
                 "003_add": {"title": "top"}})
    res = plan.ingest(jd, wt)  # no --task: the lead may touch any task
    assert res["applied"] == 3
    assert plan.load(jd).header["phase"] == "implement" and task(jd, "T3")["parent"] is None
    drops(wt, **{"001_phase": {"set": "bogus"}})
    assert len(plan.ingest(jd, wt)["rejected"]) == 1


def test_ingest_unknown_run_task(jd: Path, tmp_path: Path) -> None:
    with pytest.raises(UserError):
        plan.ingest(jd, tmp_path, task="T9")


def test_ingest_no_dir(jd: Path, tmp_path: Path) -> None:
    assert plan.ingest(jd, tmp_path / "none") == {"applied": 0, "applied_files": [], "rejected": []}


# ---------------------------------------------------------------- concurrency

def _adder(args: tuple[str, int]) -> None:
    d, n = args
    for i in range(n):
        plan.add(Path(d), None, {"title": f"p{i}"})


def test_concurrent_adds(jd: Path) -> None:
    ctx = multiprocessing.get_context("fork")
    with ctx.Pool(2) as pool:
        pool.map(_adder, [(str(jd), 15), (str(jd), 15)])
    ids = [t["id"] for t in plan.load(jd).tasks]
    assert len(ids) == 30 and len(set(ids)) == 30
    assert not list(jd.glob("*.tmp"))


# ---------------------------------------------------------------- CLI

def run_cli(*argv: str) -> tuple[int, str]:
    r = subprocess.run([sys.executable, "-m", "r2p.cli", "plan", *argv], cwd=plan.ROOT,
                       capture_output=True, text=True)
    return r.returncode, r.stdout


def test_cli_flow(jd: Path, tmp_path: Path) -> None:
    j = ["--job-dir", str(jd), "--json"]
    rc, out = run_cli("add", *j, "--title", "Spec", "--kind", "spec", "--check", "true")
    assert rc == 0 and json.loads(out)[0]["id"] == "T1"
    rc, out = run_cli("next", *j)
    assert json.loads(out)["id"] == "T1"
    assert run_cli("claim", *j, "--task", "T1", "--by", "w")[0] == 0
    rc, out = run_cli("done", *j, "--task", "T1", "--result", "r")
    assert rc == 0 and json.loads(out)["status"] == "done"
    assert json.loads(run_cli("next", *j)[1]) is None
    rc, out = run_cli("show", *j)
    assert json.loads(out)["header"]["phase"] == "align" and len(json.loads(out)["tasks"]) == 1
    assert run_cli("phase", *j, "--set", "implement")[0] == 0
    run_cli("add", *j, "--title", "M")
    assert run_cli("ask", *j, "--task", "T2", "--question", "q?", "--options", "a", "b")[0] == 0
    pend = json.loads(run_cli("pending", *j)[1])
    assert pend[0]["id"] == "T2" and pend[0]["ask"]["question"] == "q?" and pend[0]["gate"] is None
    assert run_cli("answer", *j, "--task", "T2", "--text", "a", "--by", "bot")[0] == 0
    assert run_cli("request-gate", *j, "--task", "T2", "--gate", "part", "--summary", "s")[0] == 0
    assert run_cli("gate", *j, "--task", "T2", "--verdict", "revise", "--comment", "c", "--by", "viewer")[0] == 0
    assert run_cli("set-lead", *j, "--lead", "dsh:flash")[0] == 0
    assert run_cli("set-lead", *j, "--lead", "gpt")[0] == 2
    assert run_cli("fail", *j, "--task", "T2.1", "--result", "x")[0] == 0
    assert run_cli("claim", *j, "--task", "T99", "--by", "w")[0] == 2
    wt = tmp_path / "wt"
    drops(wt, **{"001_note": {"id": "T2", "text": "hi"}})
    rc, out = run_cli("ingest", *j, "--from", str(wt), "--task", "T2")
    assert rc == 0 and json.loads(out)["applied"] == 1


def test_cli_done_failing_check_exits_1(jd: Path) -> None:
    mk(jd, check="false")
    rc, out = run_cli("done", "--job-dir", str(jd), "--json", "--task", "T1")
    assert rc == 1 and json.loads(out)["status"] == "failed"


def test_main_dispatch(jd: Path) -> None:
    assert cli.main(["plan", "show", "--job-dir", str(jd)]) == 0
    assert cli.main(["plan", "claim", "--job-dir", str(jd), "--task", "T5", "--by", "x"]) == 2


def test_align_study_tasks_go_to_workers_and_spec_fixes_stay_with_the_lead(jd: Path) -> None:
    """Pilot 2026-11-20: the lead did all Align work itself and timed out; study tasks are pulled by workers."""
    spec = mk(jd, title="spec", kind="spec", check="human")
    cams = mk(jd, title="match cameras", kind="study", parent=spec, check="true")
    fix = mk(jd, title="Fix: spec", kind="fix", parent=spec, check="human")
    assert plan.next_task(jd, worker=True)["id"] == cams  # study runs in align, for a worker
    p = plan.load(jd)
    assert plan.is_lead_work(p, p.get(fix)) and not plan.is_lead_work(p, p.get(cams))
    plan.claim(jd, cams, "w")
    assert plan.next_task(jd, worker=True) is None  # the spec fix is the lead's
    assert plan.next_task(jd)["id"] in (spec, fix)
