"""Agents as files (hypercube/agents.py, control/agent_routes.py): the file on paper, hc-launch, seals and state,
references in presets and campaigns, the cube's gates read off a run, and the Dock's routes. No Docker and no
model: the install's process is a stand-in, and kit image ids are faked."""

import json
import os
import subprocess
import sys
import time
from pathlib import Path

import pytest

from hypercube import agents as ag

GOOD = """\
harness: doortest
title: Door test
source:
  dir: kit
launcher:
  command: door-agent {prompt_file} --level {level}
  args: {level: high}
  home: /tmp/agent-home
  workdir: project
  env: {MODEL: "${HC_MODEL_ID}", URL: "x${HC_MODEL_URL}/y", PLAIN: "it's $HOME? no: ${OTHER}"}
  files:
    .config/door.json: '{"url": "${HC_MODEL_URL}", "q": "a''b"}'
model: {protocol: openai}
needs_env: [DOOR_TOKEN]
"""


@pytest.fixture
def folders(tmp_path, monkeypatch):
    stock, local = tmp_path / "stock", tmp_path / "local"
    stock.mkdir()
    local.mkdir()
    monkeypatch.setenv("HC_STOCK_AGENTS_DIR", str(stock))
    monkeypatch.setenv("HC_AGENTS_DIR", str(local))
    ids = {}
    monkeypatch.setattr(ag, "image_id", lambda tag, fresh=False: ids.get(tag))
    return stock, local, ids


def write(folder: Path, aid: str, text: str = GOOD) -> Path:
    p = folder / f"{aid}{ag.SUFFIX}"
    p.write_text(text)
    return p


def seal(aid: str, ids: dict, image="sha256:one") -> None:
    a = ag.find(aid)
    ids[ag.kit_tag(aid)] = image
    ag.seal_dir().mkdir(parents=True, exist_ok=True)
    ag.seal_path(aid).write_text(json.dumps({"agent": aid, "file": a.hash, "tree": "sha256:" + "a" * 64,
                                             "image_id": image, "ladder": ag.LADDER}))


# ---------------- on paper ----------------
def test_a_good_file_reads_and_its_problems_are_named_one_by_one():
    spec, problems = ag.parse(GOOD)
    assert problems == [] and spec["harness"] == "doortest"
    _, p = ag.parse("harness: x\nsource: {dir: k, npm: a@1.0.0}\nlauncher: {command: 'run {other}'}\nweird: 1\n")
    text = " | ".join(p)
    assert "`weird` is not a key" in text
    assert "exactly one of kit, dir and npm" in text
    assert "{prompt_file} or {prompt}" in text
    assert "uses {other}, which `launcher.args` gives no default" in text
    _, p = ag.parse("harness: x\nsource: {kit: k}\nlauncher: {command: 'a {prompt}', files: {f: x}}\n")
    assert any("needs `launcher.home`" in x for x in p)
    _, p = ag.parse("harness: x\nsource: {kit: k}\nlauncher: {command: 'a {prompt}', home: /h, files: {../up: x}}\n")
    assert any("must be a path inside home" in x for x in p)
    assert ag.parse("[1, 2]")[1] and ag.parse("a: [")[1][0].startswith("it is not YAML")


def test_pinned_wants_an_exact_npm_version_and_secrets_refuse_values(folders):
    stock, local, _ = folders
    write(local, "loose", "harness: x\nsource: {npm: '@scope/agent@^1.2'}\nlauncher: {command: 'a {prompt}'}\n")
    write(local, "exact", "harness: x\nsource: {npm: '@scope/agent@1.2.3'}\nlauncher: {command: 'a {prompt}'}\n")
    assert ag.gate_pinned(ag.find("loose")).state == "fail"
    assert ag.gate_pinned(ag.find("exact")).ok
    write(local, "leaky", GOOD.replace('PLAIN: "', 'API_KEY: "sk-ant-abcdefghijklmnopqrstuvwxyz0123", PLAIN: "'))
    g = ag.gate_secrets(ag.find("leaky"), env_has=lambda n: "environment")
    assert g.state == "fail" and "line" in g.detail and "needs_env" in g.next
    write(local, "door", GOOD)
    g = ag.gate_secrets(ag.find("door"), env_has=lambda n: None)
    assert g.state == "fail" and "DOOR_TOKEN" in g.detail and "control.env" in g.next
    assert ag.gate_secrets(ag.find("door"), env_has=lambda n: "control.env").ok


