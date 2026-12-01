"""Presets: saved launches as files, the check ladder, `campaign start --preset`, the smoke run's verdict and the
API, all without Docker (the antechamber is proven in Docker by `hypercube room check antechamber`)."""

import json
import sys
import time
import types
from pathlib import Path

import pytest

from hypercube import cli, presetcheck as pc, presetfiles as pf
from hypercube.config import settings
from hypercube.control.presets import Presets

CMD = "pi -p {prompt_file}"


@pytest.fixture
def lib(tmp_path):
    return pf.Library(settings.presets_dir, Presets(tmp_path / "presets.json"))


@pytest.fixture(autouse=True)
def own_config(tmp_path, monkeypatch):
    """The control room's files and control.env live in the test's folder, and so do the agent files."""
    monkeypatch.setenv("HC_CONTROL_PRESETS", str(tmp_path / "presets.json"))
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "xdg"))
    monkeypatch.setenv("HC_AGENTS_DIR", str(tmp_path / "agents"))


def write(name: str, data, suffix=".json") -> Path:
    p = Path(settings.presets_dir) / (name + suffix)
    p.write_text(data if isinstance(data, str) else json.dumps(data))
    return p


def good(**over) -> dict:
    return {"subject": {"harness": "pi", "model": "qwen"}, "tasks": ["fix-failing-tests"], "repeat": 3,
            "agent": {"adapter": "command", "command": CMD}, **over}


def ladder(lib, name, **probes) -> dict:
    probes.setdefault("image_exists", lambda tag: True)
    probes.setdefault("list_models", lambda url: (["qwen"], url))
    return pc.check(lib.get(name), lib, **probes)


def gate(out, gid) -> dict:
    return next(g for g in out["gates"] if g["id"] == gid)


# ---------------- files, listing, stamps ----------------
def test_files_json_and_yaml_are_listed_and_a_broken_one_never_breaks_the_list(lib):
    write("a-json", good())
    write("b-yaml", "subject: {harness: pi, model: qwen}\nagent: {adapter: command, command: 'pi {prompt_file}'}\n", ".yaml")
    write("c-broken", "{not json")
    write("d-list", "[1, 2]")
    (Path(settings.presets_dir) / "notes.txt").write_text("not a preset")
    rows = {p.name: p for p in lib.all()}
    assert set(rows) == {"a-json", "b-yaml", "c-broken", "d-list"}
    assert rows["b-yaml"].config["agent"]["adapter"] == "command" and not rows["b-yaml"].broken
    assert rows["c-broken"].broken and "not valid JSON" in rows["c-broken"].problem and "\n" not in rows["c-broken"].problem
    assert rows["d-list"].problem.endswith("not list")
    assert lib.state(rows["c-broken"]) == "broken" and lib.state(rows["a-json"]) == "unchecked"


def test_a_file_wins_a_clash_with_a_saved_preset_and_says_so(lib):
    lib.presets.put("same", {"config": good(repeat=1)})
    lib.presets.put("only-saved", {"config": good()})
    write("same", good(repeat=5))
    got = {p.name: p for p in lib.all()}
    assert got["same"].source == "file" and got["same"].config["repeat"] == 5 and "this file is the one used" in got["same"].clash
    assert got["only-saved"].source == "saved"
    assert [p.name for p in lib.all()].count("same") == 1


def test_check_stamps_beside_a_pasted_file_without_rewriting_it_and_an_edit_makes_it_stale(lib):
    text = '{\n  "subject": {"harness": "pi", "model": "qwen"},\n  "agent": {"adapter": "command", "command": "pi {prompt_file}"}\n}\n'
    p = write("pasted", text)
    out = ladder(lib, "pasted")
    assert out["checked"] and out["exit"] == 0 and out["verdict"] == "CHECKED  pasted"
    assert p.read_text() == text                                 # never rewritten
    stamp = json.loads((Path(settings.presets_dir) / ".checked" / "pasted.json").read_text())
    assert stamp["hash"] == pf.config_hash(json.loads(text)) and stamp["ok"] and stamp["smoke"] is None
    assert lib.state(lib.get("pasted")) == "checked"
    p.write_text(text.replace("qwen", "llama"))
    assert lib.state(lib.get("pasted")) == "stale"
    p.write_text(json.dumps(json.loads(text), indent=4))         # spacing alone changes nothing
    assert lib.state(lib.get("pasted")) == "checked"


