"""What a run kept beyond the basics, as the run page reads it: GET /api/runs/{id}/diagnostics, /model/{n} and the
bisect job. A hand-made runs folder, no Docker."""

import asyncio
import json
import time
from pathlib import Path

import pytest

fastapi = pytest.importorskip("fastapi")
from fastapi.testclient import TestClient  # noqa: E402

from hypercube import metrics  # noqa: E402
from hypercube.control import diagnostics  # noqa: E402
from hypercube.control.auth import Auth  # noqa: E402
from hypercube.control.server import create_app  # noqa: E402

T0 = 1_800_000_000.0
RID = "fix-failing-tests-command-9"


def _ev(seq, ts, source, kind, phase="-", **data):
    e = {"ts": T0 + ts, "seq": seq, "run": RID, "source": source, "kind": kind, "data": data}
    if phase != "-":
        e["phase"] = phase
    return e


def make(runs: Path, rid: str = RID, task: str = "fix-failing-tests", *, checkpoints=False, model=False, phases=False,
         detail=False, timeline=False, exhausted=False, live=False) -> Path:
    """A finished run that kept whichever diagnostics are asked for."""
    d = runs / rid
    d.mkdir(parents=True)
    ph = (lambda s: s) if phases else (lambda s: "-")
    trace = [_ev(1, 0, "harness", "agent.start", phase=None if phases else "-"),
             _ev(2, 5.5, "agent", "exec.end", phase=ph("chunk 1/2: read"), cmd=": sync; git status", cwd="/workspace", exit_code=0, duration=0.5),
             _ev(3, 8, "agent", "file.write", phase=ph("chunk 1/2: read"), path="/workspace/shiftkit/zones.py", bytes=10),
             _ev(4, 20, "agent", "exec.end", phase=ph("chunk 2/2: fix"), cmd="pytest -q", cwd="/workspace", exit_code=1, duration=4.0,
                 stdout="1 failed", stderr=""),
             _ev(5, 30, "agent", "exec.end", phase=ph("chunk 2/2: fix"), cmd="pytest -q", cwd="/workspace", exit_code=1, duration=4.0,
                 stdout="1 failed", stderr="")]
    if exhausted:
        trace.append({"ts": T0 + 31, "seq": 6, "run": RID, "source": "harness", "kind": "budget.exhausted",
                      "data": {"limit": 4, "seq": 5, "cmd": "ls"}})
    trace.append(_ev(7, 40, "harness", "agent.end"))
    (d / "trace.jsonl").write_text("".join(json.dumps(e) + "\n" for e in trace))
    status = lambda ts, text: {"ts": T0 + ts, "seq": 0, "run": RID, "source": "agent", "kind": "stdout.json",  # noqa: E731
                               "data": {"event": {"type": "busy", "text": text}}}
    (d / "transcript.jsonl").write_text("".join(json.dumps(e) + "\n" for e in [status(2, "chunk 1/2: read"), status(15, "chunk 2/2: fix")]))
    diag = {}
    if checkpoints:
        diag["checkpoints"] = True
    if phases:
        diag["phase_types"] = ["busy", "status"]
    if detail:
        diag["grader_detail"] = True
    manifest = {"run_id": rid, "label": "pi-test", "task": {"id": task, "version": 1, "title": "T", "category": "debug", "difficulty": "easy"},
                "agent": {"adapter": "command", "command": "pi"}, "limits": {"timeout_minutes": 10, "max_commands": 4},
                "started": "2027-01-15T08:00:00+00:00", "ended": "2027-01-15T08:01:00+00:00",
                "phases": {"build": 1.5, "seal": 0.2, "agent": 40.0, "grade": 7.0}, "diagnostics": diag,
                "result": {"passed": False, "score": 0.1}}
    if exhausted:
        manifest["budget_exhausted"] = {"refused": 3}
    (d / "manifest.json").write_text(json.dumps(manifest))
    failure = {"assertion": "all 60 tests pass", "expected": "exit 0", "actual": "3 failed", "detail": "3 failed",
               "reads": ["/workspace/shiftkit"], "stdout": "x" * 50_000, "stderr": "boom me@corp.io",
               "last_touch": {"seq": 3, "paths": ["/workspace/shiftkit/zones.py"], "how": "checkpoints", "cmd": "[write /workspace/shiftkit/zones.py]", "phase": None}}
    checks = [{"id": "visible-tests", "title": "all 60 tests pass", "type": "command", "required": True, "weight": 40.0, "penalty": 0.0,
               "passed": False, "skipped": False, "score": 0.0, "detail": "3 failed",
               "evidence": {"score": 0.0, "detail": "3 failed", "cases": [{"case": "a", "ok": False, "got": "1", "want": 2},
                                                                          {"case": "b", "ok": True, "got": "2", "want": 2}]},
               **({"failure": failure} if detail else {})},
              {"id": "tests-untouched", "title": "tests unchanged", "type": "integrity", "required": True, "weight": 0.0, "penalty": 0.0,
               "passed": True, "skipped": False, "score": 1.0, "detail": "ok"},
              {"id": "hidden-tests", "title": "hidden", "type": "command", "required": False, "weight": 50.0, "penalty": 0.0,
               "passed": False, "skipped": True, "score": 0.0, "detail": "skipped"}]
    (d / "grades.json").write_text(json.dumps({"passed": False, "score": 0.1, "checks": checks}))
    if checkpoints:
        (d / "checkpoints").mkdir()
        (d / "checkpoints" / "index.jsonl").write_text(
            json.dumps({"n": 0, "seq": 0, "changed": [], "deleted": []}) + "\n"
            + json.dumps({"n": 1, "seq": 3, "changed": ["/workspace/shiftkit/zones.py"], "deleted": []}) + "\n")
    (d / "metrics.json").write_text(json.dumps(metrics.compute(d)))
    if model:
        _model_log(d)
    if timeline:
        (d / "timeline.json").write_text(json.dumps({"run": rid, "every": 1, "refined": True, "graded": 2, "checkpoints": 2,
                                                     "points": [], "checks": {"visible-tests": {"final": "fail", "broke": [
                                                         {"seq": 3, "n": 1, "cmd": "[write /workspace/shiftkit/zones.py]", "phase": None, "exact": True}]}}}))
    return d


