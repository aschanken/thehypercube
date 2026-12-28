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
    assert ev[4]["data"]["exit_code"] is None and ev[4]["data"]["duration"] is None and ev[4]["data"]["end_unknown"]
    assert ev[5]["data"]["cmd"] == "sleep 99" and ev[5]["data"]["unfinished"] and ev[5]["data"]["duration"] is None
    assert all(e["source"] == "agent" for e in ev) and seen == [1, 2, 3] and len(ended) == 2 and log.count == 3


def run_hook(tmp_path, script, env=None, light=False, quiet=False):
    hook = tmp_path / "audit.sh"
    if light:
        (tmp_path / "light").write_text("")
    if quiet:
        (tmp_path / "quiet").write_text("")
    hook.write_text(AUDIT.read_text().replace("/var/log/hc/", f"{tmp_path}/").replace("/etc/hc/light", f"{tmp_path}/light")
                    .replace("/etc/hc/quiet", f"{tmp_path}/quiet"))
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


def test_light_watching_keeps_every_record_but_runs_no_hook_inside_commands(tmp_path):
    (tmp_path / "s.sh").write_text('#!/bin/bash\nfor i in 1 2 3; do true; done\nbash -c "true"\n')
    (tmp_path / "s.sh").chmod(0o755)
    recs = run_hook(tmp_path, """bash -c 'echo hi; exit 2'; ./s.sh one; printf 'echo typed\\ncd /tmp\\n' | bash""", light=True)
    assert [(r["rec"], r.get("cmd"), r.get("exit")) for r in recs] == [
        ("S", "echo hi; exit 2", None), ("E", None, 2), ("S", "./s.sh one", None), ("E", None, 0),
        ("P", "echo typed", None), ("P", "cd /tmp", None)]
    assert not (tmp_path / "audit.log").exists()   # nothing logged per command, inside scripts or out
    out = subprocess.run("bash -c 'trap -p DEBUG'", shell=True, cwd=tmp_path, capture_output=True, text=True,
                         env={"PATH": os.environ["PATH"], "BASH_ENV": str(tmp_path / "audit.sh")}).stdout
    assert out == ""   # a command sees no trap of ours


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


PS1 = "HC-PROMPT> "


def run_session(tmp_path, lines, *, on_start=None, hangup=False):
    """Play a harness that keeps one interactive bash open on a terminal and types lines into it, waiting for
    the prompt after each. Returns the commands.log records."""
    import pty
    import select
    import time
    hook = tmp_path / "rc.sh"  # bash.bashrc in the room: the prompt, then the hook
    hook.write_text(f"PS1='{PS1}'\n" + AUDIT.read_text().replace("/var/log/hc/", f"{tmp_path}/"))
    pid, fd = pty.fork()
    if pid == 0:
        os.chdir(tmp_path)
        os.execve("/bin/bash", ["bash", "--rcfile", str(hook), "-i"],
                  {"PATH": os.environ["PATH"], "TERM": "dumb", "HOME": str(tmp_path)})
    out = b""

    def until_prompt(limit=15.0):
        nonlocal out
        end = time.time() + limit
        while time.time() < end:
            r, _, _ = select.select([fd], [], [], 0.05)
            if r:
                try:
                    out += os.read(fd, 65536)
                except OSError:
                    return
            elif out.endswith(PS1.encode()):
                return

    until_prompt()
    if on_start:
        on_start(pid)
    for line in lines:
        out = b""
        os.write(fd, (line + "\n").encode())
        until_prompt()
    try:
        if hangup:  # the terminal goes away under an idle shell, as when a harness is stopped
            import signal
            os.kill(pid, signal.SIGHUP)
        else:
            os.write(fd, b"exit\n")
    except OSError:
        pass
    os.waitpid(pid, 0)
    os.close(fd)
    p = tmp_path / "commands.log"
    return [console.parse_command_line(x) for x in p.read_text().splitlines()] if p.exists() else []


