"""The shared event stream: one loop for every client, and a quiet tick that does not walk the finished runs."""

import asyncio
import json
import os
import time

import pytest

fastapi = pytest.importorskip("fastapi")

from hypercube.control.auth import Auth  # noqa: E402
from hypercube.control.broadcast import Broadcaster  # noqa: E402
from hypercube.control.server import create_app  # noqa: E402

from test_control import T0, ev, make_run  # noqa: E402


def world(tmp_path, finished=5):
    runs = tmp_path / "runs"
    for i in range(finished):
        make_run(runs, f"done-{i}", label=f"s{i}")
    app = create_app(runs, auth=Auth(tmp_path / "c.json", open=True), presets_path=tmp_path / "p.json")
    st, camp, rep = app.state.store, app.state.campaigns, app.state.reports
    return runs, app, Broadcaster(st, camp, rep, interval=3600)   # ticks are driven by the test


def drain(client):
    out = []
    while not client.queue.empty():
        out.append(client.queue.get_nowait())
    return out


def go(coro):
    return asyncio.run(coro)


def test_two_clients_get_the_same_deltas_in_order(tmp_path):
    runs, app, b = world(tmp_path)

    async def scenario():
        (c1, h1), (c2, h2) = await b.subscribe(), await b.subscribe()
        assert h1["type"] == "hello" and h1["live"] == [] and h2["live"] == [] and h1["hold"]["held"] is False
        await b.tick()
        assert drain(c1) == [] == drain(c2)                              # quiet: nothing to say
        d = make_run(runs, "live-1", live=True)
        await b.tick()
        e1 = drain(c1)
        assert [e["type"] for e in e1] == ["run"] and e1[0]["run_id"] == "live-1" and e1[0]["live"] is True
        with open(d / "trace.jsonl", "a") as fh:
            fh.write(json.dumps(ev(30, "agent", "exec.end", cmd="pytest -q", cwd="/w", exit_code=1, duration=1.0)) + "\n")
        app.state.campaigns.pause()
        await b.tick()
        e1b = drain(c1)
        assert [e["type"] for e in e1b] == ["hold", "pulse"] and e1b[0]["held"] is True
        assert e1b[1]["run_id"] == "live-1" and e1b[1]["kind"] == "test" and e1b[1]["exit_code"] == 1
        return e1 + e1b

    seen = go(scenario())
    assert len(seen) == 3


def test_both_clients_see_identical_events(tmp_path):
    runs, app, b = world(tmp_path)

    async def scenario():
        (c1, _), (c2, _) = await b.subscribe(), await b.subscribe()
        make_run(runs, "live-1", live=True)
        await b.tick()
        app.state.campaigns.pause()
        await b.tick()
        return drain(c1), drain(c2)

    one, two = go(scenario())
    assert one == two and [e["type"] for e in one] == ["run", "hold"]


def test_a_finishing_run_is_announced_and_a_late_client_gets_a_correct_hello(tmp_path):
    runs, app, b = world(tmp_path)

    async def scenario():
        c1, _ = await b.subscribe()
        d = make_run(runs, "live-1", live=True)
        make_run(runs, "live-2", live=True)
        await b.tick()
        drain(c1)
        c2, hello = await b.subscribe()                                    # arrives late
        assert sorted(r["run_id"] for r in hello["live"]) == ["live-1", "live-2"] and hello["hold"]["held"] is False
        (d / "manifest.json").write_text(json.dumps({"run_id": "live-1", "task": {"id": "fix-failing-tests"}, "agent": {"adapter": "command"},
                                                      "started": "2027-01-15T08:00:00+00:00", "ended": "2027-01-15T08:01:00+00:00",
                                                      "result": {"passed": True, "score": 1.0}}))
        lj = json.loads((d / "live.json").read_text())
        lj["ended"] = time.time()
        (d / "live.json").write_text(json.dumps(lj))
        await b.tick()
        got = drain(c2)
        assert [e["type"] for e in got] == ["run"] and got[0]["run_id"] == "live-1" and got[0]["live"] is False
        assert drain(c1) == got
        _, again = await b.subscribe()
        assert [r["run_id"] for r in again["live"]] == ["live-2"]

    go(scenario())