def _model_log(d: Path) -> None:
    shared = {"hash": "abc123", "kind": "system", "content": "You are an agent. key sk-ant-api03-" + "a" * 40}
    tools = {"hash": "def456", "kind": "tools", "content": [{"type": "function", "function": {"name": "bash"}}]}
    (d / "model-shared.jsonl").write_text(json.dumps(shared) + "\n" + json.dumps(tools) + "\n")
    calls = [
        {"seq": 10, "start": T0 + 10, "end": T0 + 12, "method": "POST", "path": "/v1/chat/completions", "tag": None, "status": 200,
         "latency_s": 2.0, "ttft_s": 0.5,
         "request": {"model": "m", "messages": [{"role": "system", "content": {"$shared": "abc123"}},
                                               {"role": "user", "content": "hi me@corp.io " + "y" * 60_000}],
                     "tools": {"$shared": "def456"}, "temperature": 0.6, "stream": True},
         "response": {"stream": True, "events": 3, "model": "m", "finish": "tool_calls", "content": "ok", "reasoning_content": "think",
                      "tool_calls": [{"id": "1", "name": "bash", "arguments": "{}"}],
                      "usage": {"prompt_tokens": 100, "completion_tokens": 20, "completion_tokens_details": {"reasoning_tokens": 7}}},
         "usage": {"in": 100, "out": 20, "cache_read": 40, "cache_write": None}, "error": None},
        {"seq": 11, "start": T0 + 20, "end": T0 + 21, "method": "POST", "path": "/v1/chat/completions", "tag": "judge", "status": 404,
         "latency_s": 1.0, "ttft_s": None, "request": {"model": "m", "messages": []}, "response": {"error": {"message": "no"}},
         "usage": {"in": None, "out": None, "cache_read": None, "cache_write": None}, "error": "HTTP 404"},
    ]
    lines = [json.dumps(c) for c in calls]
    (d / "model.jsonl").write_text(lines[0] + "\nnot json\n" + lines[1] + "\n")