def test_a_failed_check_leaves_it_unchecked_and_a_proven_stamp_survives_a_recheck(lib):
    write("x", good(tasks=["no-such-room"]))
    assert ladder(lib, "x")["exit"] == 1 and lib.state(lib.get("x")) == "unchecked"
    write("x", good())
    ladder(lib, "x")
    p = lib.get("x")
    lib.set_stamp(p, {**lib.stamp(p), "smoke": {"state": "done", "acted": True, "run_id": "r1"}})
    assert lib.state(lib.get("x")) == "proven"
    ladder(lib, "x")                                             # same config: the antechamber's result stands
    assert lib.state(lib.get("x")) == "proven"


def test_saved_presets_keep_their_stamp_and_a_client_cannot_write_one(tmp_path):
    ps = Presets(tmp_path / "p.json")
    ps.put("n", {"config": good(), "checked": {"hash": "forged", "ok": True}})
    assert "checked" not in ps.list()[0]
    ps.set_checked("n", {"hash": "h", "ok": True})
    ps.put("n", {"config": good(), "checked": {"hash": "forged"}})
    assert ps.list()[0]["checked"] == {"hash": "h", "ok": True}
    lib = pf.Library(settings.presets_dir, ps)
    assert lib.state(lib.get("n")) == "stale"                     # bound to a hash that is not this config's
    pc.check(lib.get("n"), lib, image_exists=lambda t: True)
    assert lib.state(lib.get("n")) == "checked" and ps.list()[0]["checked"]["hash"] == pf.config_hash(lib.get("n").config)


# ---------------- the gates ----------------
def test_the_ladder_prints_one_next_and_the_room_check_grammar(lib, capsys, monkeypatch):
    write("bad", {"label": "pi-run2", "agent": {"adapter": "command", "command": "pi"}, "tasks": ["nope"]})
    monkeypatch.setattr(pc, "image_exists", lambda tag: True)
    with pytest.raises(SystemExit) as e:
        cli.main(["preset", "check", "bad"])
    text = capsys.readouterr().out
    assert e.value.code == 1
    assert text.splitlines()[0].startswith("preset check: bad  (file: ") and text.splitlines()[1] == "on paper"
    assert sum(1 for x in text.splitlines() if x.startswith("NEXT: ")) == 1
    assert "  FAIL  shape" in text and 'the field "command" inside "agent"' in text
    assert text.rstrip().endswith("gates on paper failed.") and "NOT CHECKED: " in text
    with pytest.raises(SystemExit):
        cli.main(["preset", "check", "bad", "--json"])
    out = json.loads(capsys.readouterr().out)
    assert [g["id"] for g in out["gates"]] == list(pc.PAPER) and out["exit"] == 1 and out["next"].startswith("in ")


def test_no_secrets(lib):
    token = "sk-" + "a1B2" * 8
    for name, cfg, said in (
            ("key", good(api_key="x"), "api_key holds a value"),
            ("agentkey", good(agent={"adapter": "command", "command": CMD, "api_key": "x"}), "agent.api_key holds a value"),
            ("envval", good(agent={"adapter": "console", "command": CMD, "env": ["OPENAI_API_KEY=abc"]}), "agent.env[0] holds a value"),
            ("tok", good(agent={"adapter": "command", "command": f"pi --key {token} {{prompt_file}}"}), "looks like a key"),
            ("inline", good(notes="use token=" + "Zx9" * 8), "looks like a key")):
        write(name, cfg)
        g = gate(ladder(lib, name), "no-secrets")
        assert g["state"] == "fail" and said in g["detail"] and "control.env" in g["next"], name
    write("fine", good(agent={"adapter": "command", "command": "KEY=$MY_KEY pi {prompt_file}"}))
    assert gate(ladder(lib, "fine"), "no-secrets")["state"] == "ok"


