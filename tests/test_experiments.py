"""Paired A/B experiments: the paired statistics, the interleaved schedule, the record, and the queue running both
arms as one process (with a stand-in for `hypercube run`, no Docker)."""

import json
import os
import sys
import time
from pathlib import Path

import pytest

from hypercube import paired


# ---------------- the paired statistics, against hand-computed cases ----------------
def test_fewest_pairs_that_could_reach_significance():
    # two-sided exact: all n pairs disagreeing one way gives p = 2 / 2^n; 2/32 = 0.0625, 2/64 = 0.03125
    assert paired.min_pairs(0.05) == 6
    assert paired.min_pairs(0.01) == 8          # 2/128 = 0.0156, 2/256 = 0.0078


def test_pass_test_is_an_exact_mcnemar_on_the_pairs_that_disagree():
    # 6 pairs, B alone passed in all 6: p = 2 * (1/64) = 0.03125 < 0.05
    t = paired.pass_test([(False, True)] * 6)
    assert (t["n"], t["a_only"], t["b_only"], t["both"], t["neither"]) == (6, 0, 6, 0, 0)
    assert t["p"] == 2 / 64 and t["verdict"] == "signal"
    assert "0.0312" in t["basis"] and "6 pairs" in t["basis"]
    # 1 one way, 5 the other: 2 * (C(6,0) + C(6,1)) / 64 = 14/64
    t = paired.pass_test([(True, False)] + [(False, True)] * 5 + [(True, True)] * 2)
    assert t["p"] == 14 / 64 and t["verdict"] == "noise" and (t["both"], t["n"]) == (2, 8)
    # nothing disagrees: p = 1, within noise
    t = paired.pass_test([(True, True)] * 3 + [(False, False)] * 4)
    assert t["p"] == 1.0 and t["verdict"] == "noise"
    # 2 discordant pairs of 6: p = 2 * 1/4 = 0.5, and the basis says no outcome of 2 disagreeing pairs could reach 0.05
    t = paired.pass_test([(False, True)] * 2 + [(False, False)] * 4)
    assert t["p"] == 0.5 and t["verdict"] == "noise" and "Only 2 pairs disagree" in t["basis"]


def test_pass_test_declines_with_too_few_pairs():
    t = paired.pass_test([(False, True)] * 5)
    assert t["p"] is None and t["verdict"] is None
    assert "5 pairs" in t["basis"] and "0.0625" in t["basis"]           # the best p five pairs could give
    assert paired.pass_test([])["verdict"] is None


def test_bootstrap_interval_on_hand_computed_cases():
    # every difference the same: every resample's mean is that value
    b = paired.bootstrap([0.5] * 6, resamples=2000, seed=3)
    assert b["ci"] == [0.5, 0.5] and b["mean_delta"] == 0.5 and b["verdict"] == "signal"
    assert (b["seed"], b["resamples"], b["level"], b["n"]) == (3, 2000, 0.95, 6)
    # d = 0,0,0,1,1,1: a resample's mean is K/6 with K ~ Binomial(6, 1/2). P(K = 0) = 1/64 = 1.6% < 2.5% and
    # P(K <= 1) = 7/64 = 10.9%, so the 2.5th percentile is 1/6 and, by symmetry, the 97.5th is 5/6
    b = paired.bootstrap([0, 0, 0, 1, 1, 1], resamples=10000, seed=1)
    assert b["ci"] == [round(1 / 6, 4), round(5 / 6, 4)] and b["mean_delta"] == 0.5 and b["verdict"] == "signal"
    # symmetric about zero: the interval straddles it
    b = paired.bootstrap([-1, -1, -1, 1, 1, 1], resamples=10000, seed=1)
    assert b["ci"] == [round(-2 / 3, 4), round(2 / 3, 4)] and b["verdict"] == "noise"
    assert "10,000 resamples" in b["basis"] and "seed 1" in b["basis"]


def test_bootstrap_is_seeded_and_declines_with_too_few_pairs():
    d = [0.1, -0.3, 0.4, 0.9, 0.0, 0.2, -0.1]
    assert paired.bootstrap(d, seed=7) == paired.bootstrap(d, seed=7)
    b = paired.bootstrap([0.2, 0.4, 0.1], seed=1)
    assert b["ci"] is None and b["verdict"] is None and b["mean_delta"] == round(0.7 / 3, 4)
    assert "3 pairs" in b["basis"]
    assert paired.bootstrap([], seed=1)["mean_delta"] is None


