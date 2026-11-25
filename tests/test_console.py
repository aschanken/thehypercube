"""Console mode without Docker: the recording format, the room's command log, the transcript tap, reenactment."""

import json
import os
import subprocess
from pathlib import Path

import pytest

from hypercube import adapters, console
from hypercube.trace import EventLog, read_events

AUDIT = Path(__file__).resolve().parent.parent / "hypercube" / "images" / "base" / "audit.sh"


def cast_lines(path):
    lines = path.read_text().splitlines()
    return json.loads(lines[0]), [json.loads(x) for x in lines[1:]]


def test_cast_is_asciicast_v3_with_gaps_between_events(tmp_path):
    w = console.CastWriter(tmp_path / "console.cast", cols=100, rows=30, started=1000.0, title="room", command="agent {prompt}")
    w.output(b"hello\r\n", at=1000.5)
    w.marker("time limit reached", at=1002.0)
    w.output("bye", at=1002.25)
    w.close(exit_code=0, at=1003.0)
    head, events = cast_lines(tmp_path / "console.cast")
    assert head["version"] == 3 and head["term"] == {"cols": 100, "rows": 30, "type": "xterm-256color"}
    assert head["timestamp"] == 1000 and head["title"] == "room"
    assert events == [[0.5, "o", "hello\r\n"], [1.5, "m", "time limit reached"], [0.25, "o", "bye"], [0.75, "x", "0"]]
    meta = json.loads((tmp_path / "console.json").read_text())
    assert meta["mode"] == "recorded" and meta["started"] == 1000.0 and meta["ended"] == 1003.0
    assert meta["events"] == 4 and meta["bytes"] == 10 and meta["exit_code"] == 0 and not meta["capped"]


def test_cast_keeps_split_characters_whole_and_masks_secrets(tmp_path):
    w = console.CastWriter(tmp_path / "console.cast", cols=80, rows=24, started=0.0, secrets=["sk-live-123456", "abc"])
    snow = "☃".encode()
    w.output(snow[:1], at=1)
    w.output(snow[1:] + b" key=sk-live-123456 abc", at=2)
    w.close(at=3)
    _, events = cast_lines(tmp_path / "console.cast")
    assert events == [[2.0, "o", "☃ key=[secret] abc"]]  # a three-letter "secret" is too short to mask safely


def test_cast_stops_at_its_limit_and_says_so(tmp_path):
    w = console.CastWriter(tmp_path / "console.cast", cols=80, rows=24, started=0.0, limit=10)
    w.output(b"12345678", at=1)
    w.output(b"12345678", at=2)
    w.output(b"more", at=3)
    w.close(exit_code=1, at=4)
    _, events = cast_lines(tmp_path / "console.cast")
    assert [e[1] for e in events] == ["o", "m", "o", "x"] and "size limit" in events[2][2]
    assert json.loads((tmp_path / "console.json").read_text())["capped"]


def test_line_tap_finds_json_events_and_skips_repaints(tmp_path):
    t = EventLog(tmp_path / "transcript.jsonl", "r")
    tap = console.LineTap(t, secrets=["hunter2-hunter2"])
    tap.feed(b'plain line\r\n{"type":"status","text":"chunk 1"}\r\n\x1b[2J\x1b[Hrepaint\r\n')
    tap.feed(b'spin 1\rspin 2\rsettled hunter2-hunter2\n\x1b[32m{"type":"usage","input_tokens":5}\r\ntail')
    tap.close()
    t.close()
    got = [(e["kind"], e["data"].get("line") or e["data"].get("event")) for e in read_events(tmp_path / "transcript.jsonl")]
    assert got == [("stdout", "plain line"), ("stdout.json", {"type": "status", "text": "chunk 1"}),
                   ("stdout", "settled [secret]"), ("stdout.json", {"type": "usage", "input_tokens": 5}), ("stdout", "tail")]