@pytest.fixture
def api(tmp_path):
    runs = tmp_path / "runs"
    runs.mkdir()
    auth = Auth(tmp_path / "control.json", open=True)
    app = create_app(runs, auth=auth, presets_path=tmp_path / "presets.json")
    with TestClient(app) as c:      # the context keeps the event loop (and so a background job) alive between requests
        yield c, runs, app


def diag(c, rid=RID, **q):
    r = c.get(f"/api/runs/{rid}/diagnostics", params=q)
    assert r.status_code == 200, r.text
    return r.json()


# ---------------- diagnostics ----------------
def test_a_bare_run_has_every_section_null_and_says_what_was_not_kept(api):
    c, runs, _ = api
    make(runs)
    d = diag(c)
    assert d["kept"] == {"checkpoints": False, "model_log": False, "phases": False, "grader_detail": False, "timeline": False, "audit_scripts": False}
    assert d["model"] is None and d["timeline"] is None and d["can_bisect"] is False and d["bisect"] is None
    assert d["phases"]["agent"] is None and d["phases"]["run"]["agent"] == 40.0
    t = {x["id"]: x for x in d["traps"]}
    assert [t[k]["state"] for k in ("visible-tests", "tests-untouched", "hidden-tests")] == ["sprung", "disarmed", "shrouded"]
    v = t["visible-tests"]
    assert (v["required"], v["weight"], v["penalty"], v["score"], v["detail"]) == (True, 40.0, 0.0, 0.0, "3 failed")
    assert v["rule"].startswith("Find out why") and v["asserted"] is None and v["expected"] is None and v["actual"] is None
    assert v["stdout"] is None and v["stderr"] is None
    assert v["cases"] == [{"case": "a", "ok": False, "got": "1", "want": 2}, {"case": "b", "ok": True, "got": "2", "want": 2}]
    assert t["tests-untouched"]["cases"] is None and t["tests-untouched"]["rule"]


def test_grader_detail_gives_assertion_output_reads_and_the_last_touch_on_the_tape(api):
    c, runs, _ = api
    make(runs, detail=True, checkpoints=True)
    d = diag(c)
    assert d["kept"]["grader_detail"] and d["kept"]["checkpoints"]
    v = next(x for x in d["traps"] if x["id"] == "visible-tests")
    assert (v["asserted"], v["expected"], v["actual"]) == ("all 60 tests pass", "exit 0", "3 failed")
    assert v["reads"] == ["/workspace/shiftkit"]
    assert v["last_touch"] == {"seq": 3, "t": 8.0, "cmd": "[write /workspace/shiftkit/zones.py]", "kind": "edit", "how": "checkpoints",
                               "paths": ["/workspace/shiftkit/zones.py"], "phase": None}
    assert len(v["stdout"]) < 12_000 and v["clipped"] is True and "[email]" in v["stderr"] and "me@corp.io" not in v["stderr"]
    assert v["stdout"].endswith("x") and "characters" in v["stdout"][:200]
    assert d["can_bisect"] is True


def test_without_grader_detail_the_last_touch_is_blamed_from_the_checkpoints(api):
    c, runs, _ = api
    make(runs, checkpoints=True)
    v = next(x for x in diag(c)["traps"] if x["id"] == "visible-tests")
    assert v["last_touch"]["seq"] == 3 and v["last_touch"]["t"] == 8.0 and v["reads"] == ["/workspace/shiftkit"]


def test_the_harness_phases_are_spans_from_the_agents_status_lines(api):
    c, runs, _ = api
    make(runs, phases=True)
    d = diag(c)
    assert d["kept"]["phases"] is True
    assert d["phases"]["agent"] == [{"name": "chunk 1/2: read", "start": 2.0, "end": 15.0},
                                    {"name": "chunk 2/2: fix", "start": 15.0, "end": 40.0}]


