"""POST /api/review: token and origin, the JSONL files, the injectable plan runner, bad job paths."""

from __future__ import annotations

import http.client
import json
import threading

import pytest

from viewer.serve import CmdResult, make_server

TOKEN = "test-token-123"


@pytest.fixture
def env(tmp_path):
    root = tmp_path / "root"
    job = root / "jobs" / "demo"
    job.mkdir(parents=True)
    (job / "parts.manifest.json").write_text("{}")
    calls: list[tuple[list[str], str]] = []
    state = {"result": CmdResult(0, "ok\n", "")}

    def runner(cmd, cwd):
        calls.append((cmd, str(cwd)))
        return state["result"]

    srv = make_server(root, 0, token=TOKEN, runner=runner)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    yield srv, job, calls, state
    srv.shutdown()
    srv.server_close()


def post(srv, body, headers=None, path="/api/review", raw=None, origin="same"):
    port = srv.server_address[1]
    conn = http.client.HTTPConnection("127.0.0.1", port, timeout=5)
    data = raw if raw is not None else json.dumps(body).encode()
    h = {"Content-Type": "application/json", "Content-Length": str(len(data)), "X-Review-Token": TOKEN}
    if origin == "same":
        h["Origin"] = f"http://127.0.0.1:{port}"
    elif origin:
        h["Origin"] = origin
    h.update(headers or {})
    h = {k: v for k, v in h.items() if v is not None}
    conn.request("POST", path, body=data, headers=h)
    resp = conn.getresponse()
    out = resp.read()
    conn.close()
    return resp.status, json.loads(out) if out.startswith(b"{") else out


def lines(path):
    return [json.loads(x) for x in path.read_text().splitlines()]


def test_comment_appends_a_line(env):
    srv, job, calls, _ = env
    status, reply = post(srv, {"job": "demo", "part": "jaw_lower", "joint": "pin_left_in_jaw", "xyz": [1, 2, 3], "text": "too tight"})
    assert status == 200 and reply == {"ok": True, "recorded": "comments"}
    post(srv, {"job": "demo", "part": "body_upper", "text": "second"})
    got = lines(job / "review" / "comments.jsonl")
    assert [g["text"] for g in got] == ["too tight", "second"]
    assert got[0]["joint"] == "pin_left_in_jaw" and got[0]["xyz"] == [1, 2, 3] and got[0]["by"] == "viewer"
    assert not (job / "review" / "approvals.jsonl").exists()
    assert calls == []


def test_token_is_required_from_header_or_query(env):
    srv, job, _, _ = env
    body = {"job": "demo", "part": "p", "text": "x"}
    assert post(srv, body, {"X-Review-Token": None})[0] == 403
    assert post(srv, body, {"X-Review-Token": "nope"})[0] == 403
    assert post(srv, body, {"X-Review-Token": ""})[0] == 403
    assert not (job / "review").exists()
    assert post(srv, body, {"X-Review-Token": None}, path=f"/api/review?t={TOKEN}")[0] == 200
    assert post(srv, body, {"X-Review-Token": None}, path="/api/review?t=wrong")[0] == 403


def test_foreign_origin_is_refused(env):
    srv, job, _, _ = env
    body = {"job": "demo", "part": "p", "text": "x"}
    assert post(srv, body, origin="http://evil.example")[0] == 403
    assert post(srv, body, origin="null")[0] == 403
    assert post(srv, body, origin=None)[0] == 200  # no Origin header: curl or a test client, token still needed
    assert len(lines(job / "review" / "comments.jsonl")) == 1


def test_verdict_with_task_runs_the_gate_through_the_runner(env):
    srv, job, calls, _ = env
    status, reply = post(srv, {"job": "demo", "part": "jaw_lower", "verdict": "revise", "task": "T7", "text": "teeth too big"})
    assert status == 200 and reply == {"ok": True, "recorded": "approvals", "plan": "ok"}
    (cmd, cwd), = calls
    assert cmd == ["uv", "run", "python", "-m", "r2p.cli", "plan", "gate", "--job-dir", str(job.resolve()), "--task", "T7",
                   "--verdict", "revise", "--comment", "teeth too big", "--by", "viewer"]
    assert cwd == str(srv.RequestHandlerClass.root)
    (line,) = lines(job / "review" / "approvals.jsonl")
    assert line["verdict"] == "revise" and line["task"] == "T7" and line["comment"] == "teeth too big" and line["by"] == "viewer"


