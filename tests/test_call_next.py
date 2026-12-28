"""Run next (a queued campaign moved to the front) and call time (an attempt under way ended and graded as it stands).
No Docker and no campaign process: the cube is held, so nothing starts, and the runner's watcher is given a fake context."""

import json
import os
import threading
import time
from types import SimpleNamespace

import pytest

pytest.importorskip("fastapi")
from fastapi.testclient import TestClient  # noqa: E402

from hypercube import cli, metrics, pausing, runner  # noqa: E402
from hypercube.control import campaigns as camp  # noqa: E402
from hypercube.control.auth import Auth  # noqa: E402
from hypercube.control.server import create_app  # noqa: E402
from hypercube.control.store import Store  # noqa: E402

CFG = {"label": "fake", "tasks": ["calc-web"], "repeat": 1, "agent": {"adapter": "noop"}}


@pytest.fixture
def held(tmp_path, monkeypatch):
    runs = tmp_path / "runs"
    runs.mkdir()
    store = Store(runs, names_path=tmp_path / "names.json")
    monkeypatch.setattr(store, "task_ids", lambda: ["calc-web", "nginx-proxy"])
    c = camp.Campaigns(store, cwd=tmp_path)
    c.ready = lambda: True
    c.pause()    # held: campaigns stay queued
    return c, runs


def queue_of(c):
    return {v["id"]: v["queue"] for v in c.list()}


def test_next_moves_a_queued_campaign_to_the_front_and_numbers_the_queue(held):
    c, runs = held
    a, b, d = (c.create(CFG)["id"] for _ in range(3))
    assert queue_of(c) == {a: 1, b: 2, d: 3}
    v = c.next(d)
    assert v["queue"] == 1 and queue_of(c) == {d: 1, a: 2, b: 3} and c.get(d)["queue"] == 1
    assert c._load(d)["bumped"] == pytest.approx(time.time(), abs=5)
    c.next(b)                                    # the latest bump goes first
    assert queue_of(c) == {b: 1, d: 2, a: 3}
    order = [x["id"] for x in c._queue_order([c._load(i) for i in c._ids()])]
    assert order == [b, d, a]
    c.stop(d)                                    # not queued any more: no place, and the rest close up
    assert c.get(d)["queue"] is None and queue_of(c) == {b: 1, d: None, a: 2}


def test_next_refuses_what_is_not_queued_and_a_paused_campaign_still_goes_first(held):
    c, runs = held
    a = c.create(CFG)["id"]
    b = c.create(CFG)["id"]
    c.stop(a)
    with pytest.raises(camp.Refused, match="stopped"):
        c.next(a)
    with pytest.raises(KeyError):
        c.next("c-20270101-000000-abcd")
    p = c._load(b)
    p.update(status="paused", paused_at=time.time(), pause_reason="paused")
    c._save(p)
    n = c.create(CFG)["id"]
    c.next(n)
    assert queue_of(c)[n] == 1 and c.get(b)["queue"] is None   # queue counts queued campaigns only
    # tick's order: the paused one resumes first whatever was bumped
    cs = [c._load(i) for i in c._ids()]
    waiting = sorted((x for x in cs if x["status"] == "paused"), key=lambda x: x["created"]) + c._queue_order(cs)
    assert [x["id"] for x in waiting] == [b, n]


def test_an_experiments_arms_move_and_share_a_place(held):
    c, runs = held
    first = c.create(CFG)["id"]
    ids = c.create_arms("e-1", {"a": {**CFG, "label": "x"}, "b": {**CFG, "label": "y"}})
    third = c.create(CFG)["id"]
    assert queue_of(c) == {first: 1, ids["a"]: 2, ids["b"]: 2, third: 3}
    c.next(ids["b"])
    assert queue_of(c) == {first: 2, ids["a"]: 1, ids["b"]: 1, third: 3}


@pytest.fixture
def api(tmp_path, monkeypatch):
    runs = tmp_path / "runs"
    runs.mkdir()
    cl = TestClient(create_app(runs, auth=Auth(tmp_path / "control.json", open=True), presets_path=tmp_path / "p.json"))
    app = cl.app
    monkeypatch.setattr(app.state.store, "task_ids", lambda: ["calc-web"])
    app.state.campaigns.ready = lambda: True
    app.state.campaigns.pause()
    return cl, runs