def test_a_local_file_cannot_shadow_a_stock_agent(folders):
    stock, local, _ = folders
    write(stock, "door")
    write(local, "door")
    got = ag.all_agents()
    assert [a.origin for a in got] == ["stock", "local"] and got[1].clash and not got[1].usable
    assert ag.find("door").origin == "stock"
    assert ag.gate_shape(got[1]).state == "fail"


# ---------------- hc-launch ----------------
def test_hc_launch_fills_only_the_model_variables_and_becomes_the_agent(tmp_path):
    spec, _ = ag.parse(GOOD)
    script = ag.launcher_script(spec)
    assert script.rstrip().endswith('exec "$@"')
    work = tmp_path / "workspace"
    (work / "proj" / "tests").mkdir(parents=True)
    home = tmp_path / "home"
    body = script.replace("/workspace", str(work)).replace("/tmp/agent-home", str(home))
    (tmp_path / "hc-launch").write_text(body)
    out = subprocess.run(["bash", str(tmp_path / "hc-launch"), "bash", "-c",
                          'echo "$PWD|$MODEL|$URL|$PLAIN|$HOME"; cat "$HOME/.config/door.json"'],
                         capture_output=True, text=True, env={"PATH": os.environ["PATH"], "HC_MODEL_ID": "m-1",
                                                              "HC_MODEL_URL": "http://model-host:9/v1", "OTHER": "no"})
    assert out.returncode == 0, out.stderr
    first, second = out.stdout.splitlines()
    assert first == f"{work / 'proj'}|m-1|xhttp://model-host:9/v1/y|it's $HOME? no: ${{OTHER}}|{home}"
    assert json.loads(second) == {"url": "http://model-host:9/v1", "q": "a'b"}


def test_the_launch_fills_arguments_quoted_and_refuses_unknown_or_unsafe_ones(folders):
    _, local, _ = folders
    write(local, "door")
    a = ag.find("door")
    cfg = ag.launch(a)
    assert cfg["command"] == f"{ag.LAUNCHER} door-agent {{prompt_file}} --level high"
    assert cfg["kit"] == "agent-door" and cfg["env"] == ["DOOR_TOKEN"] and cfg["harness"] == "doortest"
    assert ag.launch(a, {"level": "max"})["command"].endswith("--level max")
    with pytest.raises(ag.AgentError, match="no argument"):
        ag.launch(a, {"colour": "red"})
    with pytest.raises(ag.AgentError, match="short word"):
        ag.launch(a, {"level": "x; rm -rf /"})


# ---------------- seals, state, resolve ----------------
def test_state_follows_the_seal_the_file_and_the_kit(folders):
    _, local, ids = folders
    p = write(local, "door")
    assert ag.state("door")["state"] == "on the dock"
    with pytest.raises(ag.AgentError, match="not installed"):
        ag.resolve({"ref": "door"})
    seal("door", ids)
    st = ag.state("door")
    assert st["installed"] and st["state"] == "installed" and st["seal"].startswith("sha256:aaaa")
    got = ag.resolve({"ref": "door", "args": {"level": "low"}})
    assert got["adapter"] == "console" and got["ref"] == "door" and got["command"].endswith("--level low")
    ids[ag.kit_tag("door")] = "sha256:two"
    assert ag.state("door")["state"] == "changed" and "rebuilt" in ag.state("door")["detail"]
    ids[ag.kit_tag("door")] = "sha256:one"
    p.write_text(GOOD + "# a note\n")
    assert ag.state("door")["state"] == "changed" and "edited" in ag.state("door")["detail"]
    with pytest.raises(ag.AgentError):
        ag.resolve({"ref": "door"})
    with pytest.raises(ag.AgentError, match="ref and args only"):
        ag.resolve({"ref": "door", "command": "x"})
    assert ag.state("nobody")["state"] == "missing"
    assert ag.resolve({"adapter": "noop"}) == {"adapter": "noop"}