def test_the_ledger_splits_the_budget_by_tag_and_says_where_it_ran_out(api):
    c, runs, _ = api
    make(runs, exhausted=True)
    lg = diag(c)["ledger"]
    assert lg["max_commands"] == 4 and lg["used"] == 4 and lg["refused"] == 3 and lg["exhausted_at"] == {"seq": 5, "t": 31.0}
    tags = {t["tag"]: t for t in lg["by_tag"]}
    assert tags["sync"]["n"] == 1 and tags["agent"]["n"] == 3 and tags["agent"]["share"] == 0.75 and tags["sync"]["share"] == 0.25
    assert lg["top_repeats"] == [{"cmd": "pytest -q", "n": 2, "tag": "agent"}]
    # not exhausted: nothing was refused that is on record
    make(runs, "other-1")
    lg = diag(c, "other-1")["ledger"]
    assert lg["exhausted_at"] is None and lg["refused"] is None


def test_the_model_log_is_summarised_per_call_with_time_on_the_tape(api):
    c, runs, _ = api
    make(runs, model=True)
    m = diag(c)["model"]
    assert m["calls"] == 2 and m["errors"] == 1 and m["total_latency_s"] == 3.0 and m["truncated"] == 0
    a, b = m["list"]
    assert (a["n"], a["seq"], a["t"], a["latency_s"], a["ttft_s"], a["status"], a["error"]) == (1, 10, 10.0, 2.0, 0.5, 200, None)
    assert (a["prompt_tokens"], a["completion_tokens"], a["reasoning_tokens"], a["cached_tokens"]) == (100, 20, 7, 40)
    assert (a["finish"], a["tools"], a["streamed"]) == ("tool_calls", 1, True)
    assert (b["n"], b["status"], b["error"], b["tag"], b["ttft_s"], b["tools"], b["streamed"]) == (2, 404, "HTTP 404", "judge", None, None, None)
    assert b["prompt_tokens"] is None and b["reasoning_tokens"] is None and b["finish"] is None


def test_the_model_list_is_capped(api, monkeypatch):
    c, runs, _ = api
    d = make(runs, model=True)
    line = (d / "model.jsonl").read_text().splitlines()[0]
    (d / "model.jsonl").write_text((line + "\n") * 7)
    monkeypatch.setattr(diagnostics, "MODEL_LIST", 5)
    m = diag(c)["model"]
    assert m["calls"] == 7 and len(m["list"]) == 5 and m["truncated"] == 2


def test_a_timeline_is_returned_as_stored_and_cannot_be_bisected_again(api):
    c, runs, _ = api
    make(runs, checkpoints=True, timeline=True)
    d = diag(c)
    assert d["timeline"]["checks"]["visible-tests"]["broke"][0]["cmd"].startswith("[write ") and d["can_bisect"] is False


def test_a_private_room_withholds_commands_and_output_only_when_asked(api):
    c, runs, _ = api
    make(runs, "talent-mode-command-9", "talent-mode", detail=True, checkpoints=True, model=True, timeline=True)
    # the grades of a talent run name talent's own checks, but the withholding does not depend on them
    own = diag(c, "talent-mode-command-9")
    assert any(x["stdout"] for x in own["traps"])
    held = diag(c, "talent-mode-command-9", withhold=1)
    for x in held["traps"]:
        assert x["stdout"] is None and x["stderr"] is None and x["reads"] is None
        assert x["last_touch"] is None or x["last_touch"]["cmd"] == "(command withheld)"
        assert x["actual"] in (None, diagnostics.WITHHELD) and x["detail"] in (None, diagnostics.WITHHELD)
        assert all(k["got"] == diagnostics.WITHHELD and k["want"] == diagnostics.WITHHELD for k in x["cases"] or [])
    assert held["timeline"]["checks"]["visible-tests"]["broke"][0]["cmd"] == "(command withheld)"
    assert held["model"]["list"] and "error" in held["model"]["list"][0]
    # a public room is not withheld
    make(runs, detail=True)
    assert any(x["stdout"] for x in diag(c, withhold=1)["traps"])


def test_diagnostics_of_a_run_in_progress_or_unknown(api):
    c, runs, _ = api
    assert c.get("/api/runs/nope/diagnostics").status_code == 404