def test_named_wants_a_subject_without_counters_or_dates(lib):
    write("anon", {"agent": {"adapter": "command", "command": "./go.sh {prompt_file}"}})
    g = gate(ladder(lib, "anon"), "named")
    assert g["state"] == "fail" and '"subject": {"harness"' in g["next"] and "--harness" in g["next"]
    write("counted", good(label="pi-qwen-r3"))
    g = gate(ladder(lib, "counted"), "named")
    assert g["state"] == "fail" and '"r3"' in g["next"] and "label" in g["next"]
    write("dated", good(subject={"harness": "pi", "model": "qwen", "setup": ["2026-11-30"]}))
    assert gate(ladder(lib, "dated"), "named")["state"] == "fail"
    write("read", {"agent": {"adapter": "command", "command": "pi --model qwen-7b {prompt_file}"}})
    g = gate(ladder(lib, "read"), "named")
    assert g["state"] == "ok" and "read from the command" in g["detail"]
    write("snapshot", good(subject={"harness": "claude", "model": "sonnet-20241022"}))   # a model's own date is its name
    assert gate(ladder(lib, "snapshot"), "named")["state"] == "ok"


def test_kit_names_the_build_command(lib):
    write("kitted", good(agent={"adapter": "console", "command": "pi-room {prompt_file}", "kit": "pi"}))
    g = gate(ladder(lib, "kitted", image_exists=lambda t: False), "kit")
    assert g["state"] == "fail" and "hypercube/kit-pi:latest" in g["detail"] and "kits/pi/build.sh" in g["next"]
    write("other", good(agent={"adapter": "console", "command": "x {prompt_file}", "kit": "mine"}))
    g = gate(ladder(lib, "other", image_exists=lambda t: False), "kit")
    assert g["next"] == "build the kit from its folder (one with a bin/ folder): hypercube kit dir <folder> --name mine"
    assert "start Docker" in gate(ladder(lib, "other", image_exists=lambda t: None), "kit")["next"]
    assert gate(ladder(lib, "other"), "kit")["state"] == "ok"
    write("plain", good())
    assert gate(ladder(lib, "plain"), "kit")["state"] == "skip"


def test_environment_reads_this_shell_and_control_env(lib, monkeypatch, tmp_path):
    write("envy", good(agent={"adapter": "console", "command": CMD, "env": ["HC_TEST_KEY_A", "HC_TEST_KEY_B"]}))
    monkeypatch.delenv("HC_TEST_KEY_A", raising=False)
    monkeypatch.delenv("HC_TEST_KEY_B", raising=False)
    out = ladder(lib, "envy")
    g = gate(out, "environment")
    assert g["state"] == "fail" and g["next"].startswith("add the line HC_TEST_KEY_A=<its value> to ~/.config/hypercube/control.env")
    assert gate(out, "shape")["state"] == "ok"               # an unset variable is this gate's, not shape's
    monkeypatch.setenv("HC_TEST_KEY_A", "1")
    (tmp_path / "xdg" / "hypercube").mkdir(parents=True)
    (tmp_path / "xdg" / "hypercube" / "control.env").write_text("# keys\nHC_TEST_KEY_B=secret\n")
    g = gate(ladder(lib, "envy"), "environment")
    assert g["state"] == "ok" and "HC_TEST_KEY_B (control.env)" in g["detail"]


def test_model_asks_the_server_and_only_notes_a_missing_model(lib):
    write("local", good(agent={"adapter": "openai-tools", "endpoint": "http://127.0.0.1:8091/v1", "model": "qwen"}))
    g = gate(ladder(lib, "local", list_models=lambda u: (None, u + "/models does not answer")), "model")
    assert g["state"] == "fail" and g["next"].startswith("start the model server at http://127.0.0.1:8091/v1")
    g = gate(ladder(lib, "local", list_models=lambda u: (["llama"], u)), "model")
    assert g["state"] == "ok" and "note: the preset names qwen" in g["detail"]
    write("paid", good(agent={"adapter": "openai-tools", "endpoint": "https://api.example.com/v1", "model": "m"}))
    assert gate(ladder(lib, "paid", list_models=lambda u: pytest.fail("asked")), "model")["state"] == "skip"


def test_rooms_must_exist_be_ready_and_be_proven(lib):
    from hypercube import rooms
    rooms.new("parcel-sort")
    write("draft", good(tasks=["parcel-sort"]))
    g = gate(ladder(lib, "draft"), "rooms")
    assert g["state"] == "fail" and g["next"] == "prove it: hypercube room check parcel-sort"
    write("all", good(tasks=["all", "antechamber"]))
    assert gate(ladder(lib, "all"), "rooms")["state"] == "ok"
    write("none", good(tasks=[]))
    assert "chosen at launch" in gate(ladder(lib, "none"), "rooms")["detail"]


