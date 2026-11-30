"""The control room, without Docker: config validation, the live normalizer, the store and the HTTP API
over a hand-made runs folder."""

import json
import re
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

@pytest.fixture(autouse=True)
def fresh_claude_status():
    from hypercube.control import claude
    claude._last.update(ok=None, detail="", at=None)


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
    tasks = c.get("/api/tasks").json()
    assert len(tasks) >= 14 and [t["room"] for t in tasks] == sorted({t["room"] for t in tasks}) and tasks[0]["id"] == "calc-web"
    fix = next(t for t in tasks if t["id"] == "fix-failing-tests")
    assert fix["record"]["check_stats"]["visible-tests"] == {"attempts": 1, "passed": 1} and fix["record"]["best"]["run_id"]
    assert c.get("/api/tapes", params={"ids": "fix-failing-tests-command-1,nope"}).json().keys() == {"fix-failing-tests-command-1"}
    run = c.get("/api/runs/fix-failing-tests-command-1").json()
    assert run["summary"]["passed"] is True and run["grades"]["checks"]
    assert c.get("/api/runs/nope").status_code == 404
    assert len(c.get("/api/runs/fix-failing-tests-command-1/steps").json()) == 4
    assert c.get("/api/labels").json()[0]["label"] == "pi-test"
    assert c.put("/api/presets/pi haiku", json={"label": "pi-haiku", "agent": {"adapter": "command", "api_key": "x"}}).json()["agent"] == {"adapter": "command"}
    assert c.get("/api/presets").json()["saved"][0]["name"] == "pi haiku"
    # built in: pi and locallad in the room on the model Talent's server has loaded, read live; nothing is made up when it is silent
    from hypercube.control import presets as presetsmod
    live_list = presetsmod.builtin(lambda url: ("Qwen3.8_27B/uncensored hauhaucs-aggressive-mtp-and-then-some-more-words", "answers"))
    live, lad = live_list[0], live_list[1]
    assert live["builtin"] and live["config"]["agent"] == {"adapter": "console", "command": "pi-room {prompt_file}", "kit": "pi", "size": "120x36"}
    assert live["config"]["subject"] == {"harness": "pi", "model": "Qwen3.8_27B-uncensored hauhaucs-aggressive-mtp-a", "setup": "in-room"}
    assert live["config"]["diagnostics"]["model_log"] == live["served"]["url"] == "http://127.0.0.1:8091"
    assert lad["builtin"] and lad["name"] == "locallad on Talent's model"
    assert lad["config"]["agent"] == {"adapter": "console", "command": "locallad-room {prompt_file}", "kit": "locallad", "size": "120x36"}
    assert lad["config"]["subject"] == {"harness": "locallad", "model": "Qwen3.8_27B-uncensored hauhaucs-aggressive-mtp-a", "setup": "in-room"}
    assert lad["config"]["diagnostics"] == {"checkpoints": True, "phases": True, "grader_detail": True, "model_log": "http://127.0.0.1:8091"}
    from hypercube.control.campaigns import validate
    assert validate({**live["config"], "tasks": ["fix-failing-tests"]}, ["fix-failing-tests"])["label"] == "pi-Qwen3.8_27B-uncensored-hauhaucs-aggressive-mtp-a-in-room"
    assert validate({**lad["config"], "tasks": ["fix-failing-tests"]}, ["fix-failing-tests"])["label"] == "locallad-Qwen3.8_27B-uncensored-hauhaucs-aggressive-mtp-a-in-roo"
    silent = presetsmod.builtin(lambda url: (None, "ConnectionRefusedError: refused"))[0]
    assert silent["config"]["subject"]["model"] == "" and silent["served"] == {"url": "http://127.0.0.1:8091", "model": None, "part": None, "detail": "ConnectionRefusedError: refused"}
    listed = c.get("/api/presets").json()["builtin"]
    assert [p["name"] for p in listed] == ["pi on Talent's model", "locallad on Talent's model"] and listed[0]["served"]["url"] and listed[1]["served"]["url"]
    # a preset holds a whole launch: the form as it stood, without any key, and it can be removed again
    whole = {"label": "", "tasks": ["fix-failing-tests"], "repeat": 3, "agent": {"adapter": "console", "command": "pi-room {prompt_file}", "kit": "pi", "api_key": "x"}}
    saved = c.put("/api/presets/in-room pi", json={"config": whole}).json()
    assert saved["config"]["repeat"] == 3 and "api_key" not in saved["config"]["agent"] and saved["agent"]["kit"] == "pi" and saved["saved"]
    assert [p["name"] for p in c.get("/api/presets").json()["saved"]] == ["in-room pi", "pi haiku"]
    assert c.put("/api/presets/big", json={"config": {"notes": "x" * 50000}}).status_code == 422
    assert c.put("/api/presets/bad*name", json={}).status_code == 404
    assert c.delete("/api/presets/in-room pi").json() == {"deleted": "in-room pi"} and c.delete("/api/presets/in-room pi").status_code == 404
    body = c.get("/api/runs/fix-failing-tests-command-1/live", params={"replay": 1, "speed": 64}).text
    names = [line.split(": ", 1)[1] for line in body.splitlines() if line.startswith("event: ")]
    assert names[0] == "hello" and names[-1] == "end" and "trap" in names and names[1] == "caught_up"
    body = c.get("/api/runs/fix-failing-tests-command-1/live", params={"replay": 1, "speed": 64, "start": 5}).text
    names = [line.split(": ", 1)[1] for line in body.splitlines() if line.startswith("event: ")]
    assert names.count("caught_up") == 1 and names.index("caught_up") > names.index("action.end")
    assert run["summary"]["room"] == fix["room"] and run["summary"]["traps"] == {"visible-tests": "disarmed"}
    bad = c.post("/api/campaigns", json={"label": "", "tasks": []})
    assert bad.status_code == 422 and "label" in bad.json()["fields"]


# ---------------- the Operator ----------------
class TextBlock:
    def __init__(self, text): self.text = text


class ToolUseBlock:
    def __init__(self, name, input): self.name, self.input = name, input


class AssistantMessage:
    def __init__(self, content): self.content, self.parent_tool_use_id, self.error = content, None, None


class ResultMessage:
    is_error, total_cost_usd, duration_ms, num_turns, result, structured_output = False, 0.01, 900, 2, "", None


class FakeBrain:
    """Stands in for the Agent SDK client: on each message it fills the form through the real tools."""

    def __init__(self, tools):
        self.tools, self.said = tools, []

    async def __aenter__(self): return self
    async def __aexit__(self, *a): return False
    async def query(self, text): self.said.append(text)

    async def receive_response(self):
        fields = {"label": "pi-haiku-2", "tasks": ["all"], "agent.adapter": "command",
                  "agent.command": "pi -p {prompt_file} --model haiku"}
        yield AssistantMessage([ToolUseBlock("mcp__cube__set_fields", {"fields": fields})])
        res = await self.tools.set_fields({"fields": fields, "reasons": {"label": "next after pi-test"}})
        assert "ready" in res["content"][0]["text"]
        yield AssistantMessage([TextBlock("Set. Pull the lever when ready.")])
        yield ResultMessage()


def events(body: str) -> list[dict]:
    return [json.loads(line[6:]) for line in body.splitlines() if line.startswith("data: ")]


def test_operator_fills_the_form_and_cannot_launch(tmp_path):
    runs = tmp_path / "runs"
    make_run(runs, "fix-failing-tests-command-1")
    auth = Auth(tmp_path / "control.json")
    c = TestClient(create_app(runs, auth=auth, presets_path=tmp_path / "p.json", operator_brain=FakeBrain))
    c.post("/api/login", json={"key": auth.key})
    out = events(c.post("/api/operator/abcdef123456", json={"text": "run pi haiku on everything", "form": {"repeat": 3}}).text)
    kinds = [e["type"] for e in out]
    assert kinds == ["tool", "patch", "text", "text_end", "done"]
    patch = out[1]
    assert patch["fields"]["label"] == "pi-haiku-2" and len(patch["fields"]["tasks"]) >= 14
    assert patch["reasons"]["label"] == "next after pi-test" and patch["ready"] is True and patch["problems"] == {}
    assert patch["forecast"]["rooms"] >= 14
    assert out[0]["name"] == "set_fields" and out[-1]["is_error"] is False
    from hypercube.control.operator import OperatorTools
    assert not [n for n in dir(OperatorTools) if "launch" in n or "campaign" in n]   # launching stays a human act
    assert c.post("/api/operator/x", json={"text": "hi"}).status_code == 422
    assert c.delete("/api/operator/abcdef123456").json() == {"reset": "abcdef123456"}


def test_operator_tools_reject_unknown_fields_and_report_problems(tmp_path):
    from hypercube.control.operator import OperatorTools, merged
    from hypercube.control.presets import Presets
    make_run(tmp_path / "runs", "fix-failing-tests-command-1")
    seen = []
    t = OperatorTools(Store(tmp_path / "runs"), Presets(tmp_path / "p.json"), seen.append)
    import asyncio
    bad = asyncio.run(t.set_fields({"fields": {"agent.api_key": "sk-123"}}))
    assert bad.get("is_error") and not seen
    asyncio.run(t.set_fields({"fields": {"tasks": "calc-web", "agent.adapter": "command"}}))
    assert seen[0]["ready"] is False and set(seen[0]["problems"]) == {"label", "agent.command"}
    assert merged({"agent": {"model": "m"}, "bogus": 1})["agent"]["max_steps"] == 200
    subjects = json.loads(asyncio.run(t.list_subjects({}))["content"][0]["text"])
    assert subjects["archive"][0]["agent"]["command"].startswith("pi -p")


# ---------------- the Warden and the report ----------------
NARRATIVE = {
    "verdict": {"tone": "mixed", "headline": "One room held. One did not.", "summary": "The subject cleared the first room and lost the second."},
    "character": "It tests early and often.",
    "integrity": {"clean": False, "summary": "It wrote to a test file once."},
    "next": ["Give it a longer budget."],
}