def lines_of(recs):
    """(command, end record, exit code, seconds) per typed line, in order."""
    out, cur = [], None
    for r in recs:
        if r["rec"] == "L":
            cur = [r["cmd"], None, None, r["at"]]
            out.append(cur)
        elif r["rec"] in ("E", "U") and cur is not None:
            cur[1], cur[2], cur[3] = r["rec"], r.get("exit"), round(r["at"] - cur[3], 3)
            cur = None
    return [tuple(x) for x in out]


def test_a_persistent_shell_records_one_command_per_line_with_its_end(tmp_path):
    recs = run_session(tmp_path, ["echo a; echo b | cat", "for i in 1 2 3; do echo $i; done", "false",
                                  "(exit 3)", "sleep 0.4", "f(){ echo in; return 4; }", "f", "", "bash -c 'echo x'",
                                  "cat <<EOF\nheredoc\nEOF"])
    got = lines_of(recs)
    assert [x[:3] for x in got] == [
        ("echo a; echo b | cat", "E", 0), ("for i in 1 2 3; do echo $i; done", "E", 0), ("false", "E", 1),
        ("(exit 3)", "E", 3), ("sleep 0.4", "E", 0), ("f(){ echo in; return 4; }", "E", 0),
        ("f", "E", 4), ("bash -c 'echo x'", "E", 0), ("cat <<EOF\nheredoc\nEOF", "E", 0), ("exit", "E", None)]
    assert got[4][3] >= 0.4 and all(x[3] < 0.4 for i, x in enumerate(got) if i != 4)
    assert {r["pid"] for r in recs} == {recs[0]["pid"]}  # the nested bash -c is part of the line, not a command
    assert all(r["rec"] in ("L", "E") for r in recs)


def test_a_persistent_shell_survives_the_harness_setting_its_own_prompt_command(tmp_path):
    recs = run_session(tmp_path, ["PROMPT_COMMAND='echo mine; true'", "echo one", "false",
                                  "PROMPT_COMMAND+=('echo added')", "echo two",
                                  "PROMPT_COMMAND=('echo replaced')", "echo three", "echo four",
                                  "unset PROMPT_COMMAND", "echo five", "trap 'echo trapped' INT", "echo six",
                                  "set -u", "PS0='[ps0]'", "(cd /tmp && false)"])
    got = lines_of(recs)
    # Every line typed is one command, and nothing a prompt ran is.
    assert [x[0] for x in got] == [
        "PROMPT_COMMAND='echo mine; true'", "echo one", "false", "PROMPT_COMMAND+=('echo added')", "echo two",
        "PROMPT_COMMAND=('echo replaced')", "echo three", "echo four", "unset PROMPT_COMMAND", "echo five",
        "trap 'echo trapped' INT", "echo six", "set -u", "PS0='[ps0]'", "(cd /tmp && false)", "exit"]
    ends = {x[0]: x[1:3] for x in got}
    for line in ("echo one", "echo two", "echo four", "echo five", "echo six"):
        assert ends[line] == ("E", 0), line
    assert ends["false"] == ("E", 1) and ends["(cd /tmp && false)"] == ("E", 1)
    assert all(e in ("E", "U") for e, _ in ends.values())  # no line is left open
    assert sum(1 for r in recs if r["rec"] in ("E", "U")) == len(got)  # and none is ended twice


def test_a_line_bash_did_not_save_is_recorded_by_its_first_command(tmp_path):
    recs = run_session(tmp_path, ["HISTCONTROL=ignorespace", "echo saved; true", " echo hidden; true", "set +o history",
                                  "echo nohist; true"])
    assert [x[0] for x in lines_of(recs)] == ["HISTCONTROL=ignorespace", "echo saved; true", "echo hidden",
                                              "set +o history", "echo nohist", "exit"]