def live_run(runs, name, phase="agent", **extra):
    d = runs / name
    d.mkdir()
    (d / "live.json").write_text(json.dumps({"run_id": name, "task": "calc-web", "label": "fake", "pid": os.getpid(), "phase": phase,
                                             "started": time.time(), "ended": None, **extra}))
    return d


def test_next_route(api):
    cl, runs = api
    c = cl.app.state.campaigns
    a, b = c.create(CFG)["id"], c.create(CFG)["id"]
    r = cl.post(f"/api/campaigns/{b}/next")
    assert r.status_code == 200 and r.json()["id"] == b and r.json()["queue"] == 1
    assert {x["id"]: x["queue"] for x in cl.get("/api/campaigns").json()} == {a: 2, b: 1}
    cl.post(f"/api/campaigns/{a}/stop")
    r = cl.post(f"/api/campaigns/{a}/next")
    assert r.status_code == 409 and "stopped" in r.json()["detail"] and r.json()["error"] == r.json()["detail"]
    assert cl.post("/api/campaigns/c-20270101-000000-abcd/next").status_code == 404


def test_call_route_writes_the_file_only_for_a_live_run_in_its_agent_phase(api):
    cl, runs = api
    d = live_run(runs, "calc-web-live-1")
    r = cl.post("/api/runs/calc-web-live-1/call")
    assert r.status_code == 200 and r.json() == {"run_id": "calc-web-live-1", "called": True}
    assert (d / "call-time").is_file() and not (d / "call-time.tmp").exists()
    again = cl.post("/api/runs/calc-web-live-1/call")
    assert again.status_code == 409 and "already" in again.json()["detail"]
    for name, phase in (("calc-web-build-1", "build"), ("calc-web-grade-1", "grade")):
        live_run(runs, name, phase)
        r = cl.post(f"/api/runs/{name}/call")
        assert r.status_code == 409 and "agent" in r.json()["detail"] and not (runs / name / "call-time").exists()
    done = live_run(runs, "calc-web-done-1", ended=time.time())
    assert cl.post("/api/runs/calc-web-done-1/call").status_code == 409 and not (done / "call-time").exists()
    dead = live_run(runs, "calc-web-dead-1", pid=2 ** 22 + 12345)
    assert cl.post("/api/runs/calc-web-dead-1/call").status_code == 409 and not (dead / "call-time").exists()
    assert cl.post("/api/runs/nope/call").status_code == 404
    assert cl.post("/api/runs/..%2Fescape/call").status_code in (404, 405)


def test_the_run_summary_carries_called(api):
    cl, runs = api
    d = live_run(runs, "calc-web-live-1")
    assert cl.get("/api/runs/calc-web-live-1").json()["summary"]["called"] is False
    (d / "live.json").write_text(json.dumps({**json.loads((d / "live.json").read_text()), "called": True}))
    assert cl.get("/api/runs/calc-web-live-1").json()["summary"]["called"] is True
    info = {"at": 1.0, "agent_s": 12.5, "limit_s": 600}
    f = runs / "calc-web-fin-1"
    f.mkdir()
    (f / "manifest.json").write_text(json.dumps({"run_id": "calc-web-fin-1", "task": {"id": "calc-web"}, "agent": {"adapter": "noop"},
                                                 "called": info, "comparable": False, "result": {"passed": False, "score": 0.1}}))
    s = cl.get("/api/runs/calc-web-fin-1").json()["summary"]
    assert s["called"] == info and s["comparable"] is False
    g = runs / "calc-web-fin-2"
    g.mkdir()
    (g / "manifest.json").write_text(json.dumps({"run_id": "calc-web-fin-2", "task": {"id": "calc-web"}, "agent": {"adapter": "noop"}}))
    assert cl.get("/api/runs/calc-web-fin-2").json()["summary"]["called"] is None


class FakeCtx:
    def __init__(self):
        self.deadline = time.time() + 600
        self.sb = SimpleNamespace(deadline=self.deadline)


def test_the_watcher_moves_both_deadlines_when_the_file_appears(tmp_path):
    ctx, seen = FakeCtx(), []
    w = runner.CallWatch(tmp_path, ctx, time.time() - 30, 600, poll=0.02, on_call=seen.append)
    w.start()
    time.sleep(0.1)
    assert ctx.deadline > time.time() + 500          # nothing yet
    (tmp_path / pausing.CALL_FILE).write_text("1")
    end = time.time() + 5
    while not seen and time.time() < end:
        time.sleep(0.02)
    called = w.stop()
    assert called is seen[0] and called["limit_s"] == 600 and called["agent_s"] == pytest.approx(30, abs=3)
    assert ctx.deadline == ctx.sb.deadline == called["at"] <= time.time()
    assert not w.is_alive()


