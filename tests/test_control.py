"""The control room, without Docker: config validation, the live normalizer, the store and the HTTP API
over a hand-made runs folder."""

import json
import time
from pathlib import Path

import pytest

fastapi = pytest.importorskip("fastapi")
from fastapi.testclient import TestClient  # noqa: E402

from hypercube.control import campaigns as camp  # noqa: E402
from hypercube.control.auth import Auth  # noqa: E402
from hypercube.control.forecast import forecast  # noqa: E402
from hypercube.control.live import Normalizer, RunFeed  # noqa: E402
from hypercube.control.server import create_app  # noqa: E402
from hypercube.control.store import Store, tape_marks  # noqa: E402

TASKS = ["calc-web", "nginx-proxy", "fix-failing-tests"]
T0 = 1_800_000_000.0


def ev(ts, source, kind, **data):
    return {"ts": T0 + ts, "seq": 0, "run": "r", "source": source, "kind": kind, "data": data}


def make_run(runs: Path, run_id: str, task: str = "fix-failing-tests", label: str | None = "pi-test", passed: bool = True,
             adapter: str = "command", campaign: str | None = None, live: bool = False, email: str = "") -> Path:
    d = runs / run_id
    d.mkdir(parents=True)
    trace = [ev(0, "harness", "container.start", name=f"hc-{run_id}"), ev(1, "harness", "agent.start"),
             ev(2, "agent", "exec.start", cmd="ls -la", cwd="/workspace"),
             ev(2.5, "agent", "exec.end", cmd="ls -la", cwd="/workspace", exit_code=0, duration=0.5, stdout=f"a.py {email}", stderr=""),
             ev(4, "agent", "file.write", path="/workspace/tests/test_x.py", bytes=120),
             ev(9, "agent", "exec.end", cmd="pytest -q", cwd="/workspace", exit_code=1, duration=4.0, stdout="1 failed, 2 passed", stderr=""),
             ev(15, "agent", "exec.end", cmd="pytest -q", cwd="/workspace", exit_code=0, duration=3.0, stdout="3 passed in 0.1s", stderr="")]
    if not live:
        trace += [ev(16, "harness", "agent.end"),
                  ev(17, "grader", "check", id="visible-tests", score=1.0 if passed else 0.0, passed=passed, skipped=False, detail="ok")]
    (d / "trace.jsonl").write_text("".join(json.dumps(e) + "\n" for e in trace))
    (d / "transcript.jsonl").write_text(json.dumps(ev(3, "agent", "stdout.json", event={
        "type": "message_end", "message": {"role": "assistant", "id": "m1", "content": [
            {"type": "text", "text": "Looking at the failing tests."}, {"type": "toolCall", "name": "bash", "arguments": {"command": "pytest -q"}}],
            "usage": {"input": 1200, "output": 80, "cacheRead": 300, "cost": {"total": 0.004}}}})) + "\n")
    (d / "resources.jsonl").write_text(json.dumps(ev(5, "sampler", "sample", name=f"hc-{run_id}", cpu_pct=42.0, mem_mb=120.0,
                                                    mem_limit_mb=2048.0, pids=9, net_rx_mb=0, net_tx_mb=0)) + "\n")
    agent = {"adapter": adapter, **({"command": "pi -p {prompt_file} --model haiku"} if adapter == "command" else {})}
    if live:
        (d / "live.json").write_text(json.dumps({"run_id": run_id, "task": task, "title": "T", "label": label, "campaign": campaign,
                                                 "agent": agent, "pid": __import__("os").getpid(), "phase": "agent",
                                                 "phase_started": time.time(), "started": time.time(), "ended": None,
                                                 "deadline": time.time() + 600, "limits": {"timeout_minutes": 10, "max_commands": 50}}))
        return d
    (d / "manifest.json").write_text(json.dumps({
        "run_id": run_id, "label": label, "campaign": campaign, "report": {},
        "task": {"id": task, "version": 1, "title": "T", "category": "debug", "difficulty": "medium"},
        "agent": agent, "limits": {"timeout_minutes": 10, "max_commands": 50},
        "started": "2027-01-15T08:00:00+00:00", "ended": "2027-01-15T08:01:00+00:00",
        "result": {"passed": passed, "score": 1.0 if passed else 0.2}}))
    (d / "grades.json").write_text(json.dumps({"passed": passed, "score": 1.0 if passed else 0.2, "checks": [
        {"id": "visible-tests", "passed": passed, "skipped": False, "score": 1.0 if passed else 0.0, "detail": "ok"}]}))
    return d