def test_pairs_are_attempt_i_of_a_with_attempt_i_of_b_in_the_same_room():
    a = [{"run_id": "a1", "task": "t", "index": 1, "passed": True, "score": 1.0},
         {"run_id": "a2", "task": "t", "index": 2, "passed": False, "score": 0.2},
         {"run_id": "a3", "task": "u", "index": 1, "passed": False, "score": 0.0}]
    b = [{"run_id": "b2", "task": "t", "index": 2, "passed": True, "score": 0.9},
         {"run_id": "b1", "task": "t", "index": 1, "passed": True, "score": 0.5}]
    pairs, lone = paired.pair_up(a, b)
    assert [(p["task"], p["index"], p["a"]["run"], p["b"]["run"]) for p in pairs] == [("t", 1, "a1", "b1"), ("t", 2, "a2", "b2")]
    assert pairs[0]["score_delta"] == -0.5 and lone == {"a": ["a3"], "b": []}


def test_pairing_by_start_order_within_the_room():
    a = [{"run_id": f"a{i}", "task": "t", "index": 1, "started_ts": 10 * i, "passed": False, "score": 0} for i in (3, 1, 2)]
    b = [{"run_id": f"b{i}", "task": "t", "index": 1, "started_ts": 10 * i + 5, "passed": True, "score": 1} for i in (2, 1)]
    pairs, lone = paired.pair_up(a, b, by="start")
    assert [(p["index"], p["a"]["run"], p["b"]["run"]) for p in pairs] == [(1, "a1", "b1"), (2, "a2", "b2")]
    assert lone == {"a": ["a3"], "b": []}


def test_report_joins_pass_and_score_and_says_what_it_used():
    pairs = [{"task": "t", "index": i, "a": {"run": f"a{i}", "passed": False, "score": 0.0},
              "b": {"run": f"b{i}", "passed": True, "score": 1.0}, "score_delta": 1.0} for i in range(1, 7)]
    r = paired.report(pairs, {"a": [], "b": []}, pairing="repeat")
    assert r["n"] == 6 and r["pass"]["verdict"] == "signal" and r["score"]["verdict"] == "signal"
    assert r["score"]["n"] == 6 and r["pairing"] == "repeat" and "attempt i of A" in r["pairing_basis"]
    # a pair whose score was not recorded counts for pass/fail only
    pairs[0]["a"]["score"] = None
    pairs[0]["score_delta"] = None
    r = paired.report(pairs, {"a": [], "b": []}, pairing="repeat")
    assert r["pass"]["n"] == 6 and r["score"]["n"] == 5 and r["score"]["ci"] is None


# ---------------- the schedule ----------------
from hypercube import experiment  # noqa: E402


def test_listed_schedule_interleaves_a_and_b_within_each_room_and_attempt():
    assert experiment.schedule(["r1", "r2"], 2) == [["a", "r1", 1], ["b", "r1", 1], ["b", "r1", 2], ["a", "r1", 2],
                                                    ["a", "r2", 1], ["b", "r2", 1], ["b", "r2", 2], ["a", "r2", 2]]


def test_shuffled_schedule_is_seeded_keeps_pairs_adjacent_and_alternates_who_goes_first():
    s = experiment.schedule(["r1", "r2", "r3"], 4, "shuffled", seed=11)
    assert s == experiment.schedule(["r1", "r2", "r3"], 4, "shuffled", seed=11)
    assert s != experiment.schedule(["r1", "r2", "r3"], 4, "listed")
    assert sorted(map(tuple, s)) == sorted(map(tuple, experiment.schedule(["r1", "r2", "r3"], 4)))
    for k in range(0, len(s), 2):
        (a1, t1, i1), (a2, t2, i2) = s[k], s[k + 1]
        assert (t1, i1) == (t2, i2) and {a1, a2} == {"a", "b"}          # a pair runs back to back
        assert a1 == ("a" if i1 % 2 else "b")                           # odd attempts A first, even B first
    for t in ("r1", "r2", "r3"):
        firsts = [s[k][0] for k in range(0, len(s), 2) if s[k][1] == t]
        assert firsts.count("a") == firsts.count("b") == 2