def test_command_log_becomes_trace_events(tmp_path):
    trace = EventLog(tmp_path / "trace.jsonl", "r")
    seen, ended = [], []
    log = console.CommandLog(trace, lambda n, ev: seen.append(n), ended.append)
    for line in ["S\t100.5\t7\t1\t/workspace\tpytest -q\\n# two\\tcols",
                 "S\t101.0\t9\t1\t/workspace/src\tsleep 99",
                 "E\t103.0\t7\t2",
                 "P\t104.0\t11\t1\t/tmp\tcd /tmp",
                 "garbage", "E\t105\t999\t0"]:
        log.feed(line + "\n")
    log.close()
    trace.close()
    ev = read_events(tmp_path / "trace.jsonl")
    assert [(e["kind"], e["ts"]) for e in ev] == [("exec.start", 100.5), ("exec.start", 101.0), ("exec.end", 103.0),
                                                   ("exec.start", 104.0), ("exec.end", 104.0), ("exec.end", ev[-1]["ts"])]
    assert ev[0]["data"] == {"cmd": "pytest -q\n# two\tcols", "cwd": "/workspace", "observed": "wall"}
    assert ev[2]["data"]["exit_code"] == 2 and ev[2]["data"]["duration"] == 2.5 and ev[2]["data"]["observed"] == "wall"
    assert ev[4]["data"]["exit_code"] is None and ev[4]["data"]["duration"] == 0
    assert ev[5]["data"]["cmd"] == "sleep 99" and ev[5]["data"]["unfinished"] and ev[5]["data"]["duration"] is None
    assert all(e["source"] == "agent" for e in ev) and seen == [1, 2, 3] and len(ended) == 2 and log.count == 3


def run_hook(tmp_path, script, env=None):
    hook = tmp_path / "audit.sh"
    hook.write_text(AUDIT.read_text().replace("/var/log/hc/", f"{tmp_path}/"))
    subprocess.run(script, shell=True, cwd=tmp_path, env={"PATH": os.environ["PATH"], "BASH_ENV": str(hook), **(env or {})},
                   capture_output=True, timeout=30)
    p = tmp_path / "commands.log"
    return [console.parse_command_line(x) for x in p.read_text().splitlines()] if p.exists() else []


def test_room_logs_each_top_level_command_once(tmp_path):
    recs = run_hook(tmp_path, """bash -c 'echo hi; bash -c "echo nested"; exit 2'; bash -lc 'printf "a\\tb\\n" | cat'""")
    assert [(r["rec"], r.get("cmd"), r.get("exit")) for r in recs] == [
        ("S", 'echo hi; bash -c "echo nested"; exit 2', None), ("E", None, 2),
        ("S", 'printf "a\\tb\\n" | cat', None), ("E", None, 0)]
    assert recs[0]["cwd"] == str(tmp_path) and recs[1]["pid"] == recs[0]["pid"] and recs[1]["at"] >= recs[0]["at"]
    assert len((tmp_path / "audit.log").read_text().splitlines()) >= 5  # the fine-grained log is still kept


def test_room_logs_scripts_and_typed_commands(tmp_path):
    (tmp_path / "s.sh").write_text('#!/bin/bash\necho in script\nbash -c "true"\n')
    (tmp_path / "s.sh").chmod(0o755)
    recs = run_hook(tmp_path, "./s.sh one; printf 'echo typed\\ncd /tmp\\n' | bash")
    assert [(r["rec"], r.get("cmd")) for r in recs] == [("S", "./s.sh one"), ("E", None), ("P", "echo typed"), ("P", "cd /tmp")]


def test_an_agent_written_in_bash_is_not_a_command_but_its_commands_are(tmp_path):
    (tmp_path / "agent.sh").write_text('#!/bin/bash\necho agent\nbash -c "echo one"\nbash -c "exit 4"\n')
    (tmp_path / "agent.sh").chmod(0o755)
    recs = run_hook(tmp_path, "__HC_AGENT_PID=$$; export __HC_AGENT_PID; ./agent.sh; true")
    assert [(r["rec"], r.get("cmd"), r.get("exit")) for r in recs] == [("S", "echo one", None), ("E", None, 0),
                                                                        ("S", "exit 4", None), ("E", None, 4)]