# ---------------- agents by reference ----------------
def test_an_agent_reference_without_agents_fails_only_the_agent_gate(lib, monkeypatch):
    monkeypatch.setitem(sys.modules, "hypercube.agents", None)   # "this version has no agents"
    write("byref", {"subject": {"harness": "pi", "model": "qwen"}, "agent": {"ref": "pi-local", "args": "--fast"}})
    out = ladder(lib, "byref")
    assert gate(out, "shape")["state"] == "ok"
    a = gate(out, "agent")
    assert (a["state"], a["detail"], a["next"]) == ("fail", "agents are not available in this version",
                                                    'write the agent\'s adapter, command and kit into the preset instead of "ref"')
    assert out["next"] == a["next"] and [g["id"] for g in out["gates"] if g["state"] == "fail"] == ["agent"]


def test_an_agent_reference_is_resolved_by_the_agents_module(lib, monkeypatch):
    fake = types.ModuleType("hypercube.agents")
    installed = {"pi-local": True}
    fake.state = lambda ref: ({"installed": True, "detail": f"{ref} is installed", "next": ""} if installed.get(ref)
                              else {"installed": False, "detail": f"{ref} is not installed", "next": f"hypercube agent install {ref}"})
    fake.resolve = lambda a: {"adapter": "console", "command": "pi-room {prompt_file} " + a.get("args", ""), "kit": "pi"}
    monkeypatch.setitem(sys.modules, "hypercube.agents", fake)
    write("byref", {"subject": {"harness": "pi", "model": "qwen"}, "agent": {"ref": "pi-local", "args": "high"}})
    out = ladder(lib, "byref")
    assert gate(out, "agent") == {**gate(out, "agent"), "state": "ok", "detail": "pi-local is installed"}
    assert gate(out, "kit")["detail"] == "hypercube/kit-pi:latest" and out["exit"] == 0
    write("missing", {"subject": {"harness": "pi", "model": "qwen"}, "agent": {"ref": "nope"}})
    a = gate(ladder(lib, "missing"), "agent")
    assert (a["state"], a["next"]) == ("fail", "hypercube agent install nope")
    # and a launch from it sends the resolved agent
    cfg = pc.launch_config(_start_ns(["--preset", "byref"]), cli._launch_config)
    assert cfg["agent"]["adapter"] == "console" and cfg["agent"]["command"].endswith("high")


# ---------------- save, show, list, delete, and --preset ----------------
def test_save_writes_a_file_that_show_prints_and_delete_removes(capsys):
    cli.main(["preset", "save", "pi-local", "--agent-cmd", CMD, "--harness", "pi", "--model", "qwen", "--repeat", "3",
              "--notes", "my model", "fix-failing-tests"])
    said = capsys.readouterr().out
    assert "saved preset pi-local" in said and said.rstrip().endswith("NEXT: hypercube preset check pi-local")
    data = json.loads((Path(settings.presets_dir) / "pi-local.json").read_text())
    assert data == {"subject": {"harness": "pi", "model": "qwen"}, "tasks": ["fix-failing-tests"], "repeat": 3, "parallel": 1,
                    "order": "listed", "agent": {"adapter": "command", "command": CMD, "raw_prompt": False},
                    "notes": "my model", "diagnostics": {"checkpoints": False, "phases": False, "grader_detail": False, "audit_scripts": False},
                    "warden": {"enabled": True}}
    cli.main(["preset", "show", "pi-local"])
    assert json.loads(capsys.readouterr().out) == data
    cli.main(["preset", "list"])
    assert "pi-local  file    unchecked command  pi / qwen  rooms: fix-failing-tests" in capsys.readouterr().out
    cli.main(["preset", "delete", "pi-local"])
    assert not (Path(settings.presets_dir) / "pi-local.json").exists()


def test_save_refuses_a_launch_that_does_not_validate(capsys):
    with pytest.raises(SystemExit) as e:
        cli.main(["preset", "save", "bad", "--agent-cmd", "pi", "--harness", "pi", "--model", "q"])
    assert e.value.code == 1 and "agent.command" in capsys.readouterr().err
    assert not list(Path(settings.presets_dir).glob("*.json"))