# ---------------- the queue: both arms run by one process, interleaved ----------------
pytest.importorskip("fastapi")
from hypercube.control import campaigns as camp  # noqa: E402
from hypercube.control.experiments import Experiments  # noqa: E402
from hypercube.control.store import Store  # noqa: E402

# Started as `<this> -m hypercube.experiment ID --python <this>`: runs the real experiment process. Started as
# `<this> -m hypercube.cli run TASK ... --campaign ID --attempt I`: a stand-in for one attempt, which logs the order
# attempts ran in to runs/_order.log, writes the manifest a real run does, and winds down on SIGTERM.
FAKE = r'''
import json, os, signal, sys, time
from pathlib import Path
sys.path.insert(0, os.environ["HC_REPO"])
if sys.argv[1:3] == ["-m", "hypercube.experiment"]:
    from hypercube import experiment
    experiment.main(sys.argv[3:])
from hypercube import pausing
args = sys.argv[sys.argv.index("run") + 1:]
tasks = []
while args and not args[0].startswith("--"):
    tasks.append(args.pop(0))
opt = lambda k: args[args.index(k) + 1] if k in args else None
cid, repeat, i, runs = opt("--campaign"), int(opt("--repeat") or 1), int(opt("--attempt")), Path(os.environ["HC_RUNS_DIR"])
task = tasks[0]
stop = []
signal.signal(signal.SIGTERM, lambda *_: stop.append(pausing.pause_asked(runs, cid)))
with open(runs / "_order.log", "a") as f:
    f.write(f"{cid} {task} {i}\n")
lose = runs / "_lose-next"
rid = f"{task}-fake-{time.time_ns()}"
d = runs / rid
d.mkdir(parents=True)
man = {"run_id": rid, "label": opt("--label"), "campaign": cid, "task": {"id": task, "title": "T"},
       "agent": {"adapter": "noop"}, "started": "2027-01-15T08:00:00+00:00", "ended": "2027-01-15T08:01:00+00:00",
       "repeat": {"index": i, "of": repeat}}
if lose.exists():
    lose.unlink()
    info = {"url": "http://127.0.0.1:8091", "detail": "ConnectionRefusedError: refused"}
    (d / "manifest.json").write_text(json.dumps({**man, "stopped": "inference lost", "paused": True, "inference_lost": info,
                                                 "result": {"passed": False, "score": 0.0}}))
    pausing.note_inference(runs, cid, {**info, "cut": 1})
    sys.exit(pausing.INFERENCE_EXIT)
(d / "live.json").write_text(json.dumps({"run_id": rid, "task": task, "label": opt("--label"), "campaign": cid,
                                         "pid": os.getpid(), "phase": "agent", "started": time.time(), "ended": None}))
t = time.time()
while time.time() - t < float(os.environ.get("HC_FAKE_SECONDS", "0.2")) and not stop:
    time.sleep(0.02)
passed = "pr" in (opt("--label") or "") or i == 1
man["result"] = {"passed": passed, "score": 1.0 if passed else 0.25}
if stop:
    man.update(stopped="stopped while the agent was working", result={"passed": False, "score": 0.0},
               **({"paused": True} if stop[0] else {}))
(d / "manifest.json").write_text(json.dumps(man))
(d / "live.json").write_text(json.dumps({**json.loads((d / "live.json").read_text()), "phase": "done", "ended": time.time()}))
sys.exit(0 if passed else 1)
'''


@pytest.fixture
def lab(tmp_path, monkeypatch):
    runs = tmp_path / "runs"
    runs.mkdir()
    fake = tmp_path / "fake-python"
    fake.write_text(f"#!{sys.executable}\n" + FAKE)
    fake.chmod(0o755)
    monkeypatch.setenv("HC_REPO", str(Path(__file__).resolve().parent.parent))
    monkeypatch.setenv("HC_FAKE_SECONDS", "0.2")

    def make():
        store = Store(runs, names_path=tmp_path / "names.json")
        monkeypatch.setattr(store, "task_ids", lambda: ["calc-web", "nginx-proxy"])
        c = camp.Campaigns(store, python=str(fake), cwd=tmp_path)
        c.ready = lambda: True
        return Experiments(store, c)
    return make, runs