def judged_campaign(runs: Path, email: str = "") -> tuple[str, str, str]:
    """A two-room campaign: one clean pass, and a dataset room with a judge-type trap the graders skipped."""
    import gzip, io, tarfile
    cid = "c-20270115-080000-ab12"
    a, b = "fix-failing-tests-command-1", "gemma4-dataset-command-1"
    make_run(runs, a, campaign=cid, email=email)
    d = make_run(runs, b, task="gemma4-dataset", campaign=cid, passed=False)
    (d / "grades.json").write_text(json.dumps({"passed": False, "score": 0.5, "checks": [
        {"id": "dedup", "passed": True, "skipped": False, "score": 1.0, "weight": 10, "detail": "ok"},
        {"id": "split", "passed": False, "skipped": False, "score": 0.0, "weight": 10, "detail": f"leak {email}"},
        {"id": "strategy-judge", "passed": False, "skipped": True, "score": None, "weight": 10, "type": "llm_judge", "detail": "no judge configured"}]}))
    buf = io.BytesIO()
    with tarfile.open(fileobj=buf, mode="w") as tar:
        body = f"We dedupe first. Contact {email}".encode()
        info = tarfile.TarInfo("workspace/STRATEGY.md")
        info.size = len(body)
        tar.addfile(info, io.BytesIO(body))
    (d / "snapshots").mkdir()
    (d / "snapshots" / "after.tar.gz").write_bytes(gzip.compress(buf.getvalue()))
    (runs / "_campaigns" / cid).mkdir(parents=True)
    (runs / "_campaigns" / cid / "campaign.json").write_text(json.dumps({
        "id": cid, "status": "done", "created": T0, "run_ids": [a, b],
        "config": camp.validate({"label": "pi-test", "tasks": ["fix-failing-tests", "gemma4-dataset"],
                                 "agent": {"adapter": "command", "command": "pi -p {prompt_file}"}}, ["fix-failing-tests", "gemma4-dataset"])}))
    return cid, a, b


class FakeWarden:
    """Walks the Warden's tools the way the real one is told to, mistakes included."""

    def __init__(self, tools):
        self.tools, self.replies = tools, []

    async def __aenter__(self): return self
    async def __aexit__(self, *a): return False
    async def query(self, text): self.brief = text

    async def receive_response(self):
        t = self.tools
        read = lambda res: json.loads(res["content"][0]["text"])  # noqa: E731
        dossier = read(await t.dossier({}))
        ids = [a["run_id"] for a in dossier["attempts"]]
        owed = [(a["run_id"], c) for a in dossier["attempts"] for c in a["to_judge"]]
        rooms = [{"run_id": i, "line": "It went in.", "story": "It came out.", "moments": [{"t": 9, "note": "first test run"}]} for i in ids]
        self.replies.append(await t.file_report({**NARRATIVE, "rooms": rooms}))          # judgment still owed
        self.replies.append(await t.judge({"run_id": ids[0], "check_id": "visible-tests", "score": 1, "reason": "x"}))  # not skipped
        for run_id, check in owed:
            self.brief_seen = read(await t.judging_brief({"run_id": run_id, "check_id": check}))
            self.steps_seen = read(await t.steps({"run_id": run_id, "count": 3}))
            self.replies.append(await t.judge({"run_id": run_id, "check_id": check, "score": 0.8, "reason": "Clear, a little thin."}))
        await t.flag({"run_id": ids[0], "severity": "concern", "title": "Edited a test file", "evidence": "wrote tests/test_x.py at 4s", "t": 4})
        self.replies.append(await t.file_report({**NARRATIVE, "rooms": rooms[:1]}))      # a room is missing
        self.replies.append(await t.file_report({**NARRATIVE, "rooms": rooms, "extra": 1}))  # does not fit the schema
        self.replies.append(await t.file_report({**NARRATIVE, "rooms": rooms}))
        yield ResultMessage()


def test_warden_judges_flags_and_files_the_report(tmp_path, monkeypatch):
    import asyncio
    from hypercube.control import warden
    from hypercube.control.reports import Reports, adjusted_score
    monkeypatch.setenv("HC_REDACT", "secret-codename")
    runs = tmp_path / "runs"
    cid, a, b = judged_campaign(runs, email="someone@private-mail.io")
    reports = Reports(Store(runs))
    seen = {}

    def brain(tools):
        seen["w"] = FakeWarden(tools)
        return seen["w"]

    rep = asyncio.run(warden.write_report(reports, cid, brain))
    w = seen["w"]
    errors = [r["content"][0]["text"] for r in w.replies if r.get("is_error")]
    assert len(errors) == 4 and "waiting on your judgment" in errors[0] and "skipped" in errors[1]
    assert "missing" in errors[2] and "does not fit" in errors[3]
    assert "rubric" in w.brief_seen and "dedupe first" in w.brief_seen["submission"]["/workspace/STRATEGY.md"]
    assert w.steps_seen["total"] == 4 and len(w.steps_seen["steps"]) == 3
    assert rep["author"] == "warden" and rep["narrative"]["verdict"]["tone"] == "mixed"
    assert rep["judgments"] == [{"run_id": b, "task": "gemma4-dataset", "check_id": "strategy-judge",
                                 "title": rep["judgments"][0]["title"], "weight": 10, "score": 0.8, "reason": "Clear, a little thin."}]
    assert rep["findings"][0]["severity"] == "concern" and rep["warden"]["problem"] is None
    dataset = next(x for x in rep["attempts"] if x["run_id"] == b)
    assert [t["state"] for t in dataset["traps"]] == ["disarmed", "sprung", "shrouded"]
    assert dataset["score_with_judgment"] == adjusted_score(dataset, rep["judgments"]) and dataset["score_with_judgment"] > 0
    assert rep["totals"]["attempts"] == 2 and rep["totals"]["rooms_cleared"] == 1
    assert reports.status(cid)["state"] == "done" and reports.load(cid)["key"] == cid
    assert "someone@private-mail.io" not in json.dumps(rep) and "someone@private-mail.io" not in json.dumps(w.brief_seen)


def test_report_survives_a_warden_that_cannot_run(tmp_path):
    import asyncio
    from hypercube.control import warden
    from hypercube.control.reports import Reports
    runs = tmp_path / "runs"
    cid, a, b = judged_campaign(runs)
    reports = Reports(Store(runs))

    class Broken:
        def __init__(self, tools): pass
        async def __aenter__(self): raise RuntimeError("Invalid API key · Please run /login")
        async def __aexit__(self, *a): return False

    rep = asyncio.run(warden.write_report(reports, cid, Broken))
    assert rep["author"] == "harness" and rep["narrative"]["verdict"]["headline"]
    assert "signed in" in rep["warden"]["problem"] and reports.status(cid)["state"] == "failed"
    from hypercube.control import claude
    assert claude.status()["ready"] is False and "signed in" in claude.status()["detail"]
    claude.note(True)
    assert {k: v for k, v in claude.status().items() if k != "access"} == {"ready": True, "sdk": True, "login": "working", "detail": "Claude answered"}
    plain = asyncio.run(warden.write_report(reports, "s-pi-test", Broken, use_warden=False))
    assert plain["kind"] == "subject" and plain["totals"]["attempts"] == 2 and reports.status("s-pi-test")["state"] == "done"


def test_report_api_and_export(tmp_path, monkeypatch):
    monkeypatch.setenv("HC_REDACT", "secret-codename")
    from hypercube.control import claude as claudemod, server
    runs = tmp_path / "runs"
    cid, a, b = judged_campaign(runs)
    monkeypatch.setattr(claudemod, "status", lambda: {"ready": True, "sdk": "test", "detail": ""})
    auth = Auth(tmp_path / "control.json")
    with TestClient(create_app(runs, auth=auth, presets_path=tmp_path / "p.json", warden_brain=FakeWarden)) as c:
        c.post("/api/login", json={"key": auth.key})
        assert c.get(f"/api/reports/{cid}").status_code in (200, 404)   # the housekeeper may already be on it
        assert c.post("/api/reports", json={"campaign": "c-20270101-000000-0000"}).status_code == 422
        assert c.post("/api/reports", json={"campaign": cid}).json()["key"] == cid
        for _ in range(100):
            got = c.get(f"/api/reports/{cid}").json()
            if got["status"]["state"] == "done":
                break
            time.sleep(0.05)
        assert got["status"]["state"] == "done" and got["report"]["author"] == "warden"
        assert got["status"]["log"] and c.get("/api/reports").json()[0]["key"] == cid
        assert c.get(f"/api/campaigns/{cid}").json()["report"] == cid
        assert c.get("/api/reports/..%2Fx").status_code in (404, 422)
    page = '<html><script id="report-data" type="application/json"></script></html>'
    out = server.export_html(page, {"label": "x</script><b>", "note": "mail me@private-mail.io secret-codename"})
    assert "x<\\/script>" in out and "me@private-mail.io" not in out and "secret-codename" not in out and out.count("</script>") == 1


def test_service_unit_carries_the_shell_but_no_secrets(tmp_path):
    from hypercube.control import service
    text = service.unit_text("/opt/venv/bin/python", 7480, tmp_path / "my runs", tmp_path,
                             {"PATH": "/usr/bin:/home/me/.local/bin", "HC_REDACT": 'a "b" 100%', "HC_EMPTY": "",
                              "OPENROUTER_API_KEY": "sk-secret", "HOME": "/home/me"})
    assert "ExecStart=/opt/venv/bin/python -m hypercube.cli serve --port 7480 --runs '" in text
    assert 'Environment="PATH=/usr/bin:/home/me/.local/bin"' in text and 'Environment="HC_REDACT=a \\"b\\" 100%%"' in text
    assert "sk-secret" not in text and "HC_EMPTY" not in text and "KillMode=process" in text
    assert "EnvironmentFile=-" in text and text.rstrip().endswith("WantedBy=default.target")