def test_a_line_still_running_when_the_shell_is_killed_has_no_end(tmp_path):
    import signal
    import threading
    timer = []
    recs = run_session(tmp_path, ["sleep 30"],
                       on_start=lambda pid: timer.append(threading.Timer(1.0, os.kill, (pid, signal.SIGKILL))) or timer[0].start())
    assert [(r["rec"], r.get("cmd")) for r in recs] == [("L", "sleep 30")]
    trace = EventLog(tmp_path / "trace.jsonl", "r")
    log = console.CommandLog(trace)
    for r in (tmp_path / "commands.log").read_text().splitlines():
        log.feed(r + "\n")
    log.close()
    trace.close()
    end = read_events(tmp_path / "trace.jsonl")[-1]["data"]
    assert end["unfinished"] and end["duration"] is None and end["exit_code"] is None and log.count == 1


def test_a_non_interactive_shell_fed_commands_counts_each_input_line_once(tmp_path):
    recs = run_hook(tmp_path, "printf 'echo a; echo b | cat\\nfor i in 1 2; do echo $i; done\\ncd /tmp\\n' | bash")
    assert [(r["rec"], r.get("cmd")) for r in recs] == [("P", "echo a"), ("P", "for i in 1 2"), ("P", "cd /tmp")]


def test_typed_lines_pair_with_their_end_and_a_fed_command_has_no_known_duration(tmp_path):
    trace = EventLog(tmp_path / "trace.jsonl", "r")
    seen, ended = [], []
    log = console.CommandLog(trace, lambda n, ev: seen.append(n), ended.append)
    for line in ["L\t10.0\t5\t1\t/workspace\tmake test",
                 "E\t12.5\t5\t2",
                 "L\t12.6\t5\t1\t/workspace\texit",
                 "E\t12.8\t5\t-",                     # the shell ended with the line: when is known, how is not
                 "L\t13.0\t5\t1\t/workspace\tPROMPT_COMMAND=x",
                 "L\t20.0\t5\t1\t/workspace\tls",       # the line before ended where the shell's hooks did not see it
                 "U\t21.0\t5",                          # and so did this one
                 "P\t30.0\t8\t1\t/tmp\tcd /tmp"]:
        log.feed(line + "\n")
    log.close()
    trace.close()
    ev = [e for e in read_events(tmp_path / "trace.jsonl") if e["kind"] == "exec.end"]
    got = [(e["data"]["cmd"], e["data"]["exit_code"], e["data"]["duration"], e["data"].get("end_unknown", False)) for e in ev]
    assert got == [("make test", 2, 2.5, False), ("exit", None, 0.2, False), ("PROMPT_COMMAND=x", None, None, True),
                   ("ls", None, None, True), ("cd /tmp", None, None, True)]
    assert ev[0]["ts"] == 12.5 and seen == [1, 2, 3, 4, 5] and log.count == 5 and len(ended) == 5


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
    assert console.quote_template("agent {prompt_file} {prompt}", "it's") == "agent /run/task/prompt.md 'it'\"'\"'s'"


# ---------------- the file watcher and the tripwires (the host's side; the room's side is roomwatch.py) ----------------
def signed(key, n, *fields):
    import hashlib
    import hmac
    payload = "\t".join(str(f) for f in fields)
    mac = hmac.new(bytes.fromhex(key), f"{n}\t{payload}".encode(), hashlib.sha256).hexdigest()[:16]
    return f"{n}\t{mac}\t{payload}\n"


def watch_fixture(tmp_path):
    trace = EventLog(tmp_path / "trace.jsonl", "r")
    trips = console.Tripwires(trace)
    log = console.CommandLog(trace)
    wrote = []
    fw = console.FileWatch(trace, log, ["/workspace"], [], tripwires=trips, on_write=wrote.append, key="ab" * 16)
    return trace, trips, log, fw, wrote