def _start_ns(argv):
    a = cli.build_parser().parse_args(["campaign", "start", *argv])
    a._given = pc.fill(a)
    return a


def start_cfg(argv, monkeypatch) -> dict:
    sent = {}

    def control(path, body=None, url=None):
        if path == "/api/campaigns":
            sent.update(body)
            return {"id": "c-1", "status": "queued", "progress": {"total": 1}}
        return {}
    monkeypatch.setattr(cli, "_control", control)
    cli.main(["campaign", "start", *argv])
    return sent


def test_command_line_values_override_the_preset(monkeypatch, capsys):
    write("p", good(repeat=3, parallel=2, notes="preset notes", tasks=["fix-failing-tests"],
                    limits={"timeout_minutes": 30}, diagnostics={"checkpoints": True}))
    plain = start_cfg(["--preset", "p"], monkeypatch)
    assert (plain["repeat"], plain["parallel"], plain["tasks"], plain["notes"]) == (3, 2, ["fix-failing-tests"], "preset notes")
    assert plain["limits"] == {"timeout_minutes": 30} and plain["diagnostics"] == {"checkpoints": True}
    over = start_cfg(["--preset", "p", "calc-web", "nginx-proxy", "--repeat", "5", "--notes", "new notes", "--timeout", "9",
                      "--agent-cmd", "claude -p {prompt_file}", "--no-report", "--shuffle"], monkeypatch)
    assert over["tasks"] == ["calc-web", "nginx-proxy"] and over["repeat"] == 5 and over["notes"] == "new notes"
    assert over["limits"] == {"timeout_minutes": 9}
    assert over["agent"]["command"] == "claude -p {prompt_file}" and over["warden"] == {"enabled": False}
    assert over["order"] == "shuffled" and over["parallel"] == 2 and over["subject"]["harness"] == "pi"
    # a flag given with its default value still overrides the preset's
    dflt = start_cfg(["--preset", "p", "--repeat", "1", "--parallel", "1"], monkeypatch)
    assert (dflt["repeat"], dflt["parallel"]) == (1, 1)
    assert "not checked: hypercube preset check p" in capsys.readouterr().err


def test_without_a_preset_campaign_start_is_what_it_was(monkeypatch):
    cfg = start_cfg(["--agent-cmd", CMD, "--harness", "pi", "--model", "q"], monkeypatch)
    assert cfg["tasks"] == ["all"] and cfg["repeat"] == 1 and cfg["agent"] == {"adapter": "command", "command": CMD, "raw_prompt": False}


def test_model_overrides_an_openai_tools_agent_too(monkeypatch):
    write("o", good(agent={"adapter": "openai-tools", "endpoint": "http://127.0.0.1:1/v1", "model": "a"},
                    subject={"harness": "openai-tools", "model": "a"}))
    cfg = start_cfg(["--preset", "o", "--model", "b"], monkeypatch)
    assert cfg["agent"]["model"] == "b" and cfg["subject"]["model"] == "b"


def test_save_from_a_preset_takes_the_flags_over_it(capsys):
    write("base", good(repeat=3))
    cli.main(["preset", "save", "faster", "--preset", "base", "--repeat", "1"])
    got = json.loads((Path(settings.presets_dir) / "faster.json").read_text())
    assert got["repeat"] == 1 and got["agent"]["command"] == CMD


# ---------------- the smoke run ----------------
def smoke_run(runs: Path, cid: str, events: list, status="done", result=None, adapter="command") -> Path:
    c = runs / "_campaigns" / cid
    c.mkdir(parents=True, exist_ok=True)
    (c / "campaign.json").write_text(json.dumps({"id": cid, "status": status, "ended": time.time()}))
    d = runs / f"antechamber-{adapter}-{cid}"
    d.mkdir()
    (d / "manifest.json").write_text(json.dumps({"run_id": d.name, "campaign": cid, "label": "preset-check",
                                                 "agent": {"adapter": adapter}, "agent_result": {"status": "done", "exit_code": 0},
                                                 "result": result or {"passed": True, "score": 1.0}}))
    (d / "trace.jsonl").write_text("".join(json.dumps({"source": s, "kind": k, "data": {}}) + "\n" for s, k in events))
    return d


