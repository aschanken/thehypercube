"""Holding the cube and picking campaigns up again, with a stand-in for `hypercube run` (no Docker)."""

import json
import os
import signal
import sys
import time
from pathlib import Path

import pytest

pytest.importorskip("fastapi")
from fastapi.testclient import TestClient  # noqa: E402

from hypercube import pausing  # noqa: E402
from hypercube.control import campaigns as camp  # noqa: E402
from hypercube.control.auth import Auth  # noqa: E402
from hypercube.control.server import create_app  # noqa: E402
from hypercube.control.store import Store  # noqa: E402

# Called as `<this> -m hypercube.cli run TASKS... --repeat N --campaign ID [--resume]`: runs each attempt for
# HC_FAKE_SECONDS, writing the same live.json and manifest.json a real run does, and winds down on SIGTERM.
FAKE = r'''
import json, os, signal, sys, time
from pathlib import Path
sys.path.insert(0, os.environ["HC_REPO"])
from hypercube import pausing
args = sys.argv[sys.argv.index("run") + 1:]
tasks = []
while args and not args[0].startswith("--"):
    tasks.append(args.pop(0))
opt = lambda k: args[args.index(k) + 1] if k in args else None
cid, repeat, runs = opt("--campaign"), int(opt("--repeat") or 1), Path(os.environ["HC_RUNS_DIR"])
if os.environ.get("HC_FAKE_CRASH"):
    sys.exit(3)
jobs = pausing.remaining(tasks, repeat, pausing.graded(runs, cid) if "--resume" in args else {})
stop = []
signal.signal(signal.SIGTERM, lambda *_: stop.append(pausing.pause_asked(runs, cid)))
for task, (i, n) in jobs:
    if stop or pausing.pause_asked(runs, cid):
        break
    rid = f"{task}-fake-{time.time_ns()}"
    d = runs / rid
    d.mkdir(parents=True)
    (d / "live.json").write_text(json.dumps({"run_id": rid, "task": task, "label": "fake", "campaign": cid, "pid": os.getpid(),
                                             "phase": "agent", "started": time.time(), "ended": None}))
    t = time.time()
    while time.time() - t < float(os.environ.get("HC_FAKE_SECONDS", "0.6")) and not stop:
        time.sleep(0.02)
    man = {"run_id": rid, "label": "fake", "campaign": cid, "task": {"id": task, "title": "T"}, "agent": {"adapter": "noop"},
           "started": "2027-01-15T08:00:00+00:00", "ended": "2027-01-15T08:01:00+00:00",
           "repeat": {"index": i, "of": n}, "result": {"passed": True, "score": 1.0}}
    if stop:
        man.update(stopped="stopped while the agent was working", result={"passed": False, "score": 0.0},
                   **({"paused": True} if stop[0] else {}))
    (d / "manifest.json").write_text(json.dumps(man))
    live = json.loads((d / "live.json").read_text())
    (d / "live.json").write_text(json.dumps({**live, "phase": "done", "ended": time.time()}))
'''


@pytest.fixture
def cube(tmp_path, monkeypatch):
    runs = tmp_path / "runs"
    runs.mkdir()
    fake = tmp_path / "fake-python"
    fake.write_text(f"#!{sys.executable}\n" + FAKE)
    fake.chmod(0o755)
    monkeypatch.setenv("HC_REPO", str(Path(__file__).resolve().parent.parent))
    monkeypatch.setenv("HC_FAKE_SECONDS", "0.6")

    def make():
        store = Store(runs, names_path=tmp_path / "names.json")
        monkeypatch.setattr(store, "task_ids", lambda: ["calc-web", "nginx-proxy"])
        c = camp.Campaigns(store, python=str(fake), cwd=tmp_path)
        c.ready = lambda: True
        return c
    return make, runs


def launch(c, repeat=3, tasks=("calc-web",)):
    return c.create({"label": "fake", "tasks": list(tasks), "repeat": repeat, "agent": {"adapter": "noop"}})["id"]


def until(c, cid, pred, timeout=20.0):
    end = time.time() + timeout
    while time.time() < end:
        v = c.get(cid)
        if pred(v):
            return v
        time.sleep(0.05)
    raise AssertionError(f"timed out; campaign is {c.get(cid)['status']}")


def graded(runs, cid):
    return sum(map(len, pausing.graded(runs, cid).values()))


def test_pause_lets_the_attempt_finish_survives_a_restart_and_resumes_where_it_was(cube):
    make, runs = cube
    c = make()
    cid = launch(c)
    until(c, cid, lambda v: v["current"])
    h = c.pause()
    assert h["held"] and not h["quiet"] and h["running"] == [cid]
    assert c.get(cid)["pausing"] == {"now": False, "asked": pytest.approx(time.time(), abs=5)}
    v = until(c, cid, lambda v: v["status"] == "paused")
    assert v["paused"]["reason"] == "paused" and graded(runs, cid) == 1     # the attempt under way finished
    assert not [r for r in v["runs"] if r["stopped"]]
    assert c.hold()["quiet"] and c.hold()["paused"] == [cid]

    c2 = make()   # the control room (or the machine) was restarted: still held, still paused
    time.sleep(0.2)
    assert c2.get(cid)["status"] == "paused" and c2.hold()["held"]
    c2.resume()
    v = until(c2, cid, lambda v: v["status"] == "done")
    assert graded(runs, cid) == 3 and v["resumes"] == 1 and v["progress"]["done"] == 3
    assert sorted(i for s in pausing.graded(runs, cid).values() for i in s) == [1, 2, 3]
    assert not c2.hold()["held"]