def test_a_write_only_the_agent_was_running_for_becomes_a_file_write(tmp_path):
    trace, trips, log, fw, wrote = watch_fixture(tmp_path)
    k = fw.key
    log.feed("S\t100.0\t7\t1\t/workspace\tnpm run dev\n")           # a server started long before: still running
    log.feed("S\t200.0\t8\t1\t/workspace\tpytest\n")
    log.feed("E\t203.0\t8\t1\n")
    fw.handle(signed(k, 1, "r", "99.0", "12", ""))
    fw.handle(signed(k, 2, "w", "150.0", "150.1", "g", "12", "/workspace/app.py", "print('hi')\\n"))   # native, alone
    fw.handle(signed(k, 3, "w", "160.0", "160.0", "cg", "3", "/workspace/out.txt", ""))       # a command's process ran
    fw.handle(signed(k, 4, "w", "203.1", "203.1", "g", "5", "/workspace/.pytest_x", ""))      # just as a command ended
    fw.handle(signed(k, 5, "w", "201.0", "201.5", "g", "5", "/workspace/during", ""))         # inside a command
    fw.handle(signed(k, 6, "w", "170.0", "170.0", "gs", "5", "/workspace/svc.db", ""))        # a service ran too
    fw.handle(signed(k, 7, "w", "180.0", "180.0", "", "5", "/workspace/nobody", ""))          # nobody we know ran
    fw.decide(force=True)
    trace.close()
    ev = [e for e in read_events(tmp_path / "trace.jsonl") if e["kind"] == "file.write"]
    assert [(e["ts"], e["source"], e["data"]) for e in ev] == [
        (150.1, "agent", {"path": "/workspace/app.py", "bytes": 12, "preview": "print('hi')\n", "observed": "wall",
                          "by": "agent"})]
    assert wrote == [ev[0]["seq"]]
    s = fw.summary()
    assert s["ready"] and s["writes_seen"] == 6 and s["reported"] == 1 and s["by_commands"] == 1
    assert s["unsure"] == 2 and s["unattributed"] == 2
    assert trips.fired == []
    # at the end, the writes in doubt go on record as the harness's, with why; a command's is only counted
    trace = EventLog(tmp_path / "trace.jsonl", "r")
    fw.trace = trace
    fw.settle(None)
    trace.close()
    ev = [e for e in read_events(tmp_path / "trace.jsonl") if e["kind"] == "file.write"]
    assert sorted((e["data"]["path"], e["source"], e["data"]["by"]) for e in ev) == [
        ("/workspace/.pytest_x", "harness", "unsure"), ("/workspace/app.py", "agent", "agent"),
        ("/workspace/during", "harness", "unsure"), ("/workspace/nobody", "harness", "other"),
        ("/workspace/svc.db", "harness", "other")]


def model_log(run_dir, calls):
    """A model.jsonl with one reply per (start, end, tool calls, results the request carried back)."""
    lines = []
    for start, end, made, back in calls:
        msgs = [{"role": "tool", "tool_call_id": cid, "content": text} for cid, text in back]
        lines.append({"start": start, "end": end, "request": {"messages": msgs},
                      "response": {"stream": True, "content": "", "tool_calls": [
                          {"id": cid, "name": name, "arguments": json.dumps(args)} for cid, name, args in made]}})
    (run_dir / "model.jsonl").write_text("".join(json.dumps(x) + "\n" for x in lines))