@pytest.mark.parametrize("adapter,events", [
    ("command", [("agent", "exec.end")]),                          # hc-exec through the hatch
    ("openai-tools", [("agent", "file.read"), ("harness", "tool.result")]),
    ("console", [("agent", "exec.end"), ("agent", "file.write")]),  # what the walls saw
])
def test_acting_is_read_off_the_agents_own_trace_events(tmp_path, adapter, events):
    smoke_run(tmp_path, "c-20260101-000000-abcd", events, adapter=adapter)
    v = pf.smoke_verdict(tmp_path, "c-20260101-000000-abcd")
    assert v["acted"] and v["passed"] and v["actions"]["total"] >= 1


def test_a_smoke_run_that_did_nothing_or_hit_an_infra_error_did_not_act(tmp_path):
    smoke_run(tmp_path, "c-20260101-000000-0001", [("harness", "exec.end"), ("reference", "exec.end")],
              result={"passed": False, "score": 0})
    v = pf.smoke_verdict(tmp_path, "c-20260101-000000-0001")
    assert not v["acted"] and "ran no command" in v["detail"]
    g = pc.judge_acts(pf.Preset("p", "file", good()), v, tmp_path)
    assert g.state == "fail" and "hc-exec" in g.next and g.next.endswith("hypercube preset check p --smoke")
    smoke_run(tmp_path, "c-20260101-000000-0002", [("agent", "exec.end")], result={"passed": False, "infra_errors": ["door-opens"]})
    v = pf.smoke_verdict(tmp_path, "c-20260101-000000-0002")
    assert not v["acted"] and v["detail"].startswith("infra error")
    smoke_run(tmp_path, "c-20260101-000000-0003", [], status="running")
    assert pf.smoke_verdict(tmp_path, "c-20260101-000000-0003") is None


def test_the_smoke_campaign_is_one_baseline_attempt_in_the_antechamber():
    cfg = pc.smoke_config(good(limits={"timeout_minutes": 60}, model_restart="x", repeat=5), "p")
    assert (cfg["label"], cfg["tasks"], cfg["repeat"], cfg["warden"]) == ("preset-check", ["antechamber"], 1, {"enabled": False})
    assert "subject" not in cfg and "limits" not in cfg and "model_restart" not in cfg
    from hypercube.control import campaigns, subjects
    v = campaigns.validate(cfg, ["antechamber"])
    assert v["label"] == "preset-check" and v["subject"] is None
    assert subjects.derive("preset-check", cfg["agent"])["baseline"]