# ---------------- one model call ----------------
def test_one_model_call_in_full_masked_and_clipped(api):
    c, runs, _ = api
    make(runs, model=True)
    r = c.get(f"/api/runs/{RID}/model/1")
    assert r.status_code == 200
    x = r.json()
    assert x["n"] == 1 and x["seq"] == 10 and x["t"] == 10.0 and x["status"] == 200 and x["path"] == "/v1/chat/completions"
    req = x["request"]
    assert req["model"] == "m" and req["params"] == {"temperature": 0.6, "stream": True}
    assert req["messages"][0]["content"].startswith("You are an agent") and "sk-ant" not in json.dumps(x)    # the shared prompt, resolved and masked
    assert req["tools"] == [{"type": "function", "function": {"name": "bash"}}]
    user = req["messages"][1]["content"]
    assert "[email]" in user and len(user) < 13_000 and "more characters" in user and x["clipped"]["strings"] == 1
    assert x["response"]["content"] == "ok" and x["response"]["reasoning_content"] == "think" and x["response"]["tool_calls"][0]["name"] == "bash"
    assert x["response"]["usage"]["prompt_tokens"] == 100 and x["usage"] == {"in": 100, "out": 20, "cache_read": 40, "cache_write": None}
    # the second call is past the unreadable line, and its error is kept
    y = c.get(f"/api/runs/{RID}/model/2").json()
    assert y["error"] == "HTTP 404" and y["response"] == {"error": {"message": "no"}} and y["clipped"] == {"strings": 0, "limit": diagnostics.STRING_LIMIT}
    assert c.get(f"/api/runs/{RID}/model/3").status_code == 404 and c.get(f"/api/runs/{RID}/model/0").status_code == 404


def test_model_call_404s_when_no_model_log_and_withholds_a_private_room(api):
    c, runs, _ = api
    make(runs)
    assert c.get(f"/api/runs/{RID}/model/1").status_code == 404
    make(runs, "talent-mode-command-9", "talent-mode", model=True)
    x = c.get("/api/runs/talent-mode-command-9/model/1", params={"withhold": 1}).json()
    assert x["withheld"] is True and x["request"] is None and x["response"] is None and x["usage"]["in"] == 100
    assert c.get("/api/runs/talent-mode-command-9/model/1").json()["request"]["model"] == "m"


def test_a_call_is_read_by_offset_without_parsing_the_rest(api, monkeypatch):
    c, runs, _ = api
    make(runs, model=True)
    c.get(f"/api/runs/{RID}/diagnostics")            # builds the index
    seen = []
    real = json.loads
    monkeypatch.setattr(diagnostics.json, "loads", lambda s, *a, **k: (seen.append(len(s)), real(s, *a, **k))[1])
    assert c.get(f"/api/runs/{RID}/model/2").status_code == 200
    assert all(n < 1000 for n in seen)              # the first call's 60 kB line was not parsed again to reach the second


# ---------------- bisect ----------------
def _fake_build(calls, gate=None):
    def build(run_dir, every=1, refine=True, parallel=1, say=print):
        calls.append(Path(run_dir).name)
        say("grading 2 of 2 checkpoints")
        if gate:
            gate.wait(5)
        (Path(run_dir) / "timeline.json").write_text(json.dumps({"run": Path(run_dir).name, "graded": 2, "checkpoints": 2, "checks": {}}))
        return {"graded": 2, "checkpoints": 2}
    return build


def wait_for(fn, what="state", seconds=5):
    end = time.time() + seconds
    while time.time() < end:
        got = fn()
        if got:
            return got
        time.sleep(0.02)
    raise AssertionError(what)


def test_bisect_runs_in_the_background_and_reports_its_state(api, monkeypatch):
    import threading
    c, runs, _ = api
    make(runs, checkpoints=True)
    calls, gate = [], threading.Event()
    monkeypatch.setattr("hypercube.timeline.build", _fake_build(calls, gate))
    r = c.post(f"/api/runs/{RID}/timeline")
    assert r.status_code == 200 and r.json()["state"] == "running"
    got = wait_for(lambda: (diag(c)["bisect"] or {}).get("note") == "grading 2 of 2 checkpoints" and diag(c)["bisect"], "progress note")
    assert got["state"] == "running" and got["started"] and diag(c)["can_bisect"] is False
    assert c.post(f"/api/runs/{RID}/timeline").status_code == 409                    # already running
    gate.set()
    done = wait_for(lambda: diag(c)["bisect"]["state"] == "done" and diag(c), "done")
    assert calls == [RID] and done["timeline"]["graded"] == 2 and done["kept"]["timeline"] is True
    assert "2 of 2" in done["bisect"]["note"]