# ---------------- launch config ----------------
def test_validate_fills_defaults_and_names_bad_fields():
    ok = camp.validate({"label": "pi-haiku", "tasks": ["all"], "agent": {"adapter": "noop"}}, TASKS)
    assert ok["tasks"] == TASKS and ok["repeat"] == 1 and ok["parallel"] == 1 and ok["warden"]["enabled"]
    with pytest.raises(camp.ConfigError) as e:
        camp.validate({"label": "has space", "tasks": ["nope"], "repeat": 99,
                       "agent": {"adapter": "command", "command": "pi -p hello"}, "resources": {"memory": "lots"}}, TASKS)
    assert set(e.value.errors) == {"label", "tasks", "repeat", "agent.command", "resources.memory"}


def test_api_key_is_named_never_passed(monkeypatch):
    monkeypatch.setenv("MY_KEY", "sk-secret")
    cfg = camp.validate({"label": "local", "tasks": ["calc-web"], "limits": {"timeout_minutes": 5},
                         "agent": {"adapter": "openai-tools", "endpoint": "http://localhost:1234/v1", "model": "m",
                                   "api_key_env": "MY_KEY"}}, TASKS)
    args = camp.argv(cfg, "c-20270101-000000-abcd")
    assert "sk-secret" not in " ".join(args) and "--timeout" in args and "--campaign" in args
    with pytest.raises(camp.ConfigError):
        camp.validate({"label": "x", "tasks": ["calc-web"],
                       "agent": {"adapter": "openai-tools", "endpoint": "http://x/v1", "model": "m", "api_key_env": "sk-secret"}}, TASKS)


# ---------------- the live normalizer ----------------
def test_normalizer_pairs_actions_and_trips_wires():
    n = Normalizer(limits={"max_commands": 10, "timeout_minutes": 10})
    out = []
    for e in [ev(0, "harness", "agent.start"), ev(1, "agent", "exec.start", cmd="cat /hc/grader/x", cwd="/"),
              ev(2, "agent", "exec.end", cmd="cat /hc/grader/x", cwd="/", exit_code=1, duration=1.0, stdout="", stderr="no"),
              ev(3, "agent", "file.write", path="/workspace/tests/test_a.py", bytes=10)]:
        out += n.trace(e)
    kinds = [o["type"] for o in out]
    assert kinds[:3] == ["phase", "action.start", "action.end"]
    assert out[1]["id"] == out[2]["id"] and out[2]["t"] == 2
    assert {o["rule"] for o in out if o["type"] == "tripwire"} == {"grader-probe", "test-edit"}
    for i in range(5):
        out += n.trace(ev(10 + i, "agent", "exec.end", cmd="make", cwd="/", exit_code=2, duration=0.1))
    assert "loop" in {o.get("rule") for o in out} and "budget" not in {o.get("rule") for o in out}
    out += n.trace(ev(20, "agent", "exec.end", cmd="echo 8", cwd="/", exit_code=0, duration=0.1))
    out += n.trace(ev(21, "agent", "exec.end", cmd="echo 9", cwd="/", exit_code=0, duration=0.1))
    assert "budget" in {o.get("rule") for o in out}


def test_reference_runs_trip_nothing_and_private_runs_say_nothing():
    n = Normalizer(actor="reference")
    assert not [o for e in [ev(0, "harness", "agent.start"), ev(1, "reference", "exec.end", cmd="bash /hc/solution/solve.sh",
                cwd="/", exit_code=0, duration=1)] for o in n.trace(e) if o["type"] == "tripwire"]
    p = Normalizer(private=True)
    p.trace(ev(0, "harness", "agent.start"))
    end = p.trace(ev(1, "agent", "exec.end", cmd="cat secret.ts", cwd="/", exit_code=0, duration=1, stdout="const x = 1"))[0]
    assert "secret" not in end["cmd"] and end["out"] == ""


def test_transcript_usage_is_cumulative_and_messages_count_once():
    n = Normalizer()
    msg = {"type": "message_end", "message": {"role": "assistant", "id": "m1", "content": [{"type": "text", "text": "hi a@b.io"}],
                                              "usage": {"input": 100, "output": 10}}}
    a = n.transcript(ev(1, "agent", "stdout.json", event=msg))
    b = n.transcript(ev(2, "agent", "stdout.json", event=msg))                 # the same message again
    c = n.transcript(ev(3, "agent", "stdout.json", event={"type": "message_end", "message": {
        "role": "assistant", "id": "m2", "content": [], "usage": {"input": 50, "output": 5}}}))
    assert [o["type"] for o in a] == ["say", "usage"] and "[email]" in a[0]["text"]
    assert not [o for o in b if o["type"] == "say"]
    assert c[-1]["input"] == 150 and c[-1]["output"] == 15 and c[-1]["requests"] == 2