# ---------------- the API ----------------
def test_api_file_presets_checks_and_the_smoke_stamp(tmp_path):
    pytest.importorskip("fastapi")
    from fastapi.testclient import TestClient
    from hypercube.control.auth import Auth
    from hypercube.control.server import create_app
    runs = tmp_path / "runs"
    app = create_app(runs, auth=Auth(tmp_path / "control.json", open=True), presets_path=tmp_path / "presets.json")
    app.state.campaigns.ready = lambda: False        # queued, never started: no Docker here
    c = TestClient(app)
    assert c.put("/api/presets/launch-bay", json={"config": good()}).json()["config"]["repeat"] == 3
    text = "subject: {harness: pi, model: qwen}\nagent: {adapter: command, command: 'pi {prompt_file}'}\n"
    got = c.put("/api/presets/pasted", json={"file": True, "text": text}).json()
    assert got["preset"]["source"] == "file" and got["preset"]["state"] == "checked" and got["check"]["verdict"] == "CHECKED  pasted"
    assert (Path(settings.presets_dir) / "pasted.yaml").read_text() == text
    assert c.put("/api/presets/pasted", json={"file": True, "text": text}).status_code == 409
    assert c.put("/api/presets/pasted", json={"file": True, "text": text, "replace": True}).status_code == 200
    assert c.put("/api/presets/junk", json={"file": True, "text": "[1"}).status_code == 422
    write("broken", "{")
    listing = c.get("/api/presets").json()
    assert {"saved", "builtin", "archive"} <= set(listing)
    rows = {r["name"]: r for r in listing["saved"]}
    assert (rows["pasted"]["source"], rows["launch-bay"]["source"], rows["broken"]["state"]) == ("file", "saved", "broken")
    assert rows["launch-bay"]["state"] == "unchecked" and rows["broken"]["problem"]
    assert c.get("/api/presets/pasted/file").text == text
    assert json.loads(c.get("/api/presets/launch-bay/file").text) == rows["launch-bay"]["config"]
    # paper only
    out = c.post("/api/presets/launch-bay/check", json={}).json()
    assert out["checked"] and out["campaign"] is None and c.get("/api/presets").json()["saved"][1]["state"] == "checked"
    # a smoke run is queued as a one-room baseline campaign, and the stamp waits for it
    out = c.post("/api/presets/pasted/check", json={"smoke": True}).json()
    cid = out["campaign"]
    assert cid and out["smoke"]["state"] == "running" and out["gates"][-1]["id"] == "acts"
    camp = c.get(f"/api/campaigns/{cid}").json()
    assert (camp["label"], camp["config"]["tasks"], camp["status"]) == ("preset-check", ["antechamber"], "queued")
    st = c.get(f"/api/presets/pasted/check?campaign={cid}").json()
    assert st["smoke"]["state"] == "running" and st["state"] == "checked"
    # it ends: the stamp is completed from the run's own files
    camp_file = runs / "_campaigns" / cid / "campaign.json"
    camp_file.write_text(json.dumps({**json.loads(camp_file.read_text()), "status": "done", "ended": time.time()}))
    d = runs / "antechamber-command-1"
    d.mkdir()
    (d / "manifest.json").write_text(json.dumps({"run_id": d.name, "campaign": cid, "label": "preset-check",
                                                 "agent": {"adapter": "command"}, "result": {"passed": True, "score": 1.0}}))
    (d / "trace.jsonl").write_text(json.dumps({"source": "agent", "kind": "exec.end", "data": {}}) + "\n")
    st = c.get("/api/presets/pasted/check").json()
    assert st["state"] == "proven" and st["checked"]["smoke"]["run_id"] == "antechamber-command-1"
    assert next(r for r in c.get("/api/presets").json()["saved"] if r["name"] == "pasted")["state"] == "proven"
    # a failing preset starts nothing
    write("nope", good(tasks=["no-such-room"]))
    out = c.post("/api/presets/nope/check", json={"smoke": True}).json()
    assert out["campaign"] is None and out["exit"] == 1 and out["gates"][-1]["state"] == "skip"
    assert c.delete("/api/presets/pasted").json() == {"deleted": "pasted"} and not (Path(settings.presets_dir) / ".checked" / "pasted.json").exists()
    assert c.delete("/api/presets/pasted").status_code == 404


def test_a_smoke_run_is_a_baseline_never_a_subject(tmp_path):
    from hypercube.control.store import Store
    runs = tmp_path / "runs"
    d = runs / "antechamber-command-x"
    d.mkdir(parents=True)
    (d / "manifest.json").write_text(json.dumps({"run_id": d.name, "label": "preset-check", "campaign": "c-1",
                                                 "task": {"id": "antechamber"}, "agent": {"adapter": "command", "command": CMD},
                                                 "started": "2027-01-15T08:00:00+00:00", "ended": "2027-01-15T08:01:00+00:00",
                                                 "result": {"passed": True, "score": 1.0}}))
    s = Store(runs, names_path=tmp_path / "subjects.json").summary(d.name)
    assert s["baseline"] and s["who"]["baseline"] and s["who"]["harness"] == "baseline"


def test_guide_is_short_and_has_a_whole_example(capsys):
    cli.main(["preset", "guide"])
    text = capsys.readouterr().out
    assert len(text.splitlines()) <= 55
    example = text.split("```json", 1)[1].split("```", 1)[0]
    assert pf.parse(example)["agent"]["adapter"] == "console"


def test_writes_the_walls_counted_with_a_command_still_count_as_acting(tmp_path):
    from hypercube import presetfiles
    (tmp_path / "trace.jsonl").write_text("")
    (tmp_path / "manifest.json").write_text(json.dumps({"agent_result": {"files_watched": {"by_commands": 3, "unsure": 2, "reported": 1}}}))
    got = presetfiles.actions_of(tmp_path)   # `reported` writes are file.write events in the trace, not counted twice
    assert got["commands"] == 0 and got["writes"] == 5 and got["total"] == 5
    (tmp_path / "manifest.json").write_text("{not json")
    assert presetfiles.actions_of(tmp_path)["total"] == 0