def arm(setup, cmd="./agent.sh {prompt_file}"):
    return {"subject": {"harness": "lad", "model": "m1", "setup": [setup]}, "agent": {"adapter": "command", "command": cmd}}


def start(x, repeat=2, tasks=("calc-web", "nginx-proxy"), **kw):
    return x.create({"notes": "does PR 218 help?", "tasks": list(tasks), "repeat": repeat,
                     "a": arm("main"), "b": arm("pr-218"), **kw})["id"]


def until(x, eid, pred, timeout=30.0):
    end = time.time() + timeout
    while time.time() < end:
        v = x.get(eid, with_report=False)
        if pred(v):
            return v
        time.sleep(0.05)
    raise AssertionError(f"timed out; experiment is {x.get(eid, with_report=False)['status']}")


def order(runs, v):
    cids = {v["arms"][a]["campaign"]: a for a in "ab"}
    return [[cids[c], t, int(i)] for c, t, i in (line.split() for line in (runs / "_order.log").read_text().splitlines())]


def test_arms_that_would_be_filed_as_one_subject_are_refused(lab):
    make, _ = lab
    x = make()
    with pytest.raises(camp.ConfigError) as e:
        x.create({"notes": "n", "tasks": ["calc-web"], "repeat": 2, "a": arm("main"), "b": arm("main")})
    assert "could not tell them apart" in e.value.errors["b.subject.setup"]
    with pytest.raises(camp.ConfigError) as e:
        x.create({"tasks": ["calc-web"], "a": arm("main"), "b": {"agent": {"adapter": "command"}}})
    assert set(e.value.errors) >= {"notes", "b.agent.command"}
    assert not (x.campaigns.dir).exists() or not list(x.campaigns.dir.glob("c-*"))


def test_an_experiment_runs_both_arms_interleaved_as_two_ordinary_campaigns(lab):
    make, runs = lab
    x = make()
    eid = start(x)
    v = until(x, eid, lambda v: v["status"] == "done")
    assert order(runs, v) == experiment.schedule(["calc-web", "nginx-proxy"], 2)
    a, b = v["arms"]["a"], v["arms"]["b"]
    assert a["label"] == "lad-m1-main" and b["label"] == "lad-m1-pr-218" and a["status"] == b["status"] == "done"
    assert a["progress"]["done"] == b["progress"]["done"] == 4 and v["progress"] == {"total": 8, "done": 8, "next": None}
    assert v["compare_route"] == f"#/archive?a={a['campaign']}&b={b['campaign']}&cmp=1"
    assert all(e["state"] == "graded" and e["run"] for e in v["schedule"])
    c = x.campaigns.get(a["campaign"])
    assert c["experiment"]["id"] == eid and c["experiment"]["arm"] == "a" and len(c["run_ids"]) == 4
    r = x.get(eid)["report"]
    assert r["available"] and r["a"]["attempts"] == 4 and r["b"]["passed"] == 4 and r["a"]["passed"] == 2
    p = r["paired"]
    assert p["n"] == 4 and p["pass"]["b_only"] == 2 and p["pass"]["verdict"] is None and p["score"]["ci"] is None
    assert "pass_rate" in r["headline"] and x.list()[0]["id"] == eid


def test_a_paused_experiment_resumes_at_the_next_unfinished_entry_of_its_schedule(lab, monkeypatch):
    make, runs = lab
    monkeypatch.setenv("HC_FAKE_SECONDS", "0.5")
    x = make()
    eid = start(x, repeat=3, tasks=("calc-web",))
    until(x, eid, lambda v: v["progress"]["done"] >= 1)
    x.campaigns.pause()
    v = until(x, eid, lambda v: v["status"] == "paused" and v["arms"]["a"]["status"] == v["arms"]["b"]["status"] == "paused")
    before = v["progress"]["done"]
    assert 1 <= before < 6 and v["progress"]["next"] == dict(zip(("arm", "task", "index"), experiment.schedule(["calc-web"], 3)[before]))
    x2 = make()          # the control room restarted while held
    x2.campaigns.resume()
    v = until(x2, eid, lambda v: v["status"] == "done")
    assert order(runs, v) == experiment.schedule(["calc-web"], 3)      # nothing ran twice, nothing out of turn
    assert v["arms"]["a"]["progress"]["done"] == 3 and x2.campaigns.get(v["arms"]["a"]["campaign"])["resumes"] == 1