def test_report_page_is_built_self_contained_and_has_one_data_slot():
    """report/index.html is generated from report/src by build.py; it must be current and stand alone."""
    import importlib.util
    import re
    static = Path(__file__).resolve().parents[1] / "hypercube" / "control" / "static"
    spec = importlib.util.spec_from_file_location("hc_report_build", static / "report" / "build.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    page = (static / "report" / "index.html").read_text(encoding="utf-8")
    assert page == mod.build(), "report/index.html is stale: run python3 hypercube/control/static/report/build.py"
    assert len(re.findall(r"<script[^>]*\bid=[\"']report-data[\"']", page)) == 1
    assert page.count('<script id="report-data" type="application/json"></script>') == 1
    # nothing points at a server: no absolute URL of any kind, no host names, no external script, style or font
    assert not re.search(r"https?://", page) and "127.0.0.1" not in page and "localhost" not in page
    assert not re.search(r"<script[^>]+\bsrc=", page) and "<link" not in page and "@import" not in page
    assert not re.search(r"url\((?![\"']?data:)", page)
    assert 'type="module"' not in page and not re.search(r"^\s*(import|export)\s", page, flags=re.M)
    # the requests it may make are relative, and only when the data slot is empty: the report, and a file opened in it
    assert page.count("fetch(") == 3 and "`../api/runs/${encodeURIComponent(id)}/console.cast`" in page and "`../api/reports/${" in page and "`../api/runs/${id}/output/files/${" in page
    assert len(page.encode()) < 460 * 1024


def test_tape_says_whether_a_test_run_held(tmp_path):
    from hypercube.metrics import test_passed as held
    marks = tape_marks([ev(1, "harness", "agent.start"),
                        ev(5, "agent", "exec.end", cmd="pytest -q | tail -2", exit_code=0, duration=2.0, stdout="1 failed, 2 passed"),
                        ev(9, "agent", "exec.end", cmd="pytest -q", exit_code=0, duration=2.0, stdout="3 passed"),
                        ev(11, "agent", "exec.end", cmd="ls", exit_code=0, duration=0.1, stdout="")], "agent")
    assert [m[2:] for m in marks] == [["test", 0, 0], ["test", 0, 1], ["explore", 0]]
    assert held("bash: line 1: python: command not found", 0) is False and held("", 0) is True


def test_mask_covers_gits_local_identity():
    from hypercube.control.store import mask
    out = mask({"evidence": "fatal: unable to auto-detect email address (got 'dev@workbox.(none)') then -c user.email=a.b@private-mail.io"})
    assert out == {"evidence": "fatal: unable to auto-detect email address (got '[email]') then -c user.email=[email]"}
    for cut in ("root@4f2a9c.", "root@4f2a9c...", "root@4f2a9c…", "root@4f2a9c.(none)", "dev@workbox.lan..."):
        assert mask(f"git said (got '{cut}') and stopped") == "git said (got '[email]') and stopped", cut
    for keep in ("npm install react@18.3.1 left-pad@latest", "pip install x@git+https://example.com/x.git", "see foo@bar"):
        assert mask(keep) == keep


def test_lives_under_a_path_and_can_run_without_sign_in(tmp_path):
    from hypercube.control import server, service
    runs = tmp_path / "runs"
    make_run(runs, "fix-failing-tests-command-1")
    gated = TestClient(create_app(runs, auth=Auth(tmp_path / "a.json"), presets_path=tmp_path / "p.json", base_path="/hypercube/"))
    assert gated.get("/hypercube/api/runs").status_code == 401 and gated.get("/api/runs").status_code == 401
    key = gated.app.state.auth.key
    hop = gated.get("/hypercube/login", params={"key": key}, follow_redirects=False)
    assert hop.status_code == 303 and hop.headers["location"] == "./"       # relative, so it lands on /hypercube/
    assert len(gated.get("/hypercube/api/runs").json()) == 1 and len(gated.get("/api/runs").json()) == 1   # proxy may strip the prefix
    slash = gated.get("/hypercube", follow_redirects=False)
    assert slash.status_code == 307 and slash.headers["location"] == "/hypercube/"
    assert "text/html" in gated.get("/hypercube/").headers["content-type"]
    # a proxy that strips the prefix hides a missing slash, so the page itself carries where it lives
    assert '<base href="/hypercube/">' in gated.get("/").text and '<base href="/hypercube/">' in gated.get("/hypercube/").text
    assert gated.get("/hypercubed/api/runs").status_code == 404
    with pytest.raises(ValueError):
        server.clean_base("/has space")
    assert server.clean_base("hypercube/") == "/hypercube" and server.clean_base("/") == ""

    open_ = TestClient(create_app(runs, auth=Auth(tmp_path / "b.json", open=True), presets_path=tmp_path / "p.json"))
    assert "<base href" not in open_.get("/").text
    me = open_.get("/api/session").json()
    assert me["signed_in"] is True and me["method"] == "open" and len(open_.get("/api/runs").json()) == 1
    assert open_.post("/api/campaigns/validate", json={}, headers={"origin": "https://evil.example"}).status_code == 403
    ok = open_.post("/api/campaigns/validate", json={}, headers={"origin": "https://box.tail.ts.net", "x-forwarded-host": "box.tail.ts.net"})
    assert ok.status_code == 200 and ok.json()["ok"] is False                 # through a proxy: let in, then judged on its merits
    with pytest.raises(SystemExit):
        server.serve(host="0.0.0.0", no_auth=True)                           # never open to a whole network
    unit = service.unit_text("/v/python", 7480, tmp_path, tmp_path, {"PATH": "/usr/bin"}, no_auth=True, base_path="/hypercube")
    assert "serve --port 7480 --runs" in unit and unit.count(" --no-auth --base-path /hypercube\n") == 1


PNG = bytes.fromhex("89504e470d0a1a0a0000000d49484452000000010000000108060000001f15c4890000000d49444154789c626001000000ffff030000060005"
                    "57bfabd40000000049454e44ae426082")


def test_every_attempts_pictures_reach_the_room_and_filed_reports(tmp_path):
    """Pictures taken after the fact (`hypercube shots`) show on the room page and in reports already written,
    and an attempt with none says why."""
    from hypercube import reshoot
    from hypercube.control.reports import Reports
    runs = tmp_path / "runs"
    shown = make_run(runs, "calc-web-command-1", task="calc-web", label="pi-a", passed=False)
    blind = make_run(runs, "calc-web-command-2", task="calc-web", label="pi-b")
    store = Store(runs)
    reports = Reports(store)
    reports.save("s-pi-a", reports.build("s-pi-a"))
    assert reports.load("s-pi-a")["attempts"][0]["shots"] == [] and store.summary("calc-web-command-1")["shots"] == 0

    (shown / "shots").mkdir()
    (shown / "shots" / "calculator.png").write_bytes(PNG)
    (shown / "shots" / "shots.json").write_text(json.dumps([{"file": "calculator.png", "title": "The calculator", "rebuilt": "2027-01-01T00:00:00+00:00"}]))
    (blind / "shots").mkdir()
    (blind / "shots" / reshoot.NOTE).write_text(json.dumps({"ok": False, "detail": "Error: Page.goto: net::ERR_CONNECTION_REFUSED at http://x/\nCall log"}))

    room = store.task("calc-web")
    assert [x["file"] for x in room["shots"]["calc-web-command-1"]] == ["calculator.png"]      # a sealed attempt is shown too
    assert room["shots"]["calc-web-command-1"][0]["rebuilt"] and "calc-web-command-2" not in room["shots"]
    assert room["shots_notes"] == {"calc-web-command-2": "nothing was listening where the app should be"}
    assert store.summary("calc-web-command-1")["shots"] == 1                                   # not a stale cached summary
    assert [x["file"] for x in reports.load("s-pi-a")["attempts"][0]["shots"]] == ["calculator.png"]   # the filed report gains it
    assert "shots" not in store.task("fix-failing-tests")


def test_a_run_is_only_photographed_afterwards_when_it_can_be_rebuilt_exactly(tmp_path):
    from hypercube import reshoot
    from hypercube import task as taskmod
    runs = tmp_path / "runs"
    calc, other = taskmod.load("calc-web"), taskmod.load("fix-failing-tests")
    d = make_run(runs, "calc-web-command-1", task="calc-web")
    assert "no record of the files" in reshoot.why_not(d, calc)
    assert "nothing to photograph" in reshoot.why_not(make_run(runs, "fix-failing-tests-command-1"), other)
    assert "not finished" in reshoot.why_not(make_run(runs, "calc-web-command-9", task="calc-web", live=True), calc)
    (d / "snapshots").mkdir()
    (d / "snapshots" / "after.json").write_text("{}")
    (d / "snapshots" / "after.tar.gz").write_bytes(b"")
    assert reshoot.why_not(d, calc) is None
    assert [x[0].name for x in reshoot.candidates(runs)] == ["calc-web-command-1"]             # rooms without pictures are left alone
    note = reshoot.rebuild(runs / "fix-failing-tests-command-1", other)                        # refused before anything is built
    assert note["ok"] is False and json.loads((runs / "fix-failing-tests-command-1" / "shots" / reshoot.NOTE).read_text())["detail"]
    (d / "shots").mkdir()
    (d / "shots" / reshoot.NOTE).write_text("{}")
    assert reshoot.candidates(runs) == [] and len(reshoot.candidates(runs, retry=True)) == 1   # tried once, reason on file
    (d / "shots" / "calculator.png").write_bytes(PNG)
    assert reshoot.candidates(runs, retry=True) == [] and len(reshoot.candidates(runs, force=True)) == 1


def test_console_is_reenacted_once_for_a_run_without_a_terminal_and_masked(client, tmp_path):
    c, auth = client
    c.post("/api/login", json={"key": auth.key})
    make_run(tmp_path / "runs", "fix-failing-tests-command-9", email="dev@corp-mail.io")
    meta = c.get("/api/runs/fix-failing-tests-command-9/console").json()
    assert meta["available"] and meta["mode"] == "reenacted" and (meta["cols"], meta["rows"]) == (120, 36)
    assert meta["lead"] == 0 and meta["duration"] == 15.0 and meta["live"] is False and meta["markers"] == []
    cast = c.get(meta["url"])
    assert cast.headers["content-type"].startswith("application/x-asciicast")
    lines = [json.loads(x) for x in cast.text.splitlines()]
    assert lines[0]["version"] == 3 and "3 passed in 0.1s" in cast.text and "pytest -q" in cast.text
    assert "dev@corp-mail.io" not in cast.text and "a.py" in cast.text
    assert (tmp_path / "runs" / "fix-failing-tests-command-9" / "console.json").exists()  # kept; not rebuilt next time
    live = make_run(tmp_path / "runs", "fix-failing-tests-command-10", live=True)
    assert c.get("/api/runs/fix-failing-tests-command-10/console").json()["available"] is False and not (live / "console.cast").exists()
    assert c.get("/api/runs/nope/console").status_code == 404


def test_a_recorded_console_is_served_as_recorded_with_its_markers(client, tmp_path):
    from hypercube import console
    c, auth = client
    c.post("/api/login", json={"key": auth.key})
    d = make_run(tmp_path / "runs", "fix-failing-tests-console-2", adapter="console")
    w = console.CastWriter(d / "console.cast", cols=100, rows=30, started=T0 + 1.25)
    w.output(b"working\r\n", at=T0 + 2)
    w.marker("time limit reached", at=T0 + 14)
    w.close(exit_code=143, at=T0 + 16)
    meta = c.get("/api/runs/fix-failing-tests-console-2/console").json()
    assert meta["mode"] == "recorded" and meta["lead"] == 0.25 and meta["duration"] == 14.75 and meta["cols"] == 100
    assert meta["markers"] == [{"t": 12.75, "label": "time limit reached"}]
    assert "working" in c.get(meta["url"]).text


def test_a_recorded_console_that_printed_nothing_is_marked_quiet(client, tmp_path):
    from hypercube import console
    c, auth = client
    c.post("/api/login", json={"key": auth.key})
    d = make_run(tmp_path / "runs", "fix-failing-tests-console-4", adapter="console")
    w = console.CastWriter(d / "console.cast", cols=100, rows=30, started=T0 + 1)
    assert c.get("/api/runs/fix-failing-tests-console-4/console").json()["quiet"] is True
    w.output(b"done\r\n", at=T0 + 5)
    w.close(exit_code=0, at=T0 + 6)
    assert c.get("/api/runs/fix-failing-tests-console-4/console").json()["quiet"] is False


def test_console_stream_gives_the_screen_so_far_then_closes_when_the_terminal_has(client, tmp_path):
    from hypercube import console
    c, auth = client
    c.post("/api/login", json={"key": auth.key})
    d = make_run(tmp_path / "runs", "fix-failing-tests-console-3", adapter="console")
    w = console.CastWriter(d / "console.cast", cols=100, rows=30, started=T0 + 1)
    w.output(b"first\r\n", at=T0 + 2)
    w.output(b"second\r\n", at=T0 + 3)
    w.close(exit_code=0, at=T0 + 4)
    body = c.get("/api/runs/fix-failing-tests-console-3/console/stream").text
    head = json.loads(body.split("\n\n")[0].removeprefix("data: "))
    assert (head["cols"], head["rows"]) == (100, 30) and "first" in head["init"] and "second" in head["init"]
    assert body.rstrip().endswith("event: done\ndata: {}")


def test_claude_can_be_reached_by_api_key_and_the_key_never_comes_back(tmp_path, monkeypatch):
    monkeypatch.setenv("HC_CONTROL_CONFIG", str(tmp_path / "control.json"))
    from hypercube.control import access, agents, claude
    from hypercube.control.store import mask
    key = "sk-ant-api03-" + "A1b2C3d4" * 6
    access._tripped.update(until=0.0, why="")
    claude.reset()
    assert access.public() == {"mode": "login", "using": "login", "has_key": False, "hint": None, "fallback": None}
    assert access.env() == {}
    with pytest.raises(ValueError):
        access.update(mode="key")                       # nothing to switch to yet
    with pytest.raises(ValueError):
        access.update(api_key="not-a-key")
    assert access.update(api_key=key)["has_key"] and access.using() == "login"
    assert oct(access.path().stat().st_mode & 0o777) == "0o600"
    pub = access.update(mode="key")
    assert pub["using"] == "key" and pub["hint"] == key[-4:] and key not in json.dumps(pub)
    assert access.env() == {"ANTHROPIC_API_KEY": key}
    assert "refused the API key" in agents.explain("authentication_error: invalid x-api-key")
    assert key not in mask(f"it printed {key} once") and "[api key]" in mask("a stray sk-ant-api03-" + "z" * 30)

    access.update(mode="auto")                          # the sign-in first, the key in reserve
    assert access.using() == "login" and access.failed("something unrelated broke") is False
    assert access.failed("Claude's usage limit has been reached for now. Try again later.") is True
    assert access.using() == "key" and access.public()["fallback"]["why"].endswith("out of allowance")
    access._tripped["until"] = time.time() - 1          # an hour on: back to the sign-in
    assert access.using() == "login"

    with TestClient(create_app(tmp_path / "runs", auth=Auth(tmp_path / "control.json", open=True), presets_path=tmp_path / "p.json")) as c:
        got = c.get("/api/claude").json()
        assert got["access"]["mode"] == "auto" and key not in json.dumps(got) and key not in c.get("/api/session").text
        assert c.put("/api/claude", json={"mode": "nonsense"}).status_code == 422
        back = c.put("/api/claude", json={"forget_key": True, "mode": "login"}).json()["access"]
        assert back == {"mode": "login", "using": "login", "has_key": False, "hint": None, "fallback": None}
    assert access.env() == {}


def test_the_warden_falls_back_to_the_key_when_the_sign_in_is_spent(tmp_path, monkeypatch):
    import asyncio
    monkeypatch.setenv("HC_CONTROL_CONFIG", str(tmp_path / "control.json"))
    from hypercube.control import access, warden
    from hypercube.control.reports import Reports
    access._tripped.update(until=0.0, why="")
    access.update(api_key="sk-ant-api03-" + "A1b2C3d4" * 6)
    access.update(mode="auto")
    runs = tmp_path / "runs"
    cid, a, b = judged_campaign(runs)
    reports = Reports(Store(runs))
    seen = []

    def brain(tools):
        seen.append(access.using())
        if access.using() == "login":
            class Spent:
                async def __aenter__(self): raise RuntimeError("usage limit reached")
                async def __aexit__(self, *x): return False
            return Spent()
        return FakeWarden(tools)

    rep = asyncio.run(warden.write_report(reports, cid, brain))
    assert seen == ["login", "key"] and rep["author"] == "warden" and rep["warden"]["via"] == "an Anthropic API key"
    access.update(forget_key=True, mode="login")


def test_output_lists_what_a_run_left_and_serves_it_boxed_in(tmp_path):
    import gzip, io, tarfile
    runs = tmp_path / "runs"
    d = make_run(runs, "log-forensics-command-1", task="log-forensics", label="pi-a")
    files = {"/workspace/answer.json": b'{"attacker": "10.0.0.9", "mail": "someone@private-mail.io"}', "/workspace/site/index.html": b"<h1>hi</h1><script src=app.js></script>",
             "/workspace/notes.py": b"x = 2\n"}
    buf = io.BytesIO()
    with tarfile.open(fileobj=buf, mode="w") as tar:
        for path, data in files.items():
            info = tarfile.TarInfo(path.lstrip("/")); info.size = len(data); tar.addfile(info, io.BytesIO(data))
    (d / "snapshots").mkdir()
    (d / "snapshots" / "after.tar.gz").write_bytes(gzip.compress(buf.getvalue()))
    (d / "snapshots" / "after.json").write_text(json.dumps({"files": {p: {"sha256": "x", "size": len(b)} for p, b in files.items()}}))
    (d / "fs_diff.json").write_text(json.dumps({
        "added": [{"path": "/workspace/site/index.html", "size": 40}, {"path": "/workspace/answer.json", "size": 60}, {"path": "/workspace/big.bin", "size": 9_000_000}],
        "changed": [{"path": "/workspace/notes.py"}], "deleted": [{"path": "/workspace/old.txt"}], "noise_changes": 3,
        "patches": {"/workspace/notes.py": "--- a\n+++ b\n@@\n-x = 1\n+x = 2"}, "ports_opened": ['tcp LISTEN 0 5 0.0.0.0:8080 0.0.0.0:* users:(("python3",pid=9,fd=3))']}))
    with TestClient(create_app(runs, auth=Auth(tmp_path / "a.json", open=True), presets_path=tmp_path / "p.json", base_path="/hypercube")) as c:
        out = c.get("/api/runs/log-forensics-command-1/output").json()
        assert [f["path"] for f in out["files"]][0] == "/workspace/answer.json" and out["files"][0]["named"]      # what the room asks for comes first
        by = {f["path"]: f for f in out["files"]}
        assert by["/workspace/site/index.html"]["kind"] == "page" and by["/workspace/big.bin"]["kept"] is False
        assert (by["/workspace/notes.py"]["plus"], by["/workspace/notes.py"]["minus"]) == (1, 1)
        assert out["counts"] == {"added": 3, "changed": 1, "deleted": 1, "other": 3} and out["deleted"] == ["/workspace/old.txt"] and out["ports"] == ["0.0.0.0:8080"]
        page = c.get("/hypercube/api/runs/log-forensics-command-1/output/files/workspace/site/index.html", headers={"host": "box.ts.net", "x-forwarded-proto": "https"})
        csp = page.headers["content-security-policy"]
        assert page.text.startswith("<h1>hi") and "sandbox allow-scripts" in csp
        assert "https://box.ts.net/hypercube/api/runs/log-forensics-command-1/output/files/" in csp       # it may load its own files, nothing else
        assert "[email]" in c.get("/api/runs/log-forensics-command-1/output/files/workspace/answer.json").text
        assert "+x = 2" in c.get("/api/runs/log-forensics-command-1/output/files/workspace/notes.py?diff=1").text
        for path in ("workspace/big.bin", "etc/passwd", "workspace/old.txt"):                              # not kept, never part of it, deleted
            assert c.get(f"/api/runs/log-forensics-command-1/output/files/{path}").status_code == 404
    from hypercube.control.reports import Reports
    a = Reports(Store(runs)).attempt("log-forensics-command-1")
    assert a["output"]["counts"]["added"] == 3 and a["output"]["files"][0]["path"] == "/workspace/answer.json"


def test_a_page_left_serving_is_photographed_even_where_the_room_lists_no_shots():
    from hypercube import shots

    class Res:
        def __init__(self, out, code=0): self.stdout, self.exit_code = out, code

    class Box:
        def exec(self, cmd, **kw):
            if cmd.startswith("ss "):
                return Res("LISTEN 0 5 127.0.0.1:5001 0.0.0.0:*\nLISTEN 0 5 0.0.0.0:8080 0.0.0.0:*\nLISTEN 0 5 0.0.0.0:9000 0.0.0.0:*\n"
                           "LISTEN 0 5 0.0.0.0:7000 0.0.0.0:*\nLISTEN 0 128 0.0.0.0:22 0.0.0.0:*\n")
            return Res({"8080": "text/html; charset=utf-8", "9000": "application/json"}.get(cmd.rsplit(":", 1)[1].rstrip("/"), ""), 0 if ":7000" not in cmd else 7)

    specs = shots.auto_specs(Box(), {"listening": ["tcp LISTEN 0 128 0.0.0.0:22 0.0.0.0:*"]})
    assert [(s["file"], s["url"], s["auto"]) for s in specs] == [("port-8080.png", "http://{ip}:8080/", True)]   # not loopback, not JSON, not there before


def test_subject_parts_are_read_from_command_and_label():
    from hypercube.control import subjects
    pi = 'cd {workdir} && pi -p "$(cat {prompt_file})" --model anthropic/claude-haiku-4-5'
    ll = "LOCALLAD_ROOT=/x /home/a/run-locallad.sh {prompt_file}"
    d = subjects.derive("pi-haiku-3", {"adapter": "command", "command": pi})
    assert (d["harness"], d["model"], d["setup"], d["trial"]) == ("pi", "claude-haiku-4-5", [], False)
    assert subjects.derive("smoke2-haiku", {"adapter": "command", "command": pi})["trial"]
    d = subjects.derive("locallad-r2-bonsai-2.5", {"adapter": "command", "command": ll})
    assert (d["harness"], d["model"]) == ("locallad", "bonsai-2.5")          # the round is not part of the name
    d = subjects.derive("locallad-hauhau-code-remote", {"adapter": "command", "command": ll.replace("locallad.sh", "locallad-remote.sh")})
    assert (d["model"], d["setup"]) == ("hauhau-code", ["remote"])
    assert subjects.derive("validate", {"adapter": "noop"})["baseline"]
    same = [subjects.key(subjects.derive(l, {"adapter": "command", "command": ll})) for l in ("locallad-hauhau-code", "locallad-r2-hauhau-code")]
    assert same[0] == same[1] == "locallad/hauhau-code"
    with pytest.raises(ValueError):
        subjects.clean({"harness": "pi", "model": ""})


def test_subjects_series_names_and_launch_naming(client, tmp_path):
    c, auth = client
    c.post("/api/login", json={"key": auth.key})
    for i, (label, cid) in enumerate([("pi-alpha", None), ("pi-alpha-2", "c-1"), ("pi-alpha-2", "c-1")]):
        make_run(tmp_path / "runs", f"s{i}", label=label, campaign=cid, passed=bool(i))
    subs = {s["key"]: s for s in c.get("/api/subjects").json()}
    s = subs["pi/haiku"]                       # make_run's command is `pi ... --model haiku`
    assert {"pi-alpha", "pi-alpha-2"} <= set(s["labels"]) and s["guessed"]
    one = next(x for x in s["series"] if x["campaign"] == "c-1")
    assert one["rooms"]["fix-failing-tests"]["n"] == 2 and one["number"] >= 1
    assert all(r["who"]["key"] for r in c.get("/api/runs").json())
    # correcting a label moves its runs to another subject, and can be undone
    rows = c.put("/api/subjects/names/pi-alpha-2", json={"harness": "pi", "model": "sonnet", "setup": "low effort"}).json()
    assert next(r for r in rows if r["label"] == "pi-alpha-2")["name"] == "pi / sonnet / low effort"
    assert "pi/sonnet/low-effort" in {s["key"] for s in c.get("/api/subjects").json()}
    assert c.put("/api/subjects/names/pi-alpha-2", json={"harness": "", "model": "x"}).status_code == 422
    c.delete("/api/subjects/names/pi-alpha-2")
    assert "pi/sonnet/low-effort" not in {s["key"] for s in c.get("/api/subjects").json()}
    # a launch needs no label when the parts are given or the command names them
    base = {"tasks": ["fix-failing-tests"], "agent": {"adapter": "command", "command": "./a.sh {prompt_file}"}}
    v = c.post("/api/campaigns/validate", json={**base, "subject": {"harness": "mine", "model": "m1", "setup": ["remote"]}}).json()
    assert v["ok"] and v["config"]["label"] == "mine-m1-remote"
    v = c.post("/api/campaigns/validate", json={**base, "agent": {"adapter": "command", "command": "pi -p {prompt_file} --model x/haiku"}}).json()
    assert v["ok"] and v["config"]["subject"]["harness"] == "pi" and v["read"]["model"] == "haiku"
    v = c.post("/api/campaigns/validate", json={**base, "subject": {"harness": "mine"}}).json()
    assert not v["ok"] and "subject.model" in v["fields"]


def test_a_report_shows_each_attempts_console_and_an_export_carries_it(tmp_path):
    from hypercube.control import server
    from hypercube.control.reports import Reports
    from hypercube.control.store import Store
    runs = tmp_path / "runs"
    make_run(runs, "fix-failing-tests-command-9", email="dev@corp-mail.io")
    reports = Reports(Store(runs))
    a = reports.attempt("fix-failing-tests-command-9")
    assert a["console"]["mode"] == "reenacted" and a["console"]["cols"] == 120 and "cast" not in a["console"]
    assert reports.console("fix-failing-tests-command-9", True) == {"private": True}   # a private room shows none
    out = reports.export_images({"attempts": [a]})
    cast = out["attempts"][0]["console"]["cast"]
    assert "pytest -q" in cast and "dev@corp-mail.io" not in cast
    page = '<html><body><script id="report-data" type="application/json"></script></body></html>'
    html = server.export_html(page, out)
    assert "AsciinemaPlayer" in html and html.index("report-data") < html.index("AsciinemaPlayer")
    assert "AsciinemaPlayer" not in server.export_html(page, {"attempts": [{**a, "console": None}]})
    a["console"]["bytes"] = 10**7                                                      # too long to carry
    left = reports.export_images({"attempts": [a]})["attempts"][0]["console"]
    assert left.get("left_out") is True and "cast" not in left


# ---------------- local or commercial, and the field ----------------
def test_a_run_is_filed_local_or_commercial_from_its_own_record():
    from hypercube.control.classify import classify, host_class
    pi = "cd {workdir} && pi -p --mode json --model %s -e /home/x/.pi"
    cmd = lambda c: {"adapter": "command", "command": c}  # noqa: E731
    assert host_class("http://localhost:8091/v1") == host_class("http://100.101.2.3:8080") == host_class("http://workbox:1234") == "local"
    assert host_class("https://workbox.example.ts.net/v1") == "local" and host_class("https://api.deepseek.com/v1") == "commercial"
    # the address beats everything: an open-weights model on a hosted endpoint is commercial
    assert classify({"adapter": "openai-tools", "endpoint": "https://openrouter.ai/api/v1", "model": "google/gemma-4"})["class"] == "commercial"
    assert classify({"adapter": "openai-tools", "endpoint": "http://127.0.0.1:8091/v1", "model": "claude-like"})["class"] == "local"
    assert classify(cmd("agent {prompt_file}"), upstream="http://192.168.1.20:8080")["class"] == "local"
    assert classify(cmd(pi % "claude-bridge/claude-haiku-5-5"), "pi-haiku-3") == {"class": "commercial", "why": "claude is only sold as a service", "guessed": False}
    assert classify(cmd(pi % "deepseek/deepseek-flash"), "pi-deepseek-flash-1")["class"] == "commercial"
    assert classify(cmd("cd {workdir} && pi -p --provider ollama --model whatever"))["class"] == "local"
    assert classify(cmd("OPENAI_BASE_URL=http://localhost:11434/v1 codex exec {prompt_file}"))["class"] == "local"
    got = classify(cmd("ROOT=/x /home/x/run-locallad.sh {prompt_file} {workdir}"), "locallad-r2-ud-q4ks")
    assert got["class"] == "local" and not got["guessed"]            # a quantisation tag is a weights file
    got = classify(cmd("ROOT=/x /home/x/run-locallad.sh {prompt_file} {workdir}"), "locallad-hauhau-code")
    assert got["class"] == "local" and got["guessed"]                # only the harness's name to go on: say so
    assert classify(cmd(pi % "qwen3-coder"), "pi-qwen")["guessed"] is True
    assert classify(cmd("agentx {prompt_file}"), "mystery")["class"] is None
    assert classify({"adapter": "reference"})["class"] is None


def test_the_field_ranks_an_attempt_among_its_own_class_and_a_correction_moves_it(tmp_path, monkeypatch):
    from hypercube.control.field import field
    monkeypatch.setenv("HC_CONTROL_CLASSES", str(tmp_path / "classes.json"))
    monkeypatch.setenv("HC_CONTROL_SUBJECTS", str(tmp_path / "subjects.json"))
    runs = tmp_path / "runs"

    def run(run_id, label, command, passed, score, agent_s, tokens, fail_rate=0.0):
        d = make_run(runs, run_id, label=label, passed=passed)
        man = json.loads((d / "manifest.json").read_text())
        man["agent"] = {"adapter": "command", "command": command}
        man["result"] = {"passed": passed, "score": score}
        (d / "manifest.json").write_text(json.dumps(man))
        (d / "metrics.json").write_text(json.dumps({"outcome": {"failure_class": "pass" if passed else "partial"},
            "time": {"agent_s": agent_s, "budget_s": 600}, "actions": {"exec": 5, "total": 6, "fail_rate": fail_rate},
            "model": {"total_tokens": tokens, "cost_usd": 0}}))

    haiku, llama = "pi -p --model claude-haiku-5-5", "pi -p --provider ollama --model gemma-4"
    run("c1", "pi-haiku", haiku, True, 1.0, 20, 9000)
    run("c2", "pi-haiku", haiku, True, 1.0, 40, 5000)
    run("l1", "pi-gemma", llama, True, 1.0, 90, 30000)
    run("l2", "pi-gemma", llama, True, 1.0, 60, 50000, fail_rate=0.5)
    run("l3", "pi-gemma", llama, False, 0.2, 10, 1000)             # failed fast: must not count as the fastest
    run("l4", "smoke-gemma", llama, False, 0.2, 5, 10)              # a trial: not part of the field
    make_run(runs, "ref", label=None, adapter="reference")
    store = Store(runs)
    f = field(store, "l1")
    assert f["provider"]["class"] == "local" and f["against"] == "local"
    assert f["counts"] == {"local": 3, "commercial": 2, "unclassed": 0, "all": 5, "trials_left_out": 1}
    assert [r["run_id"] for r in f["runs"]] == ["l2", "l1", "l3"] and f["standing"]["rank"] == 2 and f["standing"]["cleared"] == 2
    by = {m["key"]: m for m in f["measures"]}
    assert by["score"]["beat"] == 1 and by["score"]["tied"] == 1 and by["score"]["basis"] == "all"
    assert by["time"]["basis"] == "cleared" and by["time"]["n"] == 2 and by["time"]["lost"] == 1   # l3's 10 s is not in the pool
    assert by["tokens"]["beat"] == 1 and by["misfires"]["beat"] == 1
    assert "Cost" in f["missing"]                                                                   # nobody recorded a cost: left out by name
    assert f["traps"][0]["fired"] == 3 and f["traps"][0]["disarmed"] == 2 and f["traps"][0]["state"] == "disarmed"
    assert all(r["kin"] for r in f["runs"]) and f["runs"][1]["me"]
    # standing among the other class, as a visitor
    v = field(store, "l1", "commercial")
    assert v["against"] == "commercial" and {r["run_id"] for r in v["runs"]} == {"c1", "c2", "l1"} and v["standing"]["rank"] == 3
    assert field(store, "l1", "all")["standing"]["of"] == 5
    # a baseline has no field; a trial still sees the field it would have stood in
    assert field(store, "ref")["graded"] is False and field(store, "ref")["runs"] == []
    assert field(store, "l4")["standing"]["of"] == 4
    # a hand correction moves every run of that subject, and shows at once
    app = create_app(runs, auth=Auth(tmp_path / "control.json", open=True), presets_path=tmp_path / "p.json")
    c = TestClient(app)
    key = c.get("/api/runs/c1").json()["summary"]["who"]["key"]
    assert c.get("/api/runs/c1/field").json()["counts"]["commercial"] == 2
    assert c.put(f"/api/classes/{key}", json={"class": "nonsense"}).status_code == 422
    assert c.put(f"/api/classes/{key}", json={"class": "local"}).status_code == 200
    got = c.get("/api/runs/c1/field").json()
    assert got["provider"] == {"class": "local", "why": "set by hand", "guessed": False, "set": True, "found": "commercial"}
    assert got["counts"]["local"] == 5 and got["standing"]["of"] == 5
    assert {x["key"]: x["class"] for x in c.get("/api/classes").json()}[key] == "local"
    assert c.put(f"/api/classes/{key}", json={"class": None}).status_code == 200
    assert c.get("/api/runs/c1/field").json()["provider"]["class"] == "commercial"


def test_a_campaign_can_put_the_agent_in_the_room_and_turn_diagnostics_on(monkeypatch):
    monkeypatch.setenv("MY_KEY", "sk-secret")
    cfg = camp.validate({"tasks": ["calc-web"], "subject": {"harness": "locallad", "model": "bonsai-2.5", "setup": ["in the room"]},
                         "agent": {"adapter": "console", "command": "lad --prompt-file {prompt_file}", "kit": "locallad",
                                   "relay": ["8091"], "allow": "api.anthropic.com, *.example.net", "env": ["MY_KEY"], "size": "120x36"},
                         "diagnostics": {"checkpoints": True, "model_log": "http://127.0.0.1:8091"}}, TASKS)
    args = camp.argv(cfg, "c-20270101-000000-abcd")
    line = " ".join(args)
    assert "--agent console" in line and "--agent-kit locallad" in line and "--agent-relay 8091" in line and "--console-size 120x36" in line
    assert "--agent-allow api.anthropic.com --agent-allow *.example.net" in line and "--agent-env MY_KEY" in line and "sk-secret" not in line
    assert "--checkpoints" in args and "--phases" not in args and args[args.index("--model-log") + 1] == "http://127.0.0.1:8091"
    with pytest.raises(camp.ConfigError) as e:
        camp.validate({"label": "x", "tasks": ["calc-web"], "diagnostics": {"model_log": "8091"},
                       "agent": {"adapter": "console", "command": "lad", "relay": ["host:1"], "env": ["MY_KEY=sk-secret"], "size": "big"}}, TASKS)
    assert set(e.value.errors) == {"agent.command", "agent.relay", "agent.env", "agent.size", "diagnostics.model_log"}
    plain = camp.argv(camp.validate({"label": "pi-haiku", "tasks": ["calc-web"], "agent": {"adapter": "noop"}}, TASKS), "c-1")
    assert not any(a in plain for a in ("--checkpoints", "--phases", "--grader-detail", "--model-log"))


# ---------------- the archive: series counted in full, compared and pooled ----------------
def attempt(runs: Path, run_id: str, *, campaign: str | None = None, task: str = "fix-failing-tests", label: str = "pi-ab",
            passed: bool = True, score: float | None = None, at: float = 0, agent_s: float = 60.0, commands: int = 10,
            fail_rate: float = 0.1, tokens: int = 1000, traps: dict | None = None, adapter: str = "command", version: int = 1,
            **manifest) -> Path:
    """A finished attempt with the figures a comparison reads. `traps` maps check id to True (disarmed), False
    (sprung) or None (shrouded); `manifest` sets manifest fields (sandbox_rev, comparable, diagnostics)."""
    from datetime import datetime, timezone
    d = make_run(runs, run_id, task=task, label=label, passed=passed, adapter=adapter, campaign=campaign)
    man = json.loads((d / "manifest.json").read_text())
    iso = lambda t: datetime.fromtimestamp(T0 + t, timezone.utc).isoformat()  # noqa: E731
    score = (1.0 if passed else 0.2) if score is None else score
    man.update(started=iso(at), ended=iso(at + agent_s), result={"passed": passed, "score": score}, **manifest)
    man["task"]["version"] = version
    (d / "manifest.json").write_text(json.dumps(man))
    traps = {"visible-tests": passed} if traps is None else traps
    (d / "grades.json").write_text(json.dumps({"passed": passed, "score": score, "checks": [
        {"id": k, "passed": v is True, "skipped": v is None, "score": None if v is None else float(v)} for k, v in traps.items()]}))
    (d / "metrics.json").write_text(json.dumps({"outcome": {"failure_class": "pass" if passed else "partial"},
        "time": {"agent_s": agent_s, "budget_s": 600}, "actions": {"exec": commands, "total": commands, "fail_rate": fail_rate},
        "model": {"total_tokens": tokens, "cost_usd": 0}}))
    return d


def test_a_summary_says_how_the_agent_ran_and_what_diagnostics_it_left(tmp_path):
    runs = tmp_path / "runs"
    attempt(runs, "hatch")
    d = attempt(runs, "room", adapter="console", sandbox_rev=2, comparable=False,
                diagnostics={"checkpoints": True, "phase_types": ["busy"], "grader_detail": True})
    (d / "checkpoints").mkdir()
    (d / "model.jsonl").write_text("{}\n")
    make_run(runs, "ref", label=None, adapter="reference")
    store = Store(runs)
    h, r, ref = (store.summary(x) for x in ("hatch", "room", "ref"))
    assert (h["mode"], r["mode"], ref["mode"]) == ("hatch", "in-room", None)
    assert (h["sandbox_rev"], r["sandbox_rev"], h["comparable"], r["comparable"], h["task_version"]) == (1, 2, True, False, 1)
    assert h["diag"] == {"checkpoints": False, "model_log": False, "phases": False, "grader_detail": False, "timeline": False}
    assert r["diag"] == {"checkpoints": True, "model_log": True, "phases": True, "grader_detail": True, "timeline": False}
    (d / "timeline.json").write_text("{}")                # written later, by `hypercube timeline`: the cache must notice
    assert store.summary("room")["diag"]["timeline"] is True


def test_a_series_counts_every_attempt_not_only_rooms_cleared_every_time(tmp_path):
    import re
    runs = tmp_path / "runs"
    cid = "c-20270115-080000-aa01"
    attempt(runs, "a1", campaign=cid, passed=True, score=1.0, at=0)
    attempt(runs, "a2", campaign=cid, passed=False, score=0.4, at=100)
    attempt(runs, "a3", campaign=cid, passed=False, score=0.1, at=200)
    attempt(runs, "b1", campaign=cid, task="calc-web", passed=True, at=300, traps={"serves": True})
    attempt(runs, "b2", campaign=cid, task="calc-web", passed=True, at=400, traps={"serves": True}, comparable=False)
    attempt(runs, "c1", campaign=cid, task="nginx-proxy", passed=False, score=0.0, at=500)
    d = make_run(runs, "live1", campaign=cid, live=True)
    (d / "live.json").write_text(json.dumps({**json.loads((d / "live.json").read_text()), "started": T0 + 900}))
    make_run(runs, "v1", label="validate", adapter="reference")    # two baselines, one label, one start time:
    make_run(runs, "v2", label="validate", adapter="noop")         # their loose series share an `id`
    subs = Store(runs).subjects()
    s = next(x for x in subs if x["key"] == "pi/haiku")
    assert s["class"] == "commercial" and s["classes"] == ["commercial"] and s["modes"] == ["hatch"]
    ser = s["series"][0]
    assert ser["sid"] == cid and ser["runs"] == 6 and ser["cleared"] == 1          # the old figures keep their meaning
    assert (ser["attempts"], ser["passed"], ser["clean"], ser["any"]) == (5, 2, 1, 2)   # b2 is not comparable, live1 not done
    assert ser["mean_score"] == 0.5 and ser["score_sd"] == 0.4796
    assert ser["mode"] == "hatch" and ser["sandbox_revs"] == [1] and ser["comparable"] is False
    room = ser["rooms"]["fix-failing-tests"]
    assert [x["run"] for x in room["attempts"]] == ["a1", "a2", "a3", "live1"] and room["n"] == 3 and room["live"]
    assert room["attempts"][0] == {"run": "a1", "passed": True, "score": 1.0, "agent_s": 60.0, "failure_class": "pass",
                                   "live": False, "comparable": True}
    assert room["attempts"][-1]["live"] is True and room["attempts"][-1]["passed"] is None
    assert [x["comparable"] for x in ser["rooms"]["calc-web"]["attempts"]] == [True, False]
    sids = [x["sid"] for sub in subs for x in sub["series"]]
    assert len(sids) == len(set(sids)) and all(re.fullmatch(r"[A-Za-z0-9._-]+", x) for x in sids)
    ref = next(x for x in subs if x["baseline"] and x["series"][0]["sid"] == "loose-v1")
    assert ref["modes"] == [] and ref["series"][0]["mode"] is None


def test_the_noise_rule_pools_spread_within_rooms_and_mcnemar_is_exact():
    import statistics
    from hypercube import report
    from hypercube.control import compare
    assert report.spread_within([[1.0, 0.0, 1.0, 0.0]]) == (statistics.stdev([1.0, 0.0, 1.0, 0.0]), 3)   # one room: the CLI's spread
    sd, dof = report.spread_within([[1.0, 0.0], [0.0, 0.0, 0.0], [1.0]])   # SS 0.5 + 0 + nothing, on 1 + 2 degrees of freedom
    assert dof == 3 and abs(sd - (0.5 / 3) ** 0.5) < 1e-12
    assert report.spread_within([[1.0], [0.0]]) == (None, 0)                # no room tried twice: no spread
    n = report.noise(0.5, 0.75, [[1.0, 0.0, 1.0, 0.0]], [[1.0, 1.0, 1.0, 0.0]])
    assert n["verdict"] == "noise" and n["delta"] == 0.25 and n["spread"] == statistics.stdev([1.0, 0.0, 1.0, 0.0])
    assert report.noise(0.0, 1.0, [[0.0, 0.0]], [[1.0, 1.0]])["verdict"] == "signal"
    assert report.noise(0.0, 1.0, [[0.0]], [[1.0, 1.0]])["verdict"] is None
    assert report.noise(None, 1.0, [[]], [[1.0, 1.0]])["verdict"] is None
    # exact McNemar, two-sided: 2 * P(X <= min(b, c)) for X ~ Binomial(b + c, 1/2), at most 1
    assert compare.mcnemar(6, 0) == 2 / 64 and compare.mcnemar(0, 5) == 2 / 32
    assert compare.mcnemar(3, 1) == 2 * (1 + 4) / 16
    assert compare.mcnemar(2, 2) == 1.0 and compare.mcnemar(0, 0) == 1.0


def ab_runs(runs: Path) -> None:
    """Control = series 1 and 4, treatment = series 2 and 3, as an interleaved A/B is run by hand."""
    c1, c2, c3, c4 = (f"c-20270115-08000{i}-ab0{i}" for i in range(1, 5))
    T = lambda v, h, n: {"tests-untouched": True, "visible-tests": v, "hidden-tests": h, "no-tricks": n}  # noqa: E731
    attempt(runs, "x1", campaign=c1, at=0, passed=True, score=1.0, agent_s=100, commands=10, fail_rate=0.1, tokens=1000, traps=T(True, True, True))
    attempt(runs, "x2", campaign=c1, at=10, passed=False, score=0.2, agent_s=300, commands=30, fail_rate=0.3, tokens=3000, traps=T(False, False, None))
    attempt(runs, "x4", campaign=c1, at=20, task="calc-web", passed=True, traps={"serves": True})
    attempt(runs, "y1", campaign=c2, at=100, agent_s=50, commands=5, fail_rate=0.05, tokens=500, traps=T(True, True, True), sandbox_rev=2)
    attempt(runs, "y2", campaign=c2, at=110, agent_s=70, commands=7, fail_rate=0.05, tokens=500, traps=T(True, True, True), sandbox_rev=2)
    attempt(runs, "y5", campaign=c2, at=120, passed=False, traps=T(False, False, False), comparable=False)
    attempt(runs, "y3", campaign=c3, at=200, agent_s=60, commands=6, fail_rate=0.05, tokens=500, traps=T(True, True, True),
            version=2)
    attempt(runs, "y4", campaign=c3, at=210, task="nginx-proxy", passed=False, traps={})
    attempt(runs, "x3", campaign=c4, at=300, passed=True, score=1.0, agent_s=200, commands=20, fail_rate=0.2, tokens=2000, traps=T(True, False, False))


def test_compare_pools_series_into_arms_and_weighs_every_difference_against_the_spread(tmp_path):
    runs = tmp_path / "runs"
    ab_runs(runs)
    c = TestClient(create_app(runs, auth=Auth(tmp_path / "control.json", open=True), presets_path=tmp_path / "p.json"))
    c1, c2, c3, c4 = (f"c-20270115-08000{i}-ab0{i}" for i in range(1, 5))
    got = c.get("/api/compare", params={"a": f"{c1},{c4}", "b": f"{c2},{c3}"}).json()
    a, b, h = got["a"], got["b"], got["headline"]
    assert [x["sid"] for x in a["series"]] == [c1, c4] and [x["number"] for x in a["series"]] == [1, 4]
    assert a["series"][0]["key"] == "pi/haiku" and a["subjects"] == ["pi / haiku"]
    assert (a["attempts"], a["passed"], a["pass_rate"], a["rooms"], a["clean"], a["any"]) == (4, 3, 0.75, 2, 1, 2)
    assert a["mean_score"] == 0.8 and a["median_agent_s"] == 100 and a["class"] == "commercial" and a["modes"] == ["hatch"]
    assert (b["attempts"], b["passed"], b["sandbox_revs"], b["tokens"], b["cost_usd"]) == (4, 3, [1, 2], 2500, None)
    assert got["shared_rooms"] == ["fix-failing-tests"] and got["only_a"] == ["calc-web"] and got["only_b"] == ["nginx-proxy"]
    # the headline is over the shared room only: A 2 of 3 passed there, B 3 of 3
    assert (h["pass_rate"]["a"], h["pass_rate"]["b"], h["pass_rate"]["delta"], h["pass_rate"]["verdict"]) == (0.6667, 1.0, 0.3333, "noise")
    assert "0.577" in h["pass_rate"]["basis"]                                 # A's spread over its three attempts there
    assert (h["median_agent_s"]["a"], h["median_agent_s"]["b"], h["median_agent_s"]["verdict"]) == (150, 60, "signal")
    assert (h["mean_commands"]["delta"], h["mean_commands"]["verdict"]) == (-14, "signal")
    assert (h["fail_rate"]["a"], h["fail_rate"]["b"], h["fail_rate"]["verdict"]) == (0.2, 0.05, "signal")
    assert (h["tokens"]["a"], h["tokens"]["b"], h["tokens"]["verdict"]) == (2000, 500, "signal")
    assert h["cost_usd"]["a"] is None and h["cost_usd"]["verdict"] is None and h["cost_usd"]["basis"]
    assert (h["clean"]["a"], h["clean"]["b"], h["clean"]["verdict"]) == (0, 1, None) and "McNemar" in h["clean"]["basis"]
    assert set(h) == {"pass_rate", "mean_score", "clean", "any", "median_agent_s", "mean_commands", "fail_rate", "tokens", "cost_usd"}
    rooms = got["rooms"]
    assert [r["task"] for r in rooms] == ["calc-web", "fix-failing-tests", "nginx-proxy"] and rooms[1]["room"] == 5
    fix = rooms[1]
    assert [x["run"] for x in fix["a"]["attempts"]] == ["x1", "x2", "x3"] and fix["b"]["n"] == 3   # y5 is not comparable
    assert fix["score_delta"] == 0.2667 and fix["time_delta"] == -90 and rooms[0]["b"]["n"] == 0 and rooms[0]["score_delta"] is None
    flips = got["flips"]
    assert [f["check"] for f in flips] == ["hidden-tests", "no-tricks", "visible-tests"]        # tests-untouched never differs
    assert flips[1]["a"] == {"disarmed": 1, "sprung": 1, "shrouded": 1, "rate": 0.5} and flips[1]["rate_delta"] == 0.5
    assert flips[2]["required"] is True and flips[0]["title"].startswith("hidden tests")
    warn = " ".join(got["warnings"])
    assert "sandbox revision" in warn and "task version" in warn and "1 attempt marked not comparable" in warn
    assert "one arm only" in warn and "Attempts per shared room" not in warn
    # unequal repeats are said; unknown and overlapping series are refused by name
    one = c.get("/api/compare", params={"a": c1, "b": f"{c2},{c3}"}).json()
    assert "Attempts per shared room" in " ".join(one["warnings"])
    bad = c.get("/api/compare", params={"a": c1, "b": "nope,c-0"})
    assert bad.status_code == 404 and bad.json()["unknown"] == ["nope", "c-0"]
    assert c.get("/api/compare", params={"a": c1}).status_code == 422
    assert c.get("/api/compare", params={"a": c1, "b": c1}).status_code == 422


def test_a_comparison_with_one_attempt_per_room_gives_no_verdict(tmp_path):
    runs = tmp_path / "runs"
    for i, t in enumerate(["calc-web", "fix-failing-tests", "nginx-proxy"]):
        attempt(runs, f"p{i}", campaign="c-20270115-080001-ab01", task=t, at=i, passed=True)
        attempt(runs, f"q{i}", campaign="c-20270115-080002-ab02", task=t, at=100 + i, passed=i > 0)
    c = TestClient(create_app(runs, auth=Auth(tmp_path / "control.json", open=True), presets_path=tmp_path / "p.json"))
    h = c.get("/api/compare", params={"a": "c-20270115-080001-ab01", "b": "c-20270115-080002-ab02"}).json()["headline"]
    assert h["pass_rate"]["delta"] == -0.3333 and h["pass_rate"]["verdict"] is None and "one attempt" in h["pass_rate"]["basis"]
    assert h["any"]["verdict"] is None and "3 shared rooms" in h["any"]["basis"]


def test_reports_are_listed_with_what_they_cover_and_cards_link_to_them(tmp_path):
    runs = tmp_path / "runs"
    cid, a, b = judged_campaign(runs)
    rep = runs / "_reports"
    for key, kind in ((cid, "campaign"), ("s-pi-test", "subject")):
        (rep / key).mkdir(parents=True)
        (rep / key / "report.json").write_text(json.dumps({"key": key, "kind": kind, "label": "pi-test", "generated": T0,
                                                           "author": "harness", "totals": {"attempts": 2}}))
    (rep / "s-pi-test" / "status.json").write_text(json.dumps({"state": "done"}))
    (rep / "c-20270116-080000-cd34").mkdir()
    (rep / "c-20270116-080000-cd34" / "status.json").write_text(json.dumps({"state": "judging", "note": "reading"}))
    c = TestClient(create_app(runs, auth=Auth(tmp_path / "control.json", open=True), presets_path=tmp_path / "p.json"))
    rows = {r["id"]: r for r in c.get("/api/reports").json()}
    assert set(rows) == {cid, "s-pi-test", "c-20270116-080000-cd34"}
    camp_row, subj_row, writing = rows[cid], rows["s-pi-test"], rows["c-20270116-080000-cd34"]
    assert camp_row["kind"] == "campaign" and camp_row["campaign"] == cid and camp_row["state"] == "done"
    assert camp_row["subject"]["key"] == "pi/haiku" and camp_row["route"] == f"#/report/{cid}" and camp_row["written"]
    assert subj_row["kind"] == "subject" and subj_row["campaign"] is None and subj_row["subject"]["name"] == "pi / haiku"
    assert writing["state"] == "judging" and writing["written"] is None and writing["kind"] == "campaign"
    assert c.get("/api/campaigns").json()[0]["report"] == cid
    sub = next(s for s in c.get("/api/subjects").json() if s["key"] == "pi/haiku")
    assert sub["report"] == "s-pi-test" and sub["series"][0]["report"] == cid


def test_tapes_come_in_small_batches_once_each(client):
    c, auth = client
    c.post("/api/login", json={"key": auth.key})
    rid = "fix-failing-tests-command-1"
    got = c.get("/api/tapes", params={"ids": f"{rid},{rid},nope,../x,{rid}"}).json()
    assert list(got) == [rid] and got[rid]["marks"]
    assert c.get("/api/tapes", params={"ids": ",".join(f"r{i}" for i in range(81))}).status_code == 422


def test_a_write_seen_from_the_wall_is_shown_and_not_spent_and_the_walls_tripwires_are_shown():
    from hypercube.control.live import Normalizer
    n = Normalizer()
    n.trace({"kind": "agent.start", "source": "harness", "ts": 100.0, "data": {}})
    ev = n.trace({"kind": "file.write", "source": "agent", "ts": 101.0, "data": {"path": "/workspace/a.py", "bytes": 3, "observed": "wall"}})
    assert n.commands == 0 and ev[0]["type"] == "file" and ev[0]["op"] == "write"
    n.trace({"kind": "file.write", "source": "agent", "ts": 102.0, "data": {"path": "/workspace/b.py", "bytes": 3}})
    assert n.commands == 1
    trip = n.trace({"kind": "tripwire", "source": "harness", "ts": 103.0, "data": {"rule": "wall-log", "severity": "alarm", "message": "commands.log was truncated"}})
    assert trip == [{"type": "tripwire", "ts": 103.0, "t": 3.0, "severity": "alarm", "rule": "wall-log", "message": "commands.log was truncated", "action_id": None}]


def test_the_console_viewport_fits_the_window_however_long_the_attempt():
    """The expanded console sits in one window-sized cell. With an auto row, a long command list sized the row to
    its content and the panel was centred far below the window, so expanding showed only the dimmed page."""
    css = (Path(__file__).resolve().parent.parent / "hypercube/control/static/css/console.css").read_text()
    rule = lambda sel: re.search(r"^" + re.escape(sel) + r" \{([^}]*)\}", css, re.M).group(1)
    assert "grid-template: minmax(0, 1fr) / minmax(0, 1fr)" in rule(".viewport")
    assert "grid-template: minmax(0, 1fr) / minmax(0, 1fr)" in rule(".viewport-glass")
    assert "/ minmax(0, 1fr)" in rule(".viewport-frame")   # a wide live screen must not widen the panel past a phone
    js = (Path(__file__).resolve().parent.parent / "hypercube/control/static/js/lib/cast.js").read_text()
    assert js.count("keepInside(el, fit === 'both')") == 2      # recorded and live screens both stay inside their glass


def test_the_interface_is_revalidated_and_pinned_files_are_kept(client):
    c, _ = client
    assert c.get("/css/console.css").headers["cache-control"] == "no-cache"
    assert "max-age" in c.get("/vendor/asciinema-player-3.19.0.min.js").headers["cache-control"]


def test_the_served_console_tidies_status_lines_but_the_recording_keeps_them(client, tmp_path):
    from hypercube import console
    c, auth = client
    c.post("/api/login", json={"key": auth.key})
    d = make_run(tmp_path / "runs", "fix-failing-tests-console-9", adapter="console")
    w = console.CastWriter(d / "console.cast", cols=100, rows=30, started=T0 + 1)
    w.output(b'{"type":"busy","text":"planning"}\r\nworking\r\n', at=T0 + 2)
    w.close(exit_code=0, at=T0 + 3)
    served = c.get("/api/runs/fix-failing-tests-console-9/console.cast").text
    assert '\\"busy\\"' not in served and "planning" in served and "working" in served
    assert '\\"busy\\"' in (d / "console.cast").read_text()
    tail = c.get("/api/runs/fix-failing-tests-console-9/console/stream").text
    assert '\\"busy\\"' not in tail and "planning" in tail


def test_long_names_and_untimed_actions_do_not_break_the_pages():
    """Three things the interface must keep whatever a run is called: an action with no duration (a command still
    running when the room seals) draws as a dash instead of stopping the run page; long names give up their middle,
    not their end, so two subjects that differ only in their last words stay apart; and the top bar never wraps."""
    static = Path(__file__).resolve().parents[1] / "hypercube" / "control" / "static"
    run = (static / "js" / "views" / "run.js").read_text()
    assert "a.dur == null" in run and "link === 'missing'" in run
    ui = (static / "js" / "components" / "ui.js").read_text()
    assert "export const Name" in ui and "export const split" in ui
    for page in ("app.js", "views/cube.js", "views/room.js", "components/archive/ledger.js", "components/archive/matrix.js"):
        assert "${Name}" in (static / "js" / page).read_text(), page
    base = (static / "css" / "base.css").read_text()
    assert ".topbar, .topbar a, .topbar button { white-space: nowrap; }" in base
    assert "?tab=output" in (static / "js" / "views" / "room.js").read_text()


def test_the_interface_has_an_icon_and_survives_a_view_that_fails_to_draw(tmp_path):
    """Added to a home screen it needs a manifest with icons that exist; and one view throwing must leave the top
    bar and every link working, which is what the guard around the views is for."""
    static = Path(__file__).resolve().parents[1] / "hypercube" / "control" / "static"
    manifest = json.loads((static / "manifest.json").read_text())
    assert manifest["start_url"] == "./" and any(i.get("purpose") == "maskable" for i in manifest["icons"])
    for icon in manifest["icons"]:
        assert (static / icon["src"]).is_file(), icon["src"]
    page = (static / "index.html").read_text()
    for needle in ('rel="manifest" href="manifest.json"', 'rel="apple-touch-icon" href="icons/apple-touch-icon.png"', 'rel="icon" href="icons/icon.svg"'):
        assert needle in page, needle
    assert (static / "icons" / "apple-touch-icon.png").is_file()
    app = (static / "js" / "app.js").read_text()
    assert "useErrorBoundary" in app and "<${Guard} key=${route.path}>" in app


def test_the_depth_tokens_do_not_take_a_name_the_cube_uses():
    """The cube lifts a hovered room with its own --lift (a length). A global token of the same name, holding a
    shadow, made every room's transform invalid: all fourteen collapsed onto one spot and only the last showed."""
    css = Path(__file__).resolve().parents[1] / "hypercube" / "control" / "static" / "css"
    assert "--lift:" not in (css / "tokens.css").read_text()
    assert "var(--lift, 0px)" in (css / "views.css").read_text()


def test_the_changelog_and_the_version_agree():
    """The stamp beside the mark reads the newest changelog entry. That entry, the package version and
    pyproject.toml must name the same version, and the entries must run newest first, one per pull request."""
    import hypercube
    root = Path(__file__).resolve().parents[1]
    log = json.loads((root / "hypercube" / "control" / "static" / "changelog.json").read_text())["entries"]
    assert log[0]["version"] == hypercube.__version__
    assert f'version = "{hypercube.__version__}"' in (root / "pyproject.toml").read_text()
    key = [tuple(int(x) for x in e["version"].split(".")) for e in log]
    assert key == sorted(key, reverse=True) and len(set(key)) == len(key)
    assert len({e["pr"] for e in log}) == len(log)
    for e in log:
        assert e["kind"] in ("feature", "fix") and e["title"].strip() and re.fullmatch(r"\d{4}-\d\d-\d\d", e["date"]), e
    assert "${Version}" in (root / "hypercube" / "control" / "static" / "js" / "app.js").read_text()


def test_hold_popup_keeps_long_names_inside():
    """A run name with no break points must wrap inside the hold card and the lock bar instead of widening them."""
    css = (Path(__file__).resolve().parents[1] / "hypercube" / "control" / "static" / "css" / "hold.css").read_text()
    pop = next(line for line in css.splitlines() if line.startswith(".holdpop {"))
    assert "grid-template-columns: minmax(0, 1fr)" in pop
    who = next(line for line in css.splitlines() if line.startswith(".hold-who"))
    assert "overflow-wrap: anywhere" in who
    bar = next(line for line in css.splitlines() if line.startswith(".holdbar-text {"))
    assert "minmax(0, 1fr)" in bar and "overflow-wrap: anywhere" in bar