def test_pause_now_cuts_the_attempt_off_and_runs_it_again_on_resume(cube):
    make, runs = cube
    os.environ["HC_FAKE_SECONDS"] = "5"
    c = make()
    cid = launch(c, repeat=2)
    until(c, cid, lambda v: v["current"])
    c.pause(now=True)
    v = until(c, cid, lambda v: v["status"] == "paused")
    cut = [r for r in v["runs"] if r["stopped"]]
    assert len(cut) == 1 and cut[0]["paused"] and graded(runs, cid) == 0 and v["progress"]["done"] == 0
    os.environ["HC_FAKE_SECONDS"] = "0.2"
    c.resume()
    v = until(c, cid, lambda v: v["status"] == "done")
    assert graded(runs, cid) == 2 and v["progress"] == {"total": 2, "done": 2, "passed": 2, "failed": 0}


def test_a_campaign_whose_process_dies_is_picked_up_again_by_itself(cube):
    make, runs = cube
    os.environ["HC_FAKE_SECONDS"] = "0.4"
    c = make()
    cid = launch(c, repeat=3)
    until(c, cid, lambda v: graded(runs, cid) >= 1 and v["current"])
    os.killpg(c._load(cid)["pid"], signal.SIGKILL)   # the machine went down mid-attempt
    c._procs[cid].wait()
    v = until(c, cid, lambda v: v["status"] == "done")
    assert v["resumes"] >= 1 and graded(runs, cid) == 3


def test_a_held_cube_starts_nothing_and_waits_for_docker_after_a_reboot(cube):
    make, runs = cube
    c = make()
    c.pause()
    cid = launch(c, repeat=1)
    time.sleep(0.3)
    assert c.get(cid)["status"] == "queued" and c.hold()["queued"] == 1
    c.ready = lambda: False          # Docker is not up yet
    c.resume()
    time.sleep(0.3)
    assert c.get(cid)["status"] == "queued"
    c.ready, c._ready_seen = (lambda: True), (0.0, False)
    until(c, cid, lambda v: v["status"] == "done")


def test_a_process_that_keeps_ending_with_nothing_graded_is_given_up_on(cube, monkeypatch):
    make, runs = cube
    monkeypatch.setenv("HC_FAKE_CRASH", "1")
    c = make()
    cid = launch(c, repeat=1)
    v = until(c, cid, lambda v: v["status"] == "failed")
    assert v["resumes"] == camp.STRIKES - 1 and "without grading" in v["error"]


def test_a_paused_campaign_can_still_be_stopped(cube):
    make, runs = cube
    c = make()
    cid = launch(c, repeat=3)
    until(c, cid, lambda v: v["current"])
    c.pause()
    until(c, cid, lambda v: v["status"] == "paused")
    assert c.stop(cid)["status"] == "stopped"
    c.resume()
    time.sleep(0.3)
    assert c.get(cid)["status"] == "stopped" and not pausing.pause_file(runs, cid).exists()


def test_hold_api(tmp_path):
    runs = tmp_path / "runs"
    runs.mkdir()
    cl = TestClient(create_app(runs, auth=Auth(tmp_path / "control.json"), presets_path=tmp_path / "presets.json", ))
    cl.app.state.campaigns.ready = lambda: True
    key = cl.app.state.auth.key
    cl.post("/api/login", json={"key": key})
    assert cl.get("/api/hold").json()["held"] is False
    h = cl.post("/api/pause", json={"now": True}).json()
    assert h["held"] and h["now"] and h["quiet"]
    assert json.loads((runs / "_campaigns" / "hold.json").read_text())["now"] is True
    assert cl.post("/api/pause").json()["held"]          # a bare POST is a pause after the attempt
    assert cl.post("/api/resume").json()["held"] is False


def test_remaining_skips_graded_attempts_only(tmp_path):
    cid = "c-20270101-000000-abcd"
    for n, (task, i, stopped) in enumerate([("a", 1, False), ("a", 2, True), ("b", 1, False)]):
        d = tmp_path / f"r{n}"
        d.mkdir()
        (d / "manifest.json").write_text(json.dumps({"campaign": cid, "task": {"id": task}, "ended": "x",
                                                     "repeat": {"index": i, "of": 2}, **({"stopped": "s"} if stopped else {})}))
    done = pausing.graded(tmp_path, cid)
    assert done == {"a": {1}, "b": {1}}
    assert pausing.remaining(["a", "b"], 2, done) == [("a", (2, 2)), ("b", (2, 2))]