def test_campaigns_resolve_an_installed_agent_and_refuse_one_that_is_not(folders, monkeypatch):
    pytest.importorskip("fastapi")
    from hypercube.control import campaigns
    from hypercube.control.subjects import derive
    _, local, ids = folders
    monkeypatch.setenv("DOOR_TOKEN", "x")
    write(local, "door")
    raw = {"subject": {"harness": "doortest", "model": "m"}, "tasks": ["antechamber"], "agent": {"ref": "door"},
           "diagnostics": {"model_log": "http://127.0.0.1:9"}}
    with pytest.raises(campaigns.ConfigError) as e:
        campaigns.validate(raw, ["antechamber"])
    assert "agent.ref" in e.value.errors and "agent.adapter" not in e.value.errors
    seal("door", ids)
    cfg = campaigns.validate(raw, ["antechamber"])
    assert cfg["agent"]["adapter"] == "console" and cfg["agent"]["kit"] == "agent-door"
    assert cfg["agent"]["ref"] == "door" and cfg["agent"]["harness"] == "doortest"
    assert derive(None, cfg["agent"])["harness"] == "doortest"
    assert derive("agent-install", cfg["agent"])["baseline"]


def test_preset_check_resolves_an_agent_by_reference(folders, monkeypatch):
    from hypercube import presetcheck
    _, local, ids = folders
    write(local, "door")
    _, g, ok = presetcheck.resolve_agent({"agent": {"ref": "door"}})
    assert not ok and "install it" in g.next
    seal("door", ids)
    got, g, ok = presetcheck.resolve_agent({"agent": {"ref": "door", "args": {"level": "max"}}})
    assert ok and got["agent"]["command"].endswith("--level max")


# ---------------- the cube's gates, read off a run ----------------
def run_dir(tmp_path, *, passed=True, calls=1, blocked=None, trip=False, writes=1) -> Path:
    d = tmp_path / "run"
    d.mkdir()
    (d / "console.cast").write_text("x" * 400)
    (d / "manifest.json").write_text(json.dumps({"run_id": "run", "result": {"passed": passed, "score": 1.0 if passed else 0.0},
                                                 "agent_result": {"status": "done", "exit_code": 0}}))
    (d / "model.jsonl").write_text("".join(json.dumps({"status": 200}) + "\n" for _ in range(calls)))
    events = [{"kind": "file.write", "source": "agent", "data": {"path": "/workspace/door.txt"}}] * writes
    if trip:
        events.append({"kind": "tripwire", "source": "harness", "data": {"rule": "kit-write", "message": "wrote to /opt/agent"}})
    (d / "trace.jsonl").write_text("".join(json.dumps(e) + "\n" for e in events))
    if blocked:
        (d / "network.jsonl").write_text(json.dumps({"kind": "net.blocked", "data": {"host": blocked}}) + "\n")
    return d


def test_the_cube_gates_pass_on_a_clean_attempt_and_name_each_failure(folders, tmp_path):
    _, local, _ = folders
    write(local, "door")
    a = ag.find("door")
    d = run_dir(tmp_path)
    gates = {g.id: g for g in ag.judge(a, json.loads((d / "manifest.json").read_text()), d, "http://127.0.0.1:1")}
    assert list(gates) == list(ag.CUBE) and all(g.ok for g in gates.values()), {k: g.detail for k, g in gates.items()}
    bad = tmp_path / "b"
    bad.mkdir()
    d = run_dir(bad, passed=False, calls=0, blocked="telemetry.example.com", trip=True, writes=0)
    gates = {g.id: g for g in ag.judge(a, json.loads((d / "manifest.json").read_text()), d, "http://127.0.0.1:1")}
    assert gates["starts"].ok
    for k in ("model-line", "acts", "offline-clean", "walls-intact", "antechamber"):
        assert gates[k].state == "fail", k
    assert "HC_MODEL_URL" in gates["model-line"].next and "telemetry.example.com" in gates["offline-clean"].detail


def test_install_stops_on_paper_and_never_seals_a_failure(folders):
    _, local, _ = folders
    write(local, "door")
    seen = []
    out = ag.install("door", say=seen.append, env_has=lambda n: None)
    assert out["exit"] == 1 and not out["installed"] and "secrets failed on paper" in out["verdict"]
    assert [g.id for g in seen] == list(ag.GATES) and not ag.seal_path("door").exists()
    assert ag.render(out).splitlines()[-1] == out["verdict"]


# ---------------- the Dock's routes ----------------
FAKE_INSTALL = """
import json, sys
aid = sys.argv[1]
gates = [{"id": gid, "stage": "paper", "ok": True, "state": "ok", "detail": "", "next": ""} for gid in %r]
for g in gates:
    print(json.dumps({"gate": g}), flush=True)
print(json.dumps({"outcome": {"agent": aid, "proven": True, "installed": True, "seal": "sha256:aaaa", "verdict": "INSTALLED",
                              "next": None, "gates": gates}}), flush=True)
""" % (list(ag.GATES),)