def test_pause_now_cuts_the_attempt_off_and_it_runs_again_in_its_turn(lab, monkeypatch):
    make, runs = lab
    monkeypatch.setenv("HC_FAKE_SECONDS", "3")
    x = make()
    eid = start(x, repeat=1, tasks=("calc-web",))
    until(x, eid, lambda v: any(e["state"] == "running" for e in v["schedule"]))
    x.campaigns.pause(now=True)
    v = until(x, eid, lambda v: v["status"] == "paused" and "running" not in (v["arms"]["a"]["status"], v["arms"]["b"]["status"]))
    assert v["progress"]["done"] == 0
    monkeypatch.setenv("HC_FAKE_SECONDS", "0.1")
    x.campaigns.resume()
    v = until(x, eid, lambda v: v["status"] == "done")
    assert order(runs, v) == [["a", "calc-web", 1], ["a", "calc-web", 1], ["b", "calc-web", 1]]


def test_stopping_either_arm_stops_the_experiment(lab, monkeypatch):
    make, runs = lab
    monkeypatch.setenv("HC_FAKE_SECONDS", "3")
    x = make()
    eid = start(x, repeat=2, tasks=("calc-web",))
    v = until(x, eid, lambda v: any(e["state"] == "running" for e in v["schedule"]))
    x.campaigns.stop(v["arms"]["b"]["campaign"])
    v = until(x, eid, lambda v: v["status"] == "stopped" and v["arms"]["a"]["status"] == v["arms"]["b"]["status"] == "stopped")
    assert v["progress"]["done"] == 0


def test_a_lost_model_holds_both_arms_and_the_interleave_carries_on_when_it_answers(lab, monkeypatch):
    make, runs = lab
    monkeypatch.setattr(camp, "MODEL_RECHECK", 0)
    x = make()
    up = [1]
    x.campaigns.model_probe = lambda url: (bool(up), "HTTP 200" if up else "refused")
    a, b = arm("main"), arm("pr-218")
    for side in (a, b):
        side["diagnostics"] = {"model_log": "http://127.0.0.1:8091"}
    (runs / "_lose-next").touch()           # the first attempt loses its model
    up.clear()
    eid = x.create({"notes": "n", "tasks": ["calc-web"], "repeat": 2, "a": a, "b": b})["id"]
    up.append(1)                             # it answered when the experiment started
    v = until(x, eid, lambda v: v["arms"]["a"]["status"] == v["arms"]["b"]["status"] == "paused" or (up.clear() and False))
    assert v["arms"]["a"]["paused"]["reason"] == v["arms"]["b"]["paused"]["reason"] == "inference"
    assert v["progress"]["done"] == 0
    up.append(1)
    v = until(x, eid, lambda v: v["status"] == "done")
    assert order(runs, v) == [["a", "calc-web", 1]] + experiment.schedule(["calc-web"], 2)