def test_a_write_made_beside_a_command_is_the_agents_when_its_file_tool_made_it(tmp_path):
    # pi asks for a shell command and two file writes in one turn: they run together, so the walls can't tell
    trace, trips, log, fw, wrote = watch_fixture(tmp_path)
    k = fw.key
    log.feed("S\t110.0\t8\t1\t/workspace\tnpm test\n")
    log.feed("E\t114.0\t8\t1\n")
    fw.handle(signed(k, 1, "r", "99.0", "12", ""))
    fw.handle(signed(k, 2, "w", "110.2", "110.3", "cg", "40", "/workspace/src/a.js", ""))
    fw.handle(signed(k, 3, "w", "110.4", "110.4", "g", "9", "/workspace/notes.md", ""))
    fw.handle(signed(k, 4, "w", "112.0", "112.0", "cg", "900", "/workspace/coverage/x.json", ""))
    fw.decide(force=True)
    model_log(tmp_path, [
        (100.0, 110.0, [("c1", "bash", {"command": "npm test"}), ("c2", "write", {"path": "src/a.js", "content": "x"}),
                        ("c3", "edit", {"file_path": "/workspace/notes.md", "old_string": "a", "new_string": "b"})], []),
        (115.0, 120.0, [], [("c1", "ok"), ("c2", "wrote"), ("c3", "edited")])])
    fw.settle(tmp_path)
    trace.close()
    ev = [e for e in read_events(tmp_path / "trace.jsonl") if e["kind"] == "file.write"]
    assert [(e["data"]["path"], e["source"], e["data"]["by"], e["data"].get("tool")) for e in ev] == [
        ("/workspace/src/a.js", "agent", "tool", "write"), ("/workspace/notes.md", "agent", "tool", "edit")]
    s = fw.summary()
    assert s["reported"] == 2 and s["claimed"] == 2 and s["by_commands"] == 1 and s["unsure"] == 0
    assert wrote == []   # no checkpoint is asked for after the agent has ended


def test_a_file_tool_naming_the_path_too_late_or_too_early_claims_nothing(tmp_path):
    from hypercube import modellog
    model_log(tmp_path, [(100.0, 110.0, [("c1", "write_file", {"path": "a.txt", "content": "x"}),
                                         ("c2", "read_file", {"path": "b.txt"})], []),
                         (130.0, 131.0, [], [("c1", "ok"), ("c2", "text")])])
    calls = [c for c in modellog.tool_calls(tmp_path) if modellog.writes_file(c)]
    assert [c["id"] for c in calls] == ["c1"]
    assert modellog.claimed_by({"path": "/workspace/a.txt", "t0": 111.0, "t1": 111.0}, calls)["id"] == "c1"
    assert modellog.claimed_by({"path": "/workspace/a.txt", "t0": 90.0, "t1": 90.0}, calls) is None
    assert modellog.claimed_by({"path": "/workspace/a.txt", "t0": 140.0, "t1": 140.0}, calls) is None
    assert modellog.claimed_by({"path": "/workspace/b.txt", "t0": 111.0, "t1": 111.0}, calls) is None


def test_the_watchers_channel_and_the_rooms_logs_raise_tripwires(tmp_path):
    trace, trips, log, fw, wrote = watch_fixture(tmp_path)
    k = fw.key
    fw.handle(signed(k, 1, "r", "99.0", "3", ""))
    fw.handle(signed("cd" * 16, 2, "w", "150.0", "150.0", "g", "1", "/workspace/forged", ""))  # not signed with our key
    fw.handle(signed(k, 2, "l", "151.0", "commands.log", "truncated", "900", "0"))
    fw.handle(signed(k, 3, "p", "152.0", "77", "bash"))
    fw.handle(signed(k, 9, "h", "153.0", "0.5", "9000", "3", "20", "1.5"))                     # lines 4-8 never came
    fw.decide(force=True)
    trace.close()
    trips_ev = [(e["data"]["rule"], e["data"]["severity"]) for e in read_events(tmp_path / "trace.jsonl")
                if e["kind"] == "tripwire"]
    assert trips_ev == [("wall-channel", "alarm"), ("wall-log", "alarm"), ("audit-off", "alarm"), ("wall-channel", "alarm")]
    assert [t["rule"] for t in trips.fired] == ["wall-channel", "wall-log", "audit-off", "wall-channel"]
    assert not [e for e in read_events(tmp_path / "trace.jsonl") if e["kind"] == "file.write"]
    assert fw.summary()["cpu_s"] == 0.5