def test_the_watcher_never_fires_after_the_agent_phase_ends(tmp_path):
    ctx = FakeCtx()
    w = runner.CallWatch(tmp_path, ctx, time.time(), 600, poll=0.02)
    w.start()
    assert w.stop() is None and not w.is_alive()
    (tmp_path / pausing.CALL_FILE).write_text("1")
    w.fire()                                          # even a late direct firing is refused once stopped
    time.sleep(0.1)
    assert w.called is None and ctx.deadline > time.time() + 500 and ctx.sb.deadline == ctx.deadline
    assert threading.active_count() < 50


def test_a_called_attempt_that_failed_is_classed_called_and_a_pass_stays_a_pass(tmp_path):
    def run(passed, **man):
        d = tmp_path / f"r{len(list(tmp_path.iterdir()))}"
        d.mkdir()
        t0 = 1000.0
        trace = [{"ts": t0, "source": "harness", "kind": "agent.start", "data": {}},
                 {"ts": t0 + 2, "source": "agent", "kind": "exec.end", "data": {"cmd": "ls", "exit_code": 0, "duration": 1}},
                 {"ts": t0 + 20, "source": "harness", "kind": "agent.end", "data": {}}]
        (d / "trace.jsonl").write_text("".join(json.dumps(e) + "\n" for e in trace))
        (d / "manifest.json").write_text(json.dumps({"run_id": "r", "task": {"id": "t"}, "agent": {"adapter": "command"},
                                                     "limits": {"timeout_minutes": 10, "max_commands": 100},
                                                     "agent_result": {"status": "timeout"}, **man}))
        (d / "grades.json").write_text(json.dumps({"passed": passed, "score": 1.0 if passed else 0.0, "checks": []}))
        return metrics.compute(d)["outcome"]
    called = {"at": 1.0, "agent_s": 20, "limit_s": 600}
    o = run(False, called=called, comparable=False)
    assert o["failure_class"] == "called" and o["called"] == called and o["comparable"] is False
    plain = run(False)
    assert plain["failure_class"] == "timeout" and plain["called"] is None
    assert run(True, called=called, comparable=False)["failure_class"] == "pass"
    assert run(False, called=called, harness_error="boom")["failure_class"] == "infra"


def test_the_cli_call_writes_the_file_or_says_why_not(tmp_path, capsys):
    d = live_run_dir = tmp_path / "calc-web-live-1"
    d.mkdir()
    (d / "live.json").write_text(json.dumps({"pid": os.getpid(), "phase": "agent", "ended": None}))
    cli.main(["call", "calc-web-live-1", "--runs", str(tmp_path)])
    out = capsys.readouterr().out
    assert (d / "call-time").is_file() and "graded" in out and "called" in out
    with pytest.raises(SystemExit) as e:
        cli.main(["call", "calc-web-live-1", "--runs", str(tmp_path)])
    assert "already" in str(e.value)
    (tmp_path / "calc-web-build-1").mkdir()
    (tmp_path / "calc-web-build-1" / "live.json").write_text(json.dumps({"pid": os.getpid(), "phase": "build"}))
    with pytest.raises(SystemExit) as e:
        cli.main(["call", "calc-web-build-1", "--runs", str(tmp_path)])
    assert "agent works" in str(e.value) and not (tmp_path / "calc-web-build-1" / "call-time").exists()
    with pytest.raises(SystemExit):
        cli.main(["call", "../x", "--runs", str(tmp_path)])


def test_the_run_stream_says_when_time_was_called():
    """The attempt's own page learns it from the stream: the harness's trace event becomes one `called` event, timed
    from the moment the agent started."""
    from hypercube.control.live import Normalizer

    n = Normalizer(limits={"timeout_minutes": 20})
    n.trace({"kind": "agent.start", "source": "harness", "ts": 100.0, "data": {}})
    out = n.trace({"kind": "time.called", "source": "harness", "ts": 361.5, "data": {"at": 361.5, "agent_s": 261.5, "limit_s": 1200}})
    assert out == [{"type": "called", "ts": 361.5, "t": 261.5, "limit_s": 1200}]
    assert n.trace({"kind": "time.called", "source": "agent", "ts": 362.0, "data": {}}) != out      # only the harness can say so