def test_experiment_api_and_the_paired_block_of_compare(tmp_path, monkeypatch):
    from fastapi.testclient import TestClient
    from hypercube.control.auth import Auth
    from hypercube.control.server import create_app
    runs = tmp_path / "runs"
    runs.mkdir()
    fake = tmp_path / "fake-python"
    fake.write_text(f"#!{sys.executable}\n" + FAKE)
    fake.chmod(0o755)
    monkeypatch.setenv("HC_REPO", str(Path(__file__).resolve().parent.parent))
    monkeypatch.setenv("HC_FAKE_SECONDS", "0.05")
    c = TestClient(create_app(runs, auth=Auth(tmp_path / "control.json", open=True), presets_path=tmp_path / "p.json"))
    c.app.state.campaigns.python, c.app.state.campaigns.ready = str(fake), (lambda: True)
    bad = c.post("/api/experiments", json={"notes": "n", "tasks": ["calc-web"], "a": arm("x"), "b": arm("x")})
    assert bad.status_code == 422 and "b.subject.setup" in bad.json()["fields"]
    x = c.post("/api/experiments", json={"notes": "does it help", "tasks": ["calc-web"], "repeat": 6,
                                         "order": "shuffled", "seed": 5, "a": arm("main"), "b": arm("pr-218")}).json()
    assert x["seed"] == 5 and x["order"] == "shuffled" and x["progress"]["total"] == 12
    end = time.time() + 60
    while c.get(f"/api/experiments/{x['id']}").json()["status"] != "done":
        assert time.time() < end
        time.sleep(0.1)
    got = c.get(f"/api/experiments/{x['id']}").json()
    a, b = got["arms"]["a"]["campaign"], got["arms"]["b"]["campaign"]
    rep = got["report"]
    # the fake passes attempt 1 of A, and every attempt of B: 5 pairs B alone passed, p = 2/32
    assert rep["paired"]["pass"]["a_only"] == 0 and rep["paired"]["pass"]["b_only"] == 5 and rep["paired"]["n"] == 6
    assert rep["paired"]["pass"]["p"] == 2 / 32 and rep["paired"]["pass"]["verdict"] == "noise"
    # d = 0 once and 0.75 five times: a resample's mean is 0.75 K / 6, K ~ Binomial(6, 5/6). P(K <= 2) = 0.6% and
    # P(K <= 3) = 6.0%, so the 2.5th percentile is K = 3 (0.375); P(K = 6) = 33%, so the 97.5th is 0.75
    assert rep["paired"]["score"]["ci"] == [0.375, 0.75] and rep["paired"]["score"]["mean_delta"] == 0.625
    assert rep["headline"] == c.get("/api/compare", params={"a": a, "b": b}).json()["headline"]   # the same code
    cmp = c.get("/api/compare", params={"a": a, "b": b}).json()
    assert cmp["paired"]["experiment"] == x["id"] and cmp["paired"]["orientation"] == "as run"
    assert cmp["paired"]["pass"] == rep["paired"]["pass"]
    sw = c.get("/api/compare", params={"a": b, "b": a}).json()["paired"]
    assert sw["orientation"] == "swapped" and sw["pass"]["a_only"] == 5 and sw["score"]["mean_delta"] == -0.625
    assert [e["id"] for e in c.get("/api/experiments").json()] == [x["id"]]
    assert c.get("/api/experiments/x-nope").status_code == 404
    from hypercube.control.experiments import render
    text = render(got)
    assert "exact McNemar" in text and "10,000 resamples" in text and "seed 1" in text and x["id"] in text


def test_ab_start_sends_both_arms_with_the_shared_terms(monkeypatch, capsys):
    from hypercube import cli
    sent = []

    def control(path, body=None, url=None):
        sent.append((path, body))
        if path == "/api/session":
            return {"base": ""}
        return {"id": "x-20270101-000000-abcd", "status": "queued", "order": "listed", "seed": None,
                "progress": {"total": 6}, "compare_route": "#/archive?a=c1&b=c2&cmp=1",
                "arms": {"a": {"name": "lad / m1 · main", "campaign": "c1"}, "b": {"name": "lad / m1 · pr", "campaign": "c2"}}}
    monkeypatch.setattr(cli, "_control", control)
    cli.main(["ab", "start", "calc-web", "--notes", "pr helps", "--harness", "lad", "--model", "m1", "--agent-cmd", "./a {prompt_file}",
              "--b-cmd", "./b {prompt_file}", "--a-setup", "main", "--b-setup", "pr", "--model-log", "http://127.0.0.1:8091"])
    path, body = sent[0]
    assert path == "/api/experiments" and body["repeat"] == 3 and body["tasks"] == ["calc-web"] and body["notes"] == "pr helps"
    assert body["a"]["agent"]["command"] == "./a {prompt_file}" and body["b"]["agent"]["command"] == "./b {prompt_file}"
    assert body["a"]["subject"] == {"harness": "lad", "model": "m1", "setup": ["main"]} and body["b"]["subject"]["setup"] == ["pr"]
    assert body["a"]["diagnostics"]["model_log"] == body["b"]["diagnostics"]["model_log"] == "http://127.0.0.1:8091"
    assert "compare: http://127.0.0.1:7480/#/archive?a=c1&b=c2&cmp=1" in capsys.readouterr().out