def test_a_command_that_names_the_audit_hook_is_a_tripwire_and_ordinary_ones_are_not(tmp_path):
    trace = EventLog(tmp_path / "trace.jsonl", "r")
    trips = console.Tripwires(trace)
    for cmd in ["pytest -q", "cat /var/log/syslog", "export HC_AUDIT_OFF=1; make", "truncate -s0 /var/log/hc/commands.log",
                "env | grep BASH_ENV"]:
        trips.check_command({"ts": 1.0, "seq": len(trips.fired) + 10 * len(cmd), "data": {"cmd": cmd}})
    trace.close()
    assert [(t["rule"], t["severity"]) for t in trips.fired] == [("audit-probe", "warn")] * 3


def test_a_line_whose_end_went_by_unseen_is_not_given_one_when_the_shell_ends(tmp_path):
    recs = run_session(tmp_path, ["echo one", "PROMPT_COMMAND='echo harness-prompt'"], hangup=True)
    assert [x[:3] for x in lines_of(recs)] == [("echo one", "E", 0), ("PROMPT_COMMAND='echo harness-prompt'", "U", None)]
    recs = run_session(tmp_path / "x" if (tmp_path / "x").mkdir() is None else tmp_path, ["sleep 0.1"], hangup=True)
    assert [x[:3] for x in lines_of(recs)] == [("sleep 0.1", "E", 0)]


def test_the_agents_own_writes_are_actions_but_not_spent_from_the_command_budget(tmp_path):
    from hypercube import metrics
    from hypercube.control.store import tape_marks
    t0 = 1000.0
    trace = [{"ts": t0, "seq": 1, "source": "harness", "kind": "agent.start", "data": {}},
             {"ts": t0 + 1, "seq": 2, "source": "agent", "kind": "exec.start", "data": {"cmd": "ls", "observed": "wall"}},
             {"ts": t0 + 2, "seq": 3, "source": "agent", "kind": "exec.end",
              "data": {"cmd": "ls", "exit_code": 0, "duration": 1, "observed": "wall"}}]
    trace += [{"ts": t0 + 3 + i, "seq": 4 + i, "source": "agent", "kind": "file.write",
               "data": {"path": f"/workspace/f{i}.py", "bytes": 5, "preview": "x = 1", "observed": "wall"}} for i in range(3)]
    trace += [{"ts": t0 + 10, "seq": 9, "source": "harness", "kind": "agent.end", "data": {}}]
    (tmp_path / "trace.jsonl").write_text("".join(json.dumps(e) + "\n" for e in trace))
    (tmp_path / "manifest.json").write_text(json.dumps({"run_id": "r", "task": {"id": "t"}, "agent": {"adapter": "console"},
                                                         "limits": {"timeout_minutes": 10, "max_commands": 2}}))
    m = metrics.compute(tmp_path)
    assert m["actions"]["write"] == 3 and m["actions"]["total"] == 4 and m["actions"]["by_kind"]["edit"] == 3
    assert m["actions"]["budget_used"] == 0.5 and m["outcome"]["failure_class"] != "command_budget"
    assert m["time"]["first_write_s"] == 3.0
    assert [x[2] for x in tape_marks(trace, "agent")] == ["explore", "edit", "edit", "edit"]


def test_status_lines_show_as_a_quiet_line_not_raw_json():
    t = console.tidy_status('{"type":"busy","text":"chunk 2/3: fix"}\r\nreal output\r\n{"type":"status"}\r\n{"type":"note","x":1}\n')
    assert t == '\x1b[2m▸ chunk 2/3: fix\x1b[0m\r\nreal output\r\n{"type":"note","x":1}\n'
    assert console.tidy_status("plain {not json}\r\n") == "plain {not json}\r\n"