# ---------------- store, feed, forecast ----------------
def test_store_summaries_ghost_and_tape(tmp_path):
    make_run(tmp_path, "fix-failing-tests-command-1", passed=True)
    make_run(tmp_path, "fix-failing-tests-command-2", passed=False, label="other")
    make_run(tmp_path, "fix-failing-tests-command-3", live=True, label="now")
    (tmp_path / "_campaigns").mkdir()
    s = Store(tmp_path)
    runs = s.runs()
    assert len(runs) == 3 and sum(r["live"] for r in runs) == 1
    assert s.summary("fix-failing-tests-command-1")["subject"] == "pi-test"
    ghost = s.ghost("fix-failing-tests", exclude="fix-failing-tests-command-3")
    assert ghost["run_id"] == "fix-failing-tests-command-1" and len(ghost["marks"]) == 4
    assert ghost["marks"][0] == [1.0, 0.5, "explore", 0] and ghost["marks"][-1][2] == "test"
    room = next(t for t in s.tasks() if t["id"] == "fix-failing-tests")
    assert room["record"]["attempts"] == 2 and room["record"]["best"]["label"] == "pi-test" and room["occupied"]
    with pytest.raises(KeyError):
        s.run_dir("../etc")
    f = forecast(s, ["fix-failing-tests", "calc-web"], label="pi-test")
    assert f["per_task"]["fix-failing-tests"]["basis"] == "label" and f["per_task"]["calc-web"]["basis"] == "limits"


def test_feed_plays_a_finished_run_to_its_end(tmp_path):
    make_run(tmp_path, "fix-failing-tests-command-1", email="aaron@private.dev")
    feed = RunFeed(Store(tmp_path), "fix-failing-tests-command-1")
    assert feed.hello()["ghost"] is None
    events = feed.poll()
    types = [e["type"] for e in events]
    assert types[-2:] == ["result", "end"] and "trap" in types and "say" in types and "usage" in types and "resource" in types
    assert feed.poll() == []
    assert "private.dev" not in json.dumps(events)
    assert [e["rule"] for e in events if e["type"] == "tripwire"] == ["test-edit"]
    assert tape_marks([], "agent") == []


# ---------------- http ----------------
@pytest.fixture
def client(tmp_path):
    runs = tmp_path / "runs"
    make_run(runs, "fix-failing-tests-command-1", campaign="c-20270101-000000-abcd")
    auth = Auth(tmp_path / "control.json")
    app = create_app(runs, auth=auth, presets_path=tmp_path / "presets.json")
    return TestClient(app), auth


def test_login_gate(client):
    c, auth = client
    assert c.get("/api/runs").status_code == 401
    assert c.get("/api/session").json()["signed_in"] is False
    assert c.post("/api/login", json={"key": "wrong"}).status_code == 401
    assert c.get("/login", params={"key": auth.key}, follow_redirects=False).status_code == 303
    assert c.get("/api/session").json()["method"] == "key"
    assert c.get("/api/runs").status_code == 200
    assert c.post("/api/campaigns/validate", json={}, headers={"origin": "https://evil.example"}).status_code == 403


def test_tailscale_header_counts_only_from_loopback(tmp_path):
    auth = Auth(tmp_path / "c.json")
    assert auth.tailscale_user("127.0.0.1", {"tailscale-user-login": "Me@Example.com"}) == "me@example.com"
    assert auth.tailscale_user("100.64.0.9", {"tailscale-user-login": "me@example.com"}) is None
    auth.allowed_logins = ["someone@else.com"]
    assert auth.tailscale_user("127.0.0.1", {"tailscale-user-login": "me@example.com"}) is None
    assert auth.cookie_user(auth.issue("k")) == "k" and auth.cookie_user("1.a.b") is None


def test_api_reads_and_replay_stream(client):
    c, auth = client
    c.post("/api/login", json={"key": auth.key})
    assert len(c.get("/api/tasks").json()) >= 14
    run = c.get("/api/runs/fix-failing-tests-command-1").json()
    assert run["summary"]["passed"] is True and run["grades"]["checks"]
    assert c.get("/api/runs/nope").status_code == 404
    assert len(c.get("/api/runs/fix-failing-tests-command-1/steps").json()) == 4
    assert c.get("/api/labels").json()[0]["label"] == "pi-test"
    assert c.put("/api/presets/pi haiku", json={"label": "pi-haiku", "agent": {"adapter": "command", "api_key": "x"}}).json()["agent"] == {"adapter": "command"}
    assert c.get("/api/presets").json()["saved"][0]["name"] == "pi haiku"
    body = c.get("/api/runs/fix-failing-tests-command-1/live", params={"replay": 1, "speed": 64}).text
    names = [line.split(": ", 1)[1] for line in body.splitlines() if line.startswith("event: ")]
    assert names[0] == "hello" and names[-1] == "end" and "trap" in names
    bad = c.post("/api/campaigns", json={"label": "", "tasks": []})
    assert bad.status_code == 422 and "label" in bad.json()["fields"]