def test_verdict_without_task_is_recorded_only(env):
    srv, job, calls, _ = env
    status, reply = post(srv, {"job": "demo", "part": "jaw_lower", "verdict": "approve"})
    assert (status, reply["plan"]) == (200, "skipped")
    assert calls == []
    assert lines(job / "review" / "approvals.jsonl")[0]["verdict"] == "approve"


def test_missing_r2p_plan_is_skipped_and_other_failures_are_reported(env):
    srv, job, calls, state = env
    state["result"] = CmdResult(2, "", "usage: cli.py [-h] {a,b}\ncli.py: error: argument command: invalid choice: 'plan'")
    status, reply = post(srv, {"job": "demo", "part": "p", "verdict": "approve", "task": "T1"})
    assert (status, reply) == (200, {"ok": True, "recorded": "approvals", "plan": "skipped"})
    state["result"] = CmdResult(1, "", "task T1 is not waiting")
    status, reply = post(srv, {"job": "demo", "part": "p", "verdict": "approve", "task": "T1"})
    assert status == 200 and reply["plan"] == "failed" and "not waiting" in reply["detail"]
    assert len(lines(job / "review" / "approvals.jsonl")) == 2


@pytest.mark.parametrize("job", ["../etc", "..", ".hidden", "a/b", "demo/../demo", "", None, 5])
def test_bad_job_path_is_rejected(env, job):
    srv, _, _, _ = env
    status, reply = post(srv, {"job": job, "part": "p", "text": "x"})
    assert status == 400 and reply["ok"] is False


def test_unknown_job_is_404_and_symlinked_job_is_refused(env, tmp_path):
    srv, _, _, _ = env
    assert post(srv, {"job": "nope", "part": "p", "text": "x"})[0] == 404
    outside = tmp_path / "outside"
    outside.mkdir()
    (srv.RequestHandlerClass.root / "jobs" / "link").symlink_to(outside)
    assert post(srv, {"job": "link", "part": "p", "text": "x"})[0] == 400
    assert not (outside / "review").exists()


def test_symlinked_review_file_is_refused(env, tmp_path):
    srv, job, _, _ = env
    (job / "review").mkdir()
    victim = tmp_path / "victim.txt"
    victim.write_text("keep\n")
    (job / "review" / "comments.jsonl").symlink_to(victim)
    assert post(srv, {"job": "demo", "part": "p", "text": "x"})[0] == 400
    assert victim.read_text() == "keep\n"


@pytest.mark.parametrize("body", [
    {"job": "demo", "part": "p"},                                  # nothing to record
    {"job": "demo", "text": "x"},                                  # no part
    {"job": "demo", "part": "p", "verdict": "maybe"},
    {"job": "demo", "part": "p", "verdict": "approve", "task": "T1; rm -rf"},
    {"job": "demo", "part": "p", "text": "x", "xyz": [1, 2]},
    {"job": "demo", "part": "p", "text": "x", "xyz": "1,2,3"},
    {"job": "demo", "part": "p", "text": 5},
    ["not", "an", "object"],
])
def test_bad_bodies_are_400(env, body):
    srv, job, calls, _ = env
    assert post(srv, body)[0] == 400
    assert calls == [] and not (job / "review").exists()


def test_not_json_and_oversize_bodies(env):
    srv, job, _, _ = env
    assert post(srv, None, raw=b"{nope")[0] == 400
    big = json.dumps({"job": "demo", "part": "p", "text": "x" * 17000}).encode()
    assert post(srv, None, raw=big)[0] == 413
    assert not (job / "review").exists()


def test_other_posts_stay_405(env):
    srv, _, _, _ = env
    assert post(srv, {}, path="/api/jobs")[0] == 405
    assert post(srv, {}, path="/api/review/x")[0] == 405


def test_run_glob_job_writes_into_the_runs_job_dir(tmp_path):
    run = tmp_path / "work" / "run1" / "pipelines" / "ref-to-print"
    jobdir = run / "jobs" / "head"
    jobdir.mkdir(parents=True)
    (jobdir / "parts.manifest.json").write_text("{}")
    root = tmp_path / "root"
    root.mkdir()
    srv = make_server(root, 0, runs_globs=(str(tmp_path / "work" / "*" / "pipelines" / "ref-to-print"),), token=TOKEN,
                      runner=lambda cmd, cwd: CmdResult(0, "", ""))
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    try:
        status, _ = post(srv, {"job": "run1--head", "part": "p", "text": "from a run"})
        assert status == 200
        assert lines(jobdir / "review" / "comments.jsonl")[0]["text"] == "from a run"
    finally:
        srv.shutdown()
        srv.server_close()