def test_audit_off_keeps_the_harness_out_of_the_log(tmp_path):
    assert run_hook(tmp_path, "bash -c 'echo grader'", {"HC_AUDIT_OFF": "1"}) == []


def hatch_events():
    mk = lambda seq, ts, source, kind, **d: {"ts": ts, "seq": seq, "run": "r", "source": source, "kind": kind, "data": d}
    return [mk(1, 10.0, "harness", "agent.start"),
            mk(2, 11.0, "agent", "exec.start", cmd="ls", cwd="/workspace"),
            mk(3, 11.5, "agent", "exec.end", cmd="ls", cwd="/workspace", exit_code=0, stdout="a.py\nb.py\n", stderr=""),
            mk(4, 12.0, "harness", "exec.end", cmd="find /", stdout="not the agent's"),
            mk(5, 13.0, "agent", "file.write", path="/workspace/a.py", bytes=12),
            mk(6, 14.0, "agent", "exec.start", cmd="pytest", cwd="/workspace"),
            mk(7, 16.0, "agent", "exec.end", cmd="pytest", cwd="/workspace", exit_code=1, stdout="1 failed", stderr="boom\n"),
            mk(8, 17.0, "harness", "agent.end")]


def test_reenacted_console_follows_the_trace_and_says_what_it_is(tmp_path):
    meta = console.reenact(hatch_events(), tmp_path / "console.cast", title="calc-web")
    head, events = cast_lines(tmp_path / "console.cast")
    assert meta["mode"] == "reenacted" and meta["started"] == 10.0 and meta["ended"] == 17.0
    text = "".join(e[2] for e in events if e[1] == "o")
    assert "ls" in text and "a.py\r\nb.py\r\n" in text and "not the agent's" not in text
    assert "[wrote /workspace/a.py, 12 bytes]" in text and "1 failed\r\nboom\r\n" in text and "[exit 1]" in text
    gaps = [e[0] for e in events]
    assert gaps[0] == 1.0 and round(sum(gaps), 6) == 6.0  # the first command a second in; the last output at 16.0


def test_reenactment_can_withhold_output_and_needs_an_agent(tmp_path):
    console.reenact(hatch_events(), tmp_path / "console.cast", withhold=True)
    text = (tmp_path / "console.cast").read_text()
    assert "a.py\\r\\nb.py" not in text and "output withheld" in text and "pytest" in text
    assert console.reenact([], tmp_path / "x" / "console.cast") is None


def test_sizes_env_and_adapter_description(monkeypatch):
    assert console.parse_size(None) == (120, 36) and console.parse_size("100x30") == (100, 30)
    for bad in ("big", "10x10", "500x50"):
        with pytest.raises(ValueError):
            console.parse_size(bad)
    monkeypatch.setenv("MY_KEY", "sk-abcdef-123456")
    assert console.agent_launch_env(["MY_KEY", "IS_SANDBOX=1"]) == {"MY_KEY": "sk-abcdef-123456", "IS_SANDBOX": "1"}
    with pytest.raises(ValueError):
        console.agent_launch_env(["NOT_SET_ANYWHERE_42"])
    a = adapters.make("console", agent_cmd="pi -p {prompt}", agent_kit="pi", agent_allow=["api.anthropic.com, openrouter.ai"],
                      agent_relay=["8091", "9000=llm.lan:8000"], agent_env=["MY_KEY"], console_size="100x30")
    d = a.describe()
    assert d == {"adapter": "console", "command": "pi -p {prompt}", "size": "100x30", "kit": "hypercube/kit-pi:latest",
                 "allow": ["api.anthropic.com", "openrouter.ai"], "env": ["MY_KEY"],
                 "relays": [{"port": 8091, "host": "host.docker.internal", "to_port": 8091},
                            {"port": 9000, "host": "llm.lan", "to_port": 8000}]}
    assert "sk-abcdef" not in json.dumps(d)
    assert a.sandbox_options()["kit_image"] == "hypercube/kit-pi:latest"
    assert adapters.make("noop").sandbox_options() == {}
    assert console.quote_template("agent {prompt_file} {prompt}", "it's") == "agent /hc/agent/prompt.txt 'it'\"'\"'s'"