@pytest.fixture
def dock(tmp_path, folders, monkeypatch):
    pytest.importorskip("fastapi")
    from fastapi.testclient import TestClient

    from hypercube.control import proof as proofmod
    from hypercube.control.auth import Auth
    from hypercube.control.server import create_app
    monkeypatch.setattr(proofmod, "WAIT_STEP", 0.05)
    app = create_app(tmp_path / "runs", auth=Auth(tmp_path / "control.json", open=True), presets_path=tmp_path / "p.json")
    app.state.campaigns.ready = lambda: True
    with TestClient(app) as c:
        yield c, app, folders


def test_the_dock_adds_lists_installs_and_deletes_agents(dock):
    c, app, (stock, local, ids) = dock
    write(stock, "pi", GOOD.replace("needs_env: [DOOR_TOKEN]\n", "").replace("doortest", "pi"))
    r = c.post("/api/agents", json={"text": GOOD.replace("needs_env: [DOOR_TOKEN]\n", "")})
    assert r.status_code == 201 and r.json()["id"] == "doortest" and r.json()["origin"] == "local"
    assert c.post("/api/agents", json={"text": GOOD}).status_code == 409
    assert c.post("/api/agents", json={"text": GOOD, "id": "pi"}).status_code == 409        # a stock id
    assert c.post("/api/agents", json={"text": "harness: x\n"}).status_code == 422
    lane = {r["id"]: r for r in c.get("/api/dock").json()["agents"]}
    assert set(lane) == {"pi", "doortest"} and lane["doortest"]["state"] == "on the dock"
    assert c.post("/api/agents/doortest/install", json={}).status_code == 422             # no model server known
    assert c.post("/api/agents/doortest/install", json={"model_server": "http://127.0.0.1:9",
                                                        "build": True}).status_code == 403
    app.state.installer.command = lambda aid, repeat: [sys.executable, "-c", FAKE_INSTALL, aid]
    r = c.post("/api/agents/doortest/install", json={"model_server": "http://127.0.0.1:9"})
    assert r.status_code == 202 and r.json()["agent"] == "doortest"
    done = None
    for _ in range(300):
        done = c.get("/api/agents/doortest/proof").json()
        if done["state"] in ("done", "failed"):
            break
        time.sleep(0.05)
    assert done["state"] == "done" and len(done["gates"]) == len(ag.GATES), done
    assert c.delete("/api/agents/pi").status_code == 403
    assert c.get("/api/agents/doortest/file").text.startswith("harness: doortest")
    assert c.delete("/api/agents/doortest").json()["deleted"] == "doortest"
    assert not (local / "doortest.agent.yaml").exists()
    assert c.get("/api/agents/nobody").status_code == 404 and c.get("/api/agents/Bad%20Id").status_code == 404


def test_hc_launch_expands_hc_model_ctx_and_stock_pi_passes_it(tmp_path):
    pi_text = (Path(__file__).resolve().parent.parent / "agents" / "pi.agent.yaml").read_text()
    spec, problems = ag.parse(pi_text)
    assert problems == []
    assert spec["launcher"]["env"]["PI_ROOM_CTX"] == "${HC_MODEL_CTX}"
    script = ag.launcher_script(spec)
    assert 'export PI_ROOM_CTX="${HC_MODEL_CTX}"' in script
    body = script.replace("/workspace", str(tmp_path)).replace("/opt/agent/bin:", "")
    launcher = tmp_path / "hc-launch"
    launcher.write_text(body)
    out = subprocess.run(["bash", str(launcher), "bash", "-c", 'printf "%s|%s" "$PI_ROOM_MODEL" "$PI_ROOM_CTX"'],
                         capture_output=True, text=True,
                         env={"PATH": os.environ["PATH"], "HC_MODEL_ID": "m-1", "HC_MODEL_CTX": "65536"})
    assert out.returncode == 0, out.stderr
    assert out.stdout == "m-1|65536"
    out_empty = subprocess.run(["bash", str(launcher), "bash", "-c", 'printf "%s|%s" "$PI_ROOM_MODEL" "$PI_ROOM_CTX"'],
                               capture_output=True, text=True, env={"PATH": os.environ["PATH"]})
    assert out_empty.returncode == 0, out_empty.stderr
    assert out_empty.stdout == "|"