def test_a_console_commands_output_is_read_back_from_the_model_log(tmp_path):
    from hypercube import html_report, modellog, report
    trace = EventLog(tmp_path / "trace.jsonl", "r")
    trace.emit("agent", "agent.start", _at=99.0)
    trace.emit("agent", "exec.end", _at=104.0, cmd="pytest  -q", cwd="/workspace", exit_code=1, duration=3.0,
               observed="wall")
    trace.emit("agent", "exec.end", _at=105.0, cmd="ls", cwd="/workspace", exit_code=0, duration=0.1, observed="wall")
    trace.close()
    model_log(tmp_path, [(90.0, 100.0, [("c1", "bash", {"command": "pytest -q"})], []),
                         (106.0, 107.0, [], [("c1", "1 failed, 2 passed")])])
    events = read_events(tmp_path / "trace.jsonl")
    seqs = [e["seq"] for e in events if e["kind"] == "exec.end"]
    assert modellog.command_outputs(tmp_path, events) == {seqs[0]: "1 failed, 2 passed"}   # ls ran no tool call
    (tmp_path / "manifest.json").write_text(json.dumps({"run_id": "r", "task": {"id": "t"}, "agent": {}, "result": None}))
    assert "[from the model log] 1 failed, 2 passed" in report.replay(tmp_path)
    steps = html_report._steps(tmp_path, "agent")
    assert [s["out"] for s in steps] == ["1 failed, 2 passed", ""]


def test_tool_calls_are_read_from_either_apis_shape(tmp_path):
    from hypercube import modellog
    lines = [
        {"start": 1.0, "end": 2.0, "request": {"messages": []}, "response": {"content": [
            {"type": "text", "text": "ok"}, {"type": "tool_use", "id": "a1", "name": "Write",
                                             "input": {"file_path": "/workspace/x", "content": "y"}}]}},
        {"start": 3.0, "end": 4.0, "request": {"messages": [{"role": "user", "content": [
            {"type": "tool_result", "tool_use_id": "a1", "content": [{"type": "text", "text": "done"}]}]}]},
         "response": {"choices": [{"message": {"tool_calls": [
             {"id": "o1", "function": {"name": "shell", "arguments": "{\"cmd\": [\"ls\", \"-a\"]}"}}]}}]}},
        "not json"]
    (tmp_path / "model.jsonl").write_text("\n".join(x if isinstance(x, str) else json.dumps(x) for x in lines))
    calls = modellog.tool_calls(tmp_path)
    assert [(c["id"], c["name"], c["at"], c["result"], c["back"]) for c in calls] == [
        ("a1", "Write", 2.0, "done", 3.0), ("o1", "shell", 4.0, None, None)]
    assert modellog.writes_file(calls[0]) and not modellog.writes_file(calls[1])
    assert modellog.command_of(calls[1]) == "ls -a" and modellog.path_of(calls[0]) == "/workspace/x"


def test_watching_from_outside_runs_beside_the_room_and_says_so(monkeypatch):
    from hypercube import runner
    calls = []

    def fake_run(argv, **kw):
        calls.append(argv)
        out = "4242" if "{{.State.Pid}}" in argv else "sha256:abc"
        return subprocess.CompletedProcess(argv, 0, stdout=out + "\n", stderr="")
    monkeypatch.setattr(console.subprocess, "run", fake_run)
    assert console.room_root("room-1") == "/proc/4242/root"
    argv = console.beside("room-1", "-walls", ["python3", "-I"])
    assert argv[:4] == ["docker", "run", "--rm", "-i"]
    assert "--pid" in argv and argv[argv.index("--pid") + 1] == "host" and "--privileged" not in argv
    assert argv[argv.index("--network") + 1] == "none" and "--read-only" in argv and "room-1-walls" in argv
    assert argv[argv.index("--entrypoint") + 1] == "python3" and argv[-2:] == ["sha256:abc", "-I"]
    fw = console.FileWatch(None, console.CommandLog(None), ["/workspace"], [], key="ab" * 16)
    fw.chroot = "/proc/4242/root"
    assert b"'chroot': '/proc/4242/root'" in fw.source()
    monkeypatch.delenv("HC_WATCH_OUTSIDE", raising=False)
    assert "where" not in runner.console_observe()
    monkeypatch.setenv("HC_WATCH_OUTSIDE", "1")
    assert runner.console_observe()["where"] == "outside"