def _quiet_stats(tmp_path, monkeypatch, finished):
    runs, app, b = world(tmp_path, finished=finished)

    async def scenario():
        make_run(runs, "live-1", live=True)
        await b.subscribe()
        await b.tick()
        calls = []
        real_stat, real_lstat = os.stat, os.lstat
        monkeypatch.setattr(os, "stat", lambda p, *a, **k: (calls.append(str(p)), real_stat(p, *a, **k))[1])
        monkeypatch.setattr(os, "lstat", lambda p, *a, **k: (calls.append(str(p)), real_lstat(p, *a, **k))[1])
        for _ in range(3):
            await b.tick()
        monkeypatch.undo()
        return calls

    return go(scenario())


def test_a_quiet_tick_does_not_stat_the_finished_runs(tmp_path, monkeypatch):
    few = _quiet_stats(tmp_path / "a", monkeypatch, 3)
    many = _quiet_stats(tmp_path / "b", monkeypatch, 40)
    assert not [c for c in many if "done-" in c], [c for c in many if "done-" in c][:5]
    assert len(many) == len(few)             # what a tick costs does not grow with the runs folder


def test_a_new_folder_that_becomes_a_run_a_moment_later_is_noticed(tmp_path):
    runs, app, b = world(tmp_path)

    async def scenario():
        c, _ = await b.subscribe()
        (runs / "late-1").mkdir()
        await b.tick()
        assert drain(c) == []                                                # a folder with no run in it yet
        make_run(tmp_path, "late-1", live=True)                              # built beside, then moved in file by file
        for f in (tmp_path / "late-1").iterdir():
            os.replace(f, runs / "late-1" / f.name)
        await b.tick()
        return drain(c)

    got = go(scenario())
    assert [e["type"] for e in got] == ["run"] and got[0]["run_id"] == "late-1"


def test_reports_are_announced(tmp_path):
    runs, app, b = world(tmp_path)

    async def scenario():
        c, _ = await b.subscribe()
        app.state.reports.set_status("c-20270101-000000-abcd", "judging", "queued")
        await b.tick()
        return drain(c)

    got = go(scenario())
    assert got == [{"type": "report", "key": "c-20270101-000000-abcd", "state": "judging", "note": "queued"}]


def test_no_work_without_clients_and_a_clean_stop_when_the_last_leaves(tmp_path):
    runs, app, b = world(tmp_path)

    async def scenario():
        assert b._task is None and not b.clients                              # nothing runs before anyone connects
        c1, _ = await b.subscribe()
        c2, _ = await b.subscribe()
        task = b._task
        assert task is not None and not task.done()
        b.unsubscribe(c1)
        assert b._task is task and not task.done()
        b.unsubscribe(c2)
        await asyncio.sleep(0)
        assert b._task is None and not b.clients and task.cancelled()
        c3, hello = await b.subscribe()                                       # and it starts again, from a fresh look
        assert hello["type"] == "hello" and b._task is not task
        b.unsubscribe(c3)

    go(scenario())


def test_a_client_that_falls_far_behind_is_dropped(tmp_path, monkeypatch):
    runs, app, b = world(tmp_path)
    monkeypatch.setattr("hypercube.control.broadcast.QUEUE", 1)

    async def scenario():
        slow, _ = await b.subscribe()
        make_run(runs, "live-1", live=True)
        make_run(runs, "live-2", live=True)
        await b.tick()
        assert slow.dropped and slow not in b.clients

    go(scenario())


def test_the_http_stream_sends_hello_then_stops_cleanly_on_disconnect(tmp_path):
    runs, app, _ = world(tmp_path)
    b = app.state.broadcaster

    async def scenario():
        sent, gone = [], asyncio.Event()
        scope = {"type": "http", "method": "GET", "path": "/api/stream", "raw_path": b"/api/stream", "query_string": b"", "headers": [],
                 "client": ("127.0.0.1", 1), "server": ("t", 80), "scheme": "http", "http_version": "1.1", "root_path": "", "app": app}

        async def receive():
            await gone.wait()
            return {"type": "http.disconnect"}

        async def send(m):
            sent.append(m)
            if m["type"] == "http.response.body" and b"event: hello" in m.get("body", b""):
                gone.set()

        await asyncio.wait_for(app(scope, receive, send), 10)
        return sent

    sent = go(scenario())
    assert sent[0]["status"] == 200 and any(b"event: hello" in m.get("body", b"") for m in sent[1:])
    assert not b.clients and b._task is None