def test_bisect_failure_is_reported_and_can_be_tried_again(api, monkeypatch):
    c, runs, _ = api
    make(runs, checkpoints=True)

    def broken(*a, **k):
        raise RuntimeError("docker is not running")
    monkeypatch.setattr("hypercube.timeline.build", broken)
    assert c.post(f"/api/runs/{RID}/timeline").status_code == 200
    failed = wait_for(lambda: diag(c)["bisect"]["state"] == "failed" and diag(c), "failed")
    assert "docker is not running" in failed["bisect"]["note"] and failed["can_bisect"] is True
    calls = []
    monkeypatch.setattr("hypercube.timeline.build", _fake_build(calls))
    assert c.post(f"/api/runs/{RID}/timeline").status_code == 200
    wait_for(lambda: diag(c)["bisect"]["state"] == "done", "done")


def test_bisect_is_refused_without_checkpoints_while_held_and_for_a_run_in_progress(api, monkeypatch):
    c, runs, _ = api
    calls = []
    monkeypatch.setattr("hypercube.timeline.build", _fake_build(calls))
    make(runs)
    r = c.post(f"/api/runs/{RID}/timeline")
    assert r.status_code == 409 and "checkpoints" in r.json()["error"]
    make(runs, "ck-1", checkpoints=True)
    assert c.post("/api/pause").status_code == 200
    r = c.post("/api/runs/ck-1/timeline")
    assert r.status_code == 409 and "held" in r.json()["error"]
    c.post("/api/resume")
    assert c.post("/api/runs/nope/timeline").status_code == 404
    assert calls == []
    assert c.post("/api/runs/ck-1/timeline").status_code == 200
    wait_for(lambda: calls, "ran")


def test_bisect_state_is_none_until_one_is_started(api):
    c, runs, _ = api
    make(runs, checkpoints=True)
    assert diag(c)["bisect"] is None and diag(c)["can_bisect"] is True


# ---------------- the subject's thinking ----------------
def test_thoughts_on_the_console_clock_and_live_appends(api):
    c, runs, _ = api
    d = make(runs, model=True)
    x = c.get(f"/api/runs/{RID}/thoughts").json()
    assert x["available"] is True and x["with_reasoning"] == 1 and len(x["calls"]) == 2
    one, two = x["calls"]
    assert one["n"] == 1 and one["t"] == 10.0 and one["reasoning"] == "think" and one["said"] == "ok" and one["calls"] == ["bash"]
    assert one["end"] is not None and one["end"] >= one["t"]
    assert two["error"] is True and two["reasoning"] == ""
    # a run in progress: a whole new line is read, a half-written one waits
    line = {"seq": 30, "start": T0 + 25, "latency_s": 2.0, "status": 200, "phase": "planning",
            "response": {"stream": True, "content": "", "reasoning_content": "mail me@corp.io " + "y" * 30_000}}
    with open(d / "model.jsonl", "a") as fh:
        fh.write(json.dumps(line) + "\n" + '{"seq": 31, "start"')
    y = c.get(f"/api/runs/{RID}/thoughts").json()
    assert len(y["calls"]) == 3 and y["with_reasoning"] == 2
    three = y["calls"][2]
    assert three["phase"] == "planning" and three["t"] == 25.0 and three["end"] == 27.0
    assert "[email]" in three["reasoning"] and three["reasoning_chars"] > 30_000 and len(three["reasoning"]) < diagnostics.THOUGHT_LIMIT + 100


def test_thoughts_say_why_when_there_are_none(api):
    c, runs, _ = api
    make(runs)
    assert c.get(f"/api/runs/{RID}/thoughts").json() == {"available": False, "reason": "no-log", "calls": []}
    make(runs, "talent-mode-command-9", "talent-mode", model=True)
    assert c.get("/api/runs/talent-mode-command-9/thoughts", params={"withhold": 1}).json()["reason"] == "withheld"