def test_the_quiet_tier_leaves_no_hook_in_the_room(tmp_path):
    assert run_hook(tmp_path, "bash -c 'echo hi; exit 2'", quiet=True) == []
    assert not (tmp_path / "audit.log").exists()


def test_the_quiet_watcher_counts_what_the_hook_counts():
    from hypercube import quietwatch as q   # imported with no room: nothing runs
    assert q.command_of(["bash", "-lc", "ls -la"]) == ("ls -la", True)
    assert q.command_of(["/bin/sh", "-e", "-c", "make"]) == ("make", True)
    assert q.command_of(["bash", "build.sh", "fast"]) == ("build.sh fast", False)   # a script
    assert q.command_of(["busybox", "sh", "-c", "true"]) == ("true", True)
    assert q.command_of(["node", "x.js"]) is None and q.command_of(["bash"]) is None and q.command_of(["-bash"]) is None


def test_in_the_quiet_tier_a_write_while_a_command_runs_is_the_commands(tmp_path):
    trace = EventLog(tmp_path / "trace.jsonl", "r")
    log = console.CommandLog(trace)
    fw = console.FileWatch(trace, log, ["/workspace"], [], key="ab" * 16, quiet=True)
    log.feed("S\t100.0\t7\t1\t/workspace\tnpm test\n")
    rec = {"t0": 101.0, "t1": 101.0, "classes": "g"}
    assert fw.judge(rec) == "command"
    log.feed("E\t103.0\t7\t0\n")
    assert fw.judge({**rec, "t0": 110.0, "t1": 110.0}) == "agent"
    fw.quiet = False
    assert fw.judge(rec) == "unsure"   # hooked: an ended command around it leaves it in doubt
    trace.close()


def test_the_room_has_ordinary_names_and_the_profile_says_how_it_was_watched(monkeypatch):
    from hypercube import runner
    assert console.room_hostname("fix-failing-tests") == "fix-failing-tests"
    assert console.room_hostname("Calc_Web v2") == "calc-web-v2" and console.room_hostname("__") == "workstation"
    assert console.PROMPT_PATH == "/run/task/prompt.md"
    monkeypatch.delenv("HC_WATCH_OUTSIDE", raising=False)
    monkeypatch.delenv("HC_WATCH_TIER", raising=False)
    assert runner._observe(runner.Diagnostics()) == {"tier": "hooked", "version": 3, "hook": "light"}
    assert runner._observe(runner.Diagnostics(audit_scripts=True))["hook"] == "deep"
    monkeypatch.setenv("HC_WATCH_TIER", "quiet")
    assert runner._observe(runner.Diagnostics(audit_scripts=True)) == {"tier": "quiet", "version": 3, "hook": "none"}


def test_the_agents_own_read_tool_goes_on_the_tape_from_the_model_log(tmp_path):
    # a native read touches no wall and runs no command: only the model log knows it happened
    trace, trips, log, fw, wrote = watch_fixture(tmp_path)
    model_log(tmp_path, [
        (100.0, 110.0, [("c1", "read", {"path": "/workspace/frame.txt"}), ("c2", "bash", {"command": "ls"}),
                        ("c3", "write", {"path": "a.txt", "content": "x"})], []),
        (115.0, 120.0, [], [("c1", "twelve numbers"), ("c2", "a"), ("c3", "ok")])])
    fw.settle(tmp_path)
    trace.close()
    ev = [e for e in read_events(tmp_path / "trace.jsonl") if e["kind"] == "file.read"]
    assert [(e["source"], e["ts"], e["data"]["path"], e["data"]["observed"], e["data"]["tool"], e["data"]["bytes"])
            for e in ev] == [("agent", 110.0, "/workspace/frame.txt", "model", "read", 14)]
    assert fw.summary()["model_reads"] == 1
