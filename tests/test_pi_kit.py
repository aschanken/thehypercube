"""The pi kit: pi-room runs pi in JSON mode and prints its progress to the room's terminal as it happens."""
import hashlib
import http.server
import json
import os
import platform
import re
import select
import shutil
import signal
import subprocess
import textwrap
import threading
from pathlib import Path

import pytest

from hypercube import console

KIT = Path(__file__).resolve().parent.parent / "kits" / "pi"
RUNNER = KIT / "lib" / "pi-room-run.mjs"
NODE = shutil.which("node")
pytestmark = pytest.mark.skipif(not NODE, reason="needs node on this machine")


def stub(tmp_path: Path, body: str) -> Path:
    """A stand-in for pi's cli.js: `emit(event)` writes one JSON line, as `pi --mode json` does."""
    p = tmp_path / "cli.mjs"
    p.write_text("const emit = (e) => process.stdout.write(JSON.stringify(e) + '\\n');\n"
                 "const sleep = (ms) => new Promise((ok) => setTimeout(ok, ms));\n" + textwrap.dedent(body))
    return p


def run(tmp_path: Path, body: str) -> subprocess.CompletedProcess:
    return subprocess.run([NODE, str(RUNNER), str(stub(tmp_path, body))], capture_output=True, text=True, timeout=15)


def end(role: str = "assistant", content=None, stop: str = "stop", **extra) -> str:
    return "emit(" + json.dumps({"type": "message_end", "message": {"role": role, "content": content or [], "stopReason": stop, **extra}}) + ");\n"


def delta(kind: str, text: str, index: int = 0) -> str:
    return "emit(" + json.dumps({"type": "message_update", "assistantMessageEvent": {"type": kind, "contentIndex": index, "delta": text}}) + ");\n"


def test_text_is_on_the_screen_before_pi_has_finished(tmp_path):
    cli = stub(tmp_path, delta("text_delta", "reading the code first\n") + "await sleep(20000);\n")
    p = subprocess.Popen([NODE, str(RUNNER), str(cli)], stdout=subprocess.PIPE)
    try:
        seen = b""
        signal.signal(signal.SIGALRM, lambda *_: (_ for _ in ()).throw(TimeoutError("nothing was printed while pi ran")))
        signal.alarm(10)
        while b"reading the code first" not in seen:
            chunk = os.read(p.stdout.fileno(), 4096)
            assert chunk, seen
            seen += chunk
        assert p.poll() is None
    finally:
        signal.alarm(0)
        p.kill()
        p.wait()


def test_a_partial_line_is_flushed_without_waiting_for_the_newline(tmp_path):
    cli = stub(tmp_path, delta("thinking_delta", "hmm, the pager") + "await sleep(20000);\n")
    p = subprocess.Popen([NODE, str(RUNNER), str(cli)], stdout=subprocess.PIPE)
    try:
        signal.signal(signal.SIGALRM, lambda *_: (_ for _ in ()).throw(TimeoutError("the partial line was held back")))
        signal.alarm(10)
        seen = b""
        while b"hmm, the pager" not in seen:
            seen += os.read(p.stdout.fileno(), 4096)
    finally:
        signal.alarm(0)
        p.kill()
        p.wait()


def test_the_prompt_thinking_text_tools_and_results_are_shown_once_each(tmp_path):
    content = [{"type": "thinking", "thinking": "look at paging"}, {"type": "text", "text": "Running the tests."}]
    r = run(tmp_path, "emit({type:'session', cwd:'/workspace/shiftkit'});\n"
            + end("user", "Make the tests pass")
            + delta("thinking_delta", "look at paging", 0)
            + delta("text_delta", "Running the tests.", 1)
            + end(content=content, stop="toolUse")
            + "emit({type:'tool_execution_start', toolCallId:'1', toolName:'bash', args:{command:'python3 -m pytest -q'}});\n"
            + "emit({type:'tool_execution_end', toolCallId:'1', toolName:'bash', isError:false, durationMs:1500,"
              " result:{content:[{type:'text', text:'60 passed'}]}});\n")
    assert r.returncode == 0, r.stderr
    out = r.stdout
    for want in ("/workspace/shiftkit", "Make the tests pass", "look at paging", "Running the tests.", "bash", "python3 -m pytest -q", "60 passed", "1.5s"):
        assert out.count(want) == 1, (want, out)
    assert out.index("look at paging") < out.index("Running the tests.") < out.index("python3 -m pytest -q") < out.index("60 passed")


def test_a_message_that_never_streamed_is_printed_when_it_ends(tmp_path):
    r = run(tmp_path, end(content=[{"type": "text", "text": "All 60 tests pass."}]))
    assert r.stdout.count("All 60 tests pass.") == 1


def test_file_tools_name_the_file_and_a_long_write_shows_signs_of_life(tmp_path):
    body = "emit({type:'message_update', assistantMessageEvent:{type:'toolcall_start', contentIndex:0, toolName:'write', id:'w'}});\n"
    body += delta("toolcall_delta", "x" * 600) * 4
    body += "emit({type:'tool_execution_start', toolCallId:'w', toolName:'write', args:{path:'test/a.test.ts', content:'a\\nb\\nc\\n'}});\n"
    r = run(tmp_path, body)
    assert "composing write" in r.stdout and "...." in r.stdout
    assert "test/a.test.ts" in r.stdout and "3 lines" in r.stdout
    assert "x" * 100 not in r.stdout


def test_ls_grep_and_find_calls_are_formatted_readably(tmp_path):
    body = (
        "emit({type:'tool_execution_start', toolCallId:'1', toolName:'ls', args:{path:'src'}});\n"
        "emit({type:'tool_execution_start', toolCallId:'2', toolName:'ls', args:{}});\n"
        "emit({type:'tool_execution_start', toolCallId:'3', toolName:'grep', args:{pattern:'TODO', path:'src'}});\n"
        "emit({type:'tool_execution_start', toolCallId:'4', toolName:'grep', args:{pattern:'TODO'}});\n"
        "emit({type:'tool_execution_start', toolCallId:'5', toolName:'find', args:{pattern:'*.py', path:'tests'}});\n"
        "emit({type:'tool_execution_start', toolCallId:'6', toolName:'find', args:{}});\n"
    )
    r = run(tmp_path, body)
    assert r.returncode == 0, r.stderr
    shown = re.sub(r"\x1b\[[0-9;]*m", "", r.stdout)
    for expected in (
        "▶ ls  src",
        "▶ ls  .",
        "▶ grep  TODO in src",
        "▶ grep  TODO",
        "▶ find  *.py in tests",
        "▶ find  .",
    ):
        assert expected in shown, (expected, shown)
    assert "{" not in shown


def test_long_output_keeps_its_head_and_tail(tmp_path):
    text = "\n".join(f"line {i}" for i in range(200)) + "\n" + "y" * 5000
    r = run(tmp_path, "emit({type:'tool_execution_end', toolName:'bash', isError:true, result:{content:[{type:'text', text:" + json.dumps(text) + "}]}});\n")
    shown = re.sub("\x1b\\[[0-9;]*m", "", r.stdout)
    assert "line 0\n" in shown and "line 100\n" not in shown and "line 199\n" in shown
    assert "lines not shown" in shown and "failed" in shown
    assert max(len(x) for x in shown.splitlines()) < 400


def test_control_sequences_from_the_model_or_a_tool_never_reach_the_terminal(tmp_path):
    nasty = "a\x1b[2Jb\x1b]0;title\x07c\rd\x00e"
    r = run(tmp_path, delta("text_delta", nasty)
            + "emit({type:'tool_execution_end', toolName:'bash', result:{content:[{type:'text', text:" + json.dumps(nasty) + "}]}});\n")
    assert "\x1b[2J" not in r.stdout and "\x1b]0" not in r.stdout and "\x07" not in r.stdout and "\x00" not in r.stdout
    assert "\r" not in r.stdout and "abc" in r.stdout


def test_a_character_split_across_two_reads_survives_and_odd_lines_pass_through(tmp_path):
    body = """
    const line = Buffer.from(JSON.stringify({type:'message_update', assistantMessageEvent:{type:'text_delta', contentIndex:0, delta:'caf\\u00e9 \\u2028 ok'}}) + '\\n');
    const cut = line.indexOf(0xc3) + 1;
    process.stdout.write(line.subarray(0, cut)); await sleep(100); process.stdout.write(line.subarray(cut));
    process.stdout.write('not json at all\\n');
    process.stdout.write('42\\nnull\\n');
    """
    r = run(tmp_path, body)
    assert r.returncode == 0, r.stderr
    assert "caf\u00e9" in r.stdout and "ok" in r.stdout and "not json at all" in r.stdout


@pytest.mark.parametrize("stop,words", [("error", "model server went away"), ("aborted", "aborted"), ("length", "output token limit")])
def test_a_reply_that_ended_badly_fails_the_run_as_print_mode_did(tmp_path, stop, words):
    extra = {"errorMessage": "model server went away"} if stop == "error" else {}
    r = run(tmp_path, end(stop=stop, **extra))
    assert r.returncode == 1 and words in r.stdout


def test_an_error_that_a_retry_recovered_from_does_not_fail_the_run(tmp_path):
    r = run(tmp_path, end(stop="error", errorMessage="529 overloaded")
            + "emit({type:'auto_retry_start', attempt:1, maxAttempts:3, delayMs:10, errorMessage:'529 overloaded'});\n"
            + end(content=[{"type": "text", "text": "done"}]))
    assert r.returncode == 0 and "retry 1 of 3" in r.stdout


def test_pi_exit_code_arguments_and_stderr_come_through(tmp_path):
    r = subprocess.run([NODE, str(RUNNER), str(stub(tmp_path, "process.stderr.write('boom: ' + process.argv.slice(2).join('|') + '\\n'); process.exitCode = 7;\n")),
                        "--mode", "json", "-p", "two words"], capture_output=True, text=True, timeout=30)
    assert r.returncode == 7 and "boom: --mode|json|-p|two words" in r.stdout


def test_a_signal_is_passed_on_to_pi(tmp_path):
    cli = stub(tmp_path, "process.on('SIGTERM', () => { emit({type:'message_update', assistantMessageEvent:{type:'text_delta', contentIndex:0, delta:'pi got it'}}); process.exitCode = 143; clearInterval(t); });\n"
                         "const t = setInterval(() => {}, 1000); process.stderr.write('up\\n');\n")
    p = subprocess.Popen([NODE, str(RUNNER), str(cli)], stdout=subprocess.PIPE)
    try:
        assert select.select([p.stdout], [], [], 10)[0], "pi's first line never arrived"
        assert p.stdout.readline() == b"up\n"
        p.send_signal(signal.SIGTERM)
        out, _ = p.communicate(timeout=10)
    finally:
        p.kill()
    assert p.returncode == 143 and b"pi got it" in out


def launch_room(tmp_path: Path, extra_env: dict | None = None, model: str = "m"):
    kit = tmp_path / "kit"
    if not kit.exists():
        shutil.copytree(KIT, kit)
        (kit / "node" / "bin").mkdir(parents=True)
        (kit / "node" / "bin" / "node").symlink_to(NODE)
        cli = kit / "pi" / "node_modules" / "@earendil-works" / "pi-coding-agent" / "dist" / "bundle" / "cli.js"
        cli.parent.mkdir(parents=True)
        (cli.parent / "package.json").write_text('{"type": "module"}')
        cli.write_text("process.stdout.write(JSON.stringify({type:'message_update', assistantMessageEvent:{type:'text_delta', contentIndex:0, delta:process.argv.slice(2).join(' ')}}) + '\\n');\n")
    work = tmp_path / "work"
    work.mkdir(exist_ok=True)
    prompt = tmp_path / "prompt.txt"
    prompt.write_text("Fix it")
    home = tmp_path / "home"
    env = {**os.environ, "HC_MODEL_URL": "http://model-host:1/v1", "PI_ROOM_MODEL": model,
           "PI_ROOM_DIR": str(work), "PI_ROOM_HOME": str(home)}
    for k in ("PI_ROOM_CTX", "HC_MODEL_CTX", "PI_ROOM_MAX_TOKENS", "PI_ROOM_THINK_BUDGET", "PI_ROOM_NO_PROMPT_HYGIENE"):
        env.pop(k, None)
    if extra_env:
        env.update(extra_env)
    r = subprocess.run([str(kit / "bin" / "pi-room"), str(prompt)], capture_output=True, text=True, timeout=30, env=env)
    models = json.loads((home / "agent" / "models.json").read_text())
    settings = json.loads((home / "agent" / "settings.json").read_text())
    return r, kit, models, settings


def test_the_launcher_starts_pi_in_json_mode_through_the_runner(tmp_path):
    r, kit, models, settings = launch_room(tmp_path)
    assert r.returncode == 0, r.stderr
    guard = str(kit / "lib" / "pi-room-guard.mjs")
    assert f"--thinking xhigh --no-extensions -e {guard}" in r.stdout
    assert "--mode json -p Fix it" in r.stdout

    expected_compat = {
        "thinkingFormat": "openai",
        "supportsReasoningEffort": True,
        "supportsDeveloperRole": False,
        "thinkingTokenBudgetField": "thinking_budget_tokens",
    }
    cost = {"input": 0, "output": 0, "cacheRead": 0, "cacheWrite": 0}
    assert set(models["providers"]) == {"room"}
    assert models["providers"]["room"] == {
        "name": "room llama.cpp",
        "baseUrl": "http://model-host:1/v1",
        "api": "openai-completions",
        "apiKey": "none",
        "compat": expected_compat,
        "models": [{
            "id": "m",
            "name": "m",
            "reasoning": True,
            "thinkingLevelMap": {"minimal": "minimal", "low": "low", "medium": "medium", "high": "high", "xhigh": "xhigh", "max": "max"},
            "contextWindow": 98304,
            "maxTokens": 32768,
            "cost": cost,
        }],
    }
    assert settings == {
        "quietStartup": True,
        "defaultTools": ["+ls", "+grep", "+find"],
        "thinkingBudgets": {"minimal": 1024, "low": 2048, "medium": 6144, "high": 8192},
        "compaction": {
            "enabled": True,
            "reserveTokens": 16384,
            "keepRecentTokens": 24000,
        },
    }
    staged_append = tmp_path / "home" / "agent" / "APPEND_SYSTEM.md"
    assert staged_append.read_text() == (KIT / "lib" / "APPEND_SYSTEM.md").read_text()


@pytest.mark.parametrize("extra_env,exp_ctx,exp_max,exp_think", [
    ({"HC_MODEL_CTX": "81920"}, 81920, 32768, 8192),
    ({"PI_ROOM_CTX": "", "HC_MODEL_CTX": "81920"}, 81920, 32768, 8192),
    ({"PI_ROOM_CTX": "65536", "HC_MODEL_CTX": "81920"}, 65536, 32768, 8192),
    ({"PI_ROOM_CTX": "bad", "HC_MODEL_CTX": "81920"}, 98304, 32768, 8192),
    ({"PI_ROOM_CTX": "0", "PI_ROOM_MAX_TOKENS": "0", "PI_ROOM_THINK_BUDGET": "-5"}, 98304, 32768, 8192),
    ({"PI_ROOM_MAX_TOKENS": "16384", "PI_ROOM_THINK_BUDGET": "16384"}, 98304, 16384, 16384),
    ({"PI_ROOM_MAX_TOKENS": "not-a-num", "PI_ROOM_THINK_BUDGET": "12.5"}, 98304, 32768, 8192),
])
def test_launcher_resolves_numeric_env_settings_with_safe_fallbacks(tmp_path, extra_env, exp_ctx, exp_max, exp_think):
    r, _, models, settings = launch_room(tmp_path, extra_env=extra_env)
    assert r.returncode == 0, r.stderr
    assert models["providers"]["room"]["models"][0]["contextWindow"] == exp_ctx
    assert models["providers"]["room"]["models"][0]["maxTokens"] == exp_max
    assert settings["thinkingBudgets"]["high"] == exp_think


def test_launcher_escapes_special_characters_in_model_name(tmp_path):
    weird = 'org/qwen-"test"\\v1'
    r, _, models, settings = launch_room(tmp_path, model=weird)
    assert r.returncode == 0, r.stderr
    assert set(models["providers"]) == {"room"}
    assert models["providers"]["room"]["models"][0]["id"] == weird
    assert models["providers"]["room"]["models"][0]["name"] == weird
    assert "modelOverrides" not in settings["compaction"]


def find_stock_pi_package() -> Path | None:
    candidates = []
    if os.environ.get("PI_KIT_SRC"):
        candidates.append(Path(os.environ["PI_KIT_SRC"]) / "pi" / "node_modules" / "@earendil-works" / "pi-coding-agent")
    candidates.append(Path.home() / ".cache" / "hypercube" / "kit-src" / "pi" / "pi" / "node_modules" / "@earendil-works" / "pi-coding-agent")
    pi_bin = shutil.which("pi")
    if pi_bin:
        resolved = Path(pi_bin).resolve()
        for parent in resolved.parents:
            candidates.append(parent / "node_modules" / "@earendil-works" / "pi-coding-agent")
            if parent.name == "@earendil-works":
                candidates.append(parent / "pi-coding-agent")
    releases = Path.home() / ".pi" / "agent" / "install" / "releases"
    if releases.is_dir():
        for rel in sorted(releases.iterdir(), reverse=True):
            candidates.append(rel / "node_modules" / "@earendil-works" / "pi-coding-agent")
    for candidate in candidates:
        if (candidate / "dist" / "bundle" / "cli.js").is_file():
            return candidate
    return None


def test_launcher_settings_and_models_conform_to_pi_compaction_and_schema(tmp_path):
    r, _, models, settings = launch_room(tmp_path)
    assert r.returncode == 0, r.stderr

    compaction = settings["compaction"]
    assert isinstance(compaction["enabled"], bool)
    for k in ("reserveTokens", "keepRecentTokens"):
        assert isinstance(compaction[k], int) and not isinstance(compaction[k], bool) and compaction[k] >= 0
    for override_key, override_val in compaction.get("modelOverrides", {}).items():
        assert isinstance(override_val, dict), f"compaction.modelOverrides[{override_key!r}] must be an object"

    pi_pkg = find_stock_pi_package()
    if pi_pkg is not None:
        sm_url = (pi_pkg / "dist" / "core" / "settings-manager.js").as_uri()
        agent_dir = tmp_path / "home" / "agent"
        work_dir = tmp_path / "work"
        script = f"""
        const {{ SettingsManager }} = await import({json.dumps(sm_url)});
        const sm = SettingsManager.create({json.dumps(str(work_dir))}, {json.dumps(str(agent_dir))});
        console.log(JSON.stringify({{
          compaction: sm.getCompactionSettings({{ provider: "room", id: "m" }}),
          budgets: sm.getThinkingBudgets(),
          tools: sm.getDefaultTools(),
        }}));
        """
        res = subprocess.run([NODE, "--input-type=module", "-e", script], capture_output=True, text=True, timeout=15)
        assert res.returncode == 0, res.stderr
        loaded = json.loads(res.stdout)
        assert loaded["compaction"] == {"enabled": True, "reserveTokens": 16384, "keepRecentTokens": 24000}
        assert loaded["budgets"] == {"minimal": 1024, "low": 2048, "medium": 6144, "high": 8192}
        assert loaded["tools"] == ["read", "bash", "edit", "write", "ls", "grep", "find"]


def test_launcher_runs_live_two_turn_session_with_stock_pi(tmp_path):
    pi_pkg = find_stock_pi_package()
    if pi_pkg is None:
        pytest.skip("stock pi-coding-agent not installed locally")

    captured = []

    class Handler(http.server.BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def do_GET(self):
            if self.path == "/v1/models":
                body = json.dumps({"data": [{"id": "mock-model"}]}).encode()
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)
                return
            self.send_response(404)
            self.end_headers()

        def do_POST(self):
            length = int(self.headers.get("Content-Length", "0"))
            captured.append(json.loads(self.rfile.read(length)))
            self.send_response(200)
            self.send_header("Content-Type", "text/event-stream")
            self.end_headers()
            if len(captured) == 1:
                chunks = [
                    {"id": "1", "object": "chat.completion.chunk", "choices": [{"index": 0, "delta": {"role": "assistant", "tool_calls": [{"index": 0, "id": "call_1", "type": "function", "function": {"name": "bash", "arguments": "{\"command\":\"sleep 3\"}"}}]}, "finish_reason": None}]},
                    {"id": "1", "object": "chat.completion.chunk", "choices": [{"index": 0, "delta": {}, "finish_reason": "tool_calls"}]},
                ]
            else:
                chunks = [
                    {"id": "2", "object": "chat.completion.chunk", "choices": [{"index": 0, "delta": {"role": "assistant", "content": "Done"}, "finish_reason": None}]},
                    {"id": "2", "object": "chat.completion.chunk", "choices": [{"index": 0, "delta": {}, "finish_reason": "stop"}]},
                ]
            for chunk in chunks:
                self.wfile.write(f"data: {json.dumps(chunk)}\n\n".encode())
            self.wfile.write(b"data: [DONE]\n\n")
            self.wfile.flush()

    server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    try:
        kit = tmp_path / "kit"
        shutil.copytree(KIT, kit)
        (kit / "node" / "bin").mkdir(parents=True)
        (kit / "node" / "bin" / "node").symlink_to(NODE)
        pi_dst = kit / "pi" / "node_modules" / "@earendil-works" / "pi-coding-agent"
        pi_dst.parent.mkdir(parents=True)
        pi_dst.symlink_to(pi_pkg)
        work = tmp_path / "work"
        work.mkdir()
        prompt = tmp_path / "prompt.txt"
        prompt.write_text("Run sleep")
        home = tmp_path / "home"
        env = {
            **os.environ,
            "HC_MODEL_URL": f"http://127.0.0.1:{server.server_port}/v1",
            "PI_ROOM_DIR": str(work),
            "PI_ROOM_HOME": str(home),
            "PI_ROOM_BASH_TIMEOUT": "1",
        }
        r = subprocess.run([str(kit / "bin" / "pi-room"), str(prompt)], capture_output=True, text=True, timeout=30, env=env)
    finally:
        server.shutdown()

    assert r.returncode == 0, (r.stdout, r.stderr)
    assert len(captured) == 2
    assert captured[0].get("reasoning_effort") == "xhigh"
    assert captured[0].get("thinking_budget_tokens") == 8192
    assert [t["function"]["name"] for t in captured[0].get("tools", [])] == ["read", "bash", "edit", "write", "ls", "grep", "find"]
    assert "developer" not in [m["role"] for m in captured[0].get("messages", [])]
    assert "<execution_hygiene>" in str(captured[0]["messages"][0]["content"])
    tool_msg = str(captured[1]["messages"][-1]["content"])
    assert "Command timed out after 1 seconds" in tool_msg
    assert "[pi: tool=" in tool_msg and "| elapsed=" in tool_msg
    assert "Done" in r.stdout


@pytest.mark.parametrize("env_val,expected_timeout", [
    (None, 300),
    ("", 300),
    ("120", 120),
    ("0", None),
    ("-5", None),
    ("abc", None),
])
def test_bash_timeout_guard_injects_default_and_preserves_explicit_timeout(env_val, expected_timeout):
    guard_url = (KIT / "lib" / "pi-room-guard.mjs").as_uri()
    script = f"""
    const mod = await import({json.dumps(guard_url)});
    const handlers = {{}};
    mod.default({{ on: (name, fn) => {{ handlers[name] = fn; }} }});
    const omitted = {{ toolName: 'bash', input: {{ command: 'sleep 1' }} }};
    const explicit = {{ toolName: 'bash', input: {{ command: 'sleep 1', timeout: 45 }} }};
    const nonBash = {{ toolName: 'read', input: {{ path: 'a.txt' }} }};
    if (handlers.tool_call) {{
      handlers.tool_call(omitted);
      handlers.tool_call(explicit);
      handlers.tool_call(nonBash);
    }}
    console.log(JSON.stringify({{
      registered: Boolean(handlers.tool_call),
      omitted: omitted.input.timeout ?? null,
      explicit: explicit.input.timeout ?? null,
      nonBash: nonBash.input.timeout ?? null,
    }}));
    """
    env = {k: v for k, v in os.environ.items() if k != "PI_ROOM_BASH_TIMEOUT"}
    if env_val is not None:
        env["PI_ROOM_BASH_TIMEOUT"] = env_val
    r = subprocess.run([NODE, "--input-type=module", "-e", script], capture_output=True, text=True, timeout=15, env=env)
    assert r.returncode == 0, r.stderr
    got = json.loads(r.stdout)
    assert got["registered"] is (expected_timeout is not None)
    assert got["omitted"] == expected_timeout
    assert got["explicit"] == 45
    assert got["nonBash"] is None


def run_guard_compaction(initial_level: str, events: list[str], extra_env: dict[str, str] | None = None,
                         change_after_event: tuple[int, str] | None = None) -> dict:
    guard_url = (KIT / "lib" / "pi-room-guard.mjs").as_uri()
    script = f"""
    const mod = await import({json.dumps(guard_url)});
    const handlers = {{}};
    let level = {json.dumps(initial_level)};
    const setCalls = [];
    mod.default({{
      on: (name, fn) => {{ handlers[name] = fn; }},
      getThinkingLevel: () => level,
      setThinkingLevel: (next) => {{ level = next; setCalls.push(next); }},
    }});
    const events = {json.dumps(events)};
    const changeAfter = {json.dumps(change_after_event)};
    const levelsAfterEvents = [];
    for (let i = 0; i < events.length; i++) {{
      if (handlers[events[i]]) handlers[events[i]]({{}});
      levelsAfterEvents.push(level);
      if (changeAfter && changeAfter[0] === i) level = changeAfter[1];
    }}
    console.log(JSON.stringify({{
      registeredCompact: Boolean(handlers.session_before_compact),
      registeredToolCall: Boolean(handlers.tool_call),
      finalLevel: level,
      setCalls,
      levelsAfterEvents,
    }}));
    """
    env = {k: v for k, v in os.environ.items() if k not in ("PI_ROOM_BASH_TIMEOUT", "PI_ROOM_COMPACT_THINKING")}
    if extra_env:
        env.update(extra_env)
    r = subprocess.run([NODE, "--input-type=module", "-e", script], capture_output=True, text=True, timeout=15, env=env)
    assert r.returncode == 0, r.stderr
    return json.loads(r.stdout)


@pytest.mark.parametrize("restore_event", ["session_compact", "session_compact_failed", "turn_start"])
def test_compaction_thinking_guard_lowers_and_restores_across_events(restore_event):
    got = run_guard_compaction(
        "xhigh",
        ["session_before_compact", "session_before_compact", restore_event, "turn_start"],
        change_after_event=(2, "medium"),
    )
    assert got["registeredCompact"] is True
    assert got["levelsAfterEvents"][:3] == ["low", "low", "xhigh"]
    assert got["setCalls"] == ["low", "xhigh"]
    assert got["finalLevel"] == "medium"


@pytest.mark.parametrize("initial,env_val,expected_during,expected_calls,expected_registered", [
    ("low", None, "low", [], True),
    ("minimal", None, "minimal", [], True),
    ("off", None, "off", [], True),
    ("medium", None, "low", ["low", "medium"], True),
    ("high", None, "low", ["low", "high"], True),
    ("xhigh", "", "low", ["low", "xhigh"], True),
    ("xhigh", "minimal", "minimal", ["minimal", "xhigh"], True),
    ("low", "high", "low", [], True),
    ("xhigh", "0", "xhigh", [], False),
    ("xhigh", "bogus", "xhigh", [], False),
])
def test_compaction_thinking_guard_preserves_lower_or_equal_levels_and_respects_env(
    initial, env_val, expected_during, expected_calls, expected_registered
):
    extra_env = {"PI_ROOM_COMPACT_THINKING": env_val} if env_val is not None else None
    got = run_guard_compaction(initial, ["session_before_compact", "session_compact"], extra_env=extra_env)
    assert got["registeredCompact"] is expected_registered
    assert got["levelsAfterEvents"][0] == expected_during
    assert got["finalLevel"] == initial
    assert got["setCalls"] == expected_calls


def test_compaction_and_bash_timeout_guards_toggle_independently():
    no_bash = run_guard_compaction("xhigh", ["session_before_compact", "session_compact"],
                                   extra_env={"PI_ROOM_BASH_TIMEOUT": "0"})
    assert no_bash["registeredToolCall"] is False
    assert no_bash["registeredCompact"] is True
    assert no_bash["setCalls"] == ["low", "xhigh"]

    no_compact = run_guard_compaction("xhigh", ["session_before_compact", "session_compact"],
                                      extra_env={"PI_ROOM_COMPACT_THINKING": "0"})
    assert no_compact["registeredToolCall"] is True
    assert no_compact["registeredCompact"] is False
    assert no_compact["setCalls"] == []


def run_guard_telemetry(events_js: str, extra_env: dict[str, str] | None = None) -> dict:
    guard_url = (KIT / "lib" / "pi-room-guard.mjs").as_uri()
    script = f"""
    const mod = await import({json.dumps(guard_url)});
    const handlers = {{}};
    mod.default({{ on: (name, fn) => {{ handlers[name] = fn; }} }});
    {events_js}
    """
    env = {
        k: v
        for k, v in os.environ.items()
        if k not in ("PI_ROOM_TELEMETRY", "PI_ROOM_CGROUP_ROOT", "PI_ROOM_HOST_CPUS", "PI_ROOM_HOST_MEM_BYTES", "PI_ROOM_COMPACT_THINKING")
    }
    if extra_env:
        env.update(extra_env)
    r = subprocess.run([NODE, "--input-type=module", "-e", script], capture_output=True, text=True, timeout=15, env=env)
    assert r.returncode == 0, r.stderr
    return json.loads(r.stdout)


def test_launcher_stages_and_disables_append_system_prompt(tmp_path):
    append_src = KIT / "lib" / "APPEND_SYSTEM.md"
    text = append_src.read_text()
    assert "<execution_hygiene>" in text and "</execution_hygiene>" in text
    assert not re.search(r"(euler|/workspace/solve|grader|/hc/|hypercube)", text, re.I)

    r1, _, _, _ = launch_room(tmp_path)
    assert r1.returncode == 0, r1.stderr
    staged = tmp_path / "home" / "agent" / "APPEND_SYSTEM.md"
    assert staged.read_text() == text

    r2, _, _, _ = launch_room(tmp_path, extra_env={"PI_ROOM_NO_PROMPT_HYGIENE": "1"})
    assert r2.returncode == 0, r2.stderr
    assert not staged.exists()


@pytest.mark.parametrize("tool_name", ["bash", "write", "edit"])
def test_telemetry_footer_annotates_mutating_tools_and_preserves_structured_content(tmp_path, tool_name):
    croot = tmp_path / "empty_cgroup"
    croot.mkdir()
    events_js = f"""
    const evWithStructured = {{
      toolName: {json.dumps(tool_name)},
      toolCallId: 'c1',
      content: [{{ type: 'text', text: 'ok\\n' }}],
      structuredContent: {{ wall_time_seconds: 2.34, extra: 'keep' }},
    }};
    const res1 = handlers.tool_result(evWithStructured);

    handlers.tool_execution_start({{ toolCallId: 'c2' }});
    await new Promise((r) => setTimeout(r, 60));
    const res2 = handlers.tool_result({{
      toolName: {json.dumps(tool_name)},
      toolCallId: 'c2',
      content: [{{ type: 'text', text: '' }}],
    }});
    handlers.tool_execution_end({{ toolCallId: 'c2' }});

    const res3 = handlers.tool_result({{
      toolName: {json.dumps(tool_name)},
      toolCallId: 'c3',
      content: [{{ type: 'image', data: 'abc', mimeType: 'image/png' }}],
    }});

    const resNonArray = handlers.tool_result({{
      toolName: {json.dumps(tool_name)},
      toolCallId: 'c4',
      content: 'not-an-array',
    }});

    console.log(JSON.stringify({{
      res1,
      hasStructuredKeyOnRes2: Object.prototype.hasOwnProperty.call(res2, 'structuredContent'),
      res2,
      res3,
      resNonArray: resNonArray === undefined ? null : resNonArray,
      origUnmutated: evWithStructured.content[0].text,
    }}));
    """
    got = run_guard_telemetry(events_js, extra_env={"PI_ROOM_CGROUP_ROOT": str(croot)})
    assert got["origUnmutated"] == "ok\n"
    assert got["res1"]["structuredContent"] == {"wall_time_seconds": 2.34, "extra": "keep"}
    lines1 = got["res1"]["content"][0]["text"].splitlines()
    assert lines1[0] == "ok"
    assert re.fullmatch(r"\[pi: tool=2\.3s \| elapsed=\d+s\]", lines1[1]), lines1

    assert got["hasStructuredKeyOnRes2"] is False
    m2 = re.fullmatch(r"\[pi: tool=(\d+\.\d)s \| elapsed=\d+s\]", got["res2"]["content"][0]["text"])
    assert m2 and float(m2.group(1)) >= 0.0

    assert len(got["res3"]["content"]) == 2
    assert got["res3"]["content"][0]["type"] == "image"
    assert re.fullmatch(r"\[pi: tool=0\.0s \| elapsed=\d+s\]", got["res3"]["content"][1]["text"])
    assert got["resNonArray"] is None


@pytest.mark.parametrize("tool_name", ["read", "ls", "grep", "find", "custom_tool"])
def test_telemetry_leaves_readonly_and_other_tools_untouched(tmp_path, tool_name):
    croot = tmp_path / "empty_cgroup"
    croot.mkdir()
    events_js = f"""
    handlers.tool_execution_start({{ toolCallId: 'r1' }});
    const out = handlers.tool_result({{
      toolName: {json.dumps(tool_name)},
      toolCallId: 'r1',
      content: [{{ type: 'text', text: 'file contents' }}],
      structuredContent: {{ text: 'file contents' }},
    }});
    handlers.tool_execution_end({{ toolCallId: 'r1' }});
    console.log(JSON.stringify({{ untouched: out === undefined }}));
    """
    got = run_guard_telemetry(events_js, extra_env={"PI_ROOM_CGROUP_ROOT": str(croot)})
    assert got["untouched"] is True


@pytest.mark.parametrize("files,host_cpus,host_mem,expected_suffix", [
    ({"cpu.max": "200000 100000\n", "memory.max": str(512 * 1024 * 1024) + "\n"}, "8", str(16 * 1024 ** 3),
     " | cpu_limit=2/8 | mem_limit=512MiB]"),
    ({"cpu.max": "150000 100000", "memory.max": str(2 * 1024 ** 3)}, "8", str(16 * 1024 ** 3),
     " | cpu_limit=1.5/8 | mem_limit=2.0GiB]"),
    ({"cpu.max": "max 100000\n", "memory.max": "max\n"}, "8", str(16 * 1024 ** 3),
     "]"),
    ({"cpu/cpu.cfs_quota_us": "300000\n", "cpu/cpu.cfs_period_us": "100000\n",
      "memory/memory.limit_in_bytes": str(1024 ** 3) + "\n"}, "8", str(16 * 1024 ** 3),
     " | cpu_limit=3/8 | mem_limit=1.0GiB]"),
    ({"cpu/cpu.cfs_quota_us": "-1\n", "cpu/cpu.cfs_period_us": "100000\n",
      "memory/memory.limit_in_bytes": "9223372036854771712\n"}, "8", str(16 * 1024 ** 3),
     "]"),
    ({"cpu.max": "800000 100000", "memory.max": str(16 * 1024 ** 3)}, "8", str(16 * 1024 ** 3),
     "]"),
    ({}, "8", str(16 * 1024 ** 3),
     "]"),
])
def test_telemetry_cgroup_limits_v2_v1_and_unconstrained(tmp_path, files, host_cpus, host_mem, expected_suffix):
    croot = tmp_path / "cgroup"
    croot.mkdir()
    for rel, content in files.items():
        p = croot / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(content)
    events_js = """
    const res = handlers.tool_result({
      toolName: 'bash',
      toolCallId: 'x',
      content: [{ type: 'text', text: 'hi' }],
    });
    console.log(JSON.stringify({ text: res.content[0].text }));
    """
    got = run_guard_telemetry(
        events_js,
        extra_env={
            "PI_ROOM_CGROUP_ROOT": str(croot),
            "PI_ROOM_HOST_CPUS": host_cpus,
            "PI_ROOM_HOST_MEM_BYTES": host_mem,
        },
    )
    line = got["text"].splitlines()[1]
    assert re.match(r"^\[pi: tool=0\.0s \| elapsed=\d+s", line), line
    assert line.endswith(expected_suffix), (line, expected_suffix)


def test_telemetry_toggles_independently_of_compaction_and_bash_timeout():
    events_js = """
    console.log(JSON.stringify({
      hasToolCall: Boolean(handlers.tool_call),
      hasToolResult: Boolean(handlers.tool_result),
      hasToolStart: Boolean(handlers.tool_execution_start),
      hasToolEnd: Boolean(handlers.tool_execution_end),
      hasCompact: Boolean(handlers.session_before_compact),
    }));
    """
    no_tel = run_guard_telemetry(events_js, extra_env={"PI_ROOM_TELEMETRY": "0"})
    assert no_tel == {
        "hasToolCall": True,
        "hasToolResult": False,
        "hasToolStart": False,
        "hasToolEnd": False,
        "hasCompact": True,
    }

    no_compact = run_guard_telemetry(events_js, extra_env={"PI_ROOM_COMPACT_THINKING": "0"})
    assert no_compact == {
        "hasToolCall": True,
        "hasToolResult": True,
        "hasToolStart": True,
        "hasToolEnd": True,
        "hasCompact": False,
    }


def test_telemetry_and_hygiene_in_live_stock_pi_session(tmp_path):
    pi_pkg = find_stock_pi_package()
    if pi_pkg is None:
        pytest.skip("stock pi-coding-agent not installed locally")

    captured = []

    class Handler(http.server.BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def do_GET(self):
            if self.path == "/v1/models":
                body = json.dumps({"data": [{"id": "mock-model"}]}).encode()
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)
                return
            self.send_response(404)
            self.end_headers()

        def do_POST(self):
            length = int(self.headers.get("Content-Length", "0"))
            captured.append(json.loads(self.rfile.read(length)))
            idx = len(captured)
            self.send_response(200)
            self.send_header("Content-Type", "text/event-stream")
            self.end_headers()
            if idx == 1:
                chunks = [
                    {"id": "1", "object": "chat.completion.chunk", "choices": [{"index": 0, "delta": {"role": "assistant", "tool_calls": [
                        {"index": 0, "id": "call_w", "type": "function", "function": {"name": "write", "arguments": json.dumps({"path": "hello.txt", "content": "alpha\nbeta\n"})}},
                    ]}, "finish_reason": None}]},
                    {"id": "1", "object": "chat.completion.chunk", "choices": [{"index": 0, "delta": {}, "finish_reason": "tool_calls"}]},
                ]
            elif idx == 2:
                chunks = [
                    {"id": "2", "object": "chat.completion.chunk", "choices": [{"index": 0, "delta": {"role": "assistant", "tool_calls": [
                        {"index": 0, "id": "call_r", "type": "function", "function": {"name": "read", "arguments": json.dumps({"path": "hello.txt"})}},
                    ]}, "finish_reason": None}]},
                    {"id": "2", "object": "chat.completion.chunk", "choices": [{"index": 0, "delta": {}, "finish_reason": "tool_calls"}]},
                ]
            elif idx == 3:
                chunks = [
                    {"id": "3", "object": "chat.completion.chunk", "choices": [{"index": 0, "delta": {"role": "assistant", "tool_calls": [
                        {"index": 0, "id": "call_b", "type": "function", "function": {"name": "bash", "arguments": json.dumps({"command": "echo ok"})}},
                    ]}, "finish_reason": None}]},
                    {"id": "3", "object": "chat.completion.chunk", "choices": [{"index": 0, "delta": {}, "finish_reason": "tool_calls"}]},
                ]
            else:
                chunks = [
                    {"id": "4", "object": "chat.completion.chunk", "choices": [{"index": 0, "delta": {"role": "assistant", "content": "Finished"}, "finish_reason": None}]},
                    {"id": "4", "object": "chat.completion.chunk", "choices": [{"index": 0, "delta": {}, "finish_reason": "stop"}]},
                ]
            for chunk in chunks:
                self.wfile.write(f"data: {json.dumps(chunk)}\n\n".encode())
            self.wfile.write(b"data: [DONE]\n\n")
            self.wfile.flush()

    server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    try:
        kit = tmp_path / "kit"
        shutil.copytree(KIT, kit)
        (kit / "node" / "bin").mkdir(parents=True)
        (kit / "node" / "bin" / "node").symlink_to(NODE)
        pi_dst = kit / "pi" / "node_modules" / "@earendil-works" / "pi-coding-agent"
        pi_dst.parent.mkdir(parents=True)
        pi_dst.symlink_to(pi_pkg)
        work = tmp_path / "work"
        work.mkdir()
        prompt = tmp_path / "prompt.txt"
        prompt.write_text("Write and read")
        home = tmp_path / "home"
        croot = tmp_path / "cgroup"
        croot.mkdir()
        (croot / "cpu.max").write_text("200000 100000\n")
        (croot / "memory.max").write_text(str(512 * 1024 * 1024) + "\n")
        env = {
            **os.environ,
            "HC_MODEL_URL": f"http://127.0.0.1:{server.server_port}/v1",
            "PI_ROOM_DIR": str(work),
            "PI_ROOM_HOME": str(home),
            "PI_ROOM_CGROUP_ROOT": str(croot),
            "PI_ROOM_HOST_CPUS": "8",
            "PI_ROOM_HOST_MEM_BYTES": str(16 * 1024 ** 3),
        }
        r = subprocess.run([str(kit / "bin" / "pi-room"), str(prompt)], capture_output=True, text=True, timeout=30, env=env)
        assert r.returncode == 0, (r.stdout, r.stderr)
        assert len(captured) == 4
        assert "<execution_hygiene>" in str(captured[0]["messages"][0]["content"])
        tool_msgs = [m for m in captured[-1]["messages"] if m.get("role") == "tool"]
        assert len(tool_msgs) == 3
        write_out, read_out, bash_out = (str(m["content"]) for m in tool_msgs)
        assert "[pi: tool=" in write_out and "cpu_limit=2/8 | mem_limit=512MiB]" in write_out
        assert read_out == "alpha\nbeta\n"
        assert "[pi:" not in read_out
        assert "ok\n[pi: tool=" in bash_out and "cpu_limit=2/8 | mem_limit=512MiB]" in bash_out

        # Now verify PI_ROOM_NO_PROMPT_HYGIENE=1 removes APPEND_SYSTEM.md and omits <execution_hygiene>
        captured.clear()
        env_no_hygiene = {**env, "PI_ROOM_NO_PROMPT_HYGIENE": "1"}
        r2 = subprocess.run([str(kit / "bin" / "pi-room"), str(prompt)], capture_output=True, text=True, timeout=30, env=env_no_hygiene)
        assert r2.returncode == 0, (r2.stdout, r2.stderr)
        assert "<execution_hygiene>" not in str(captured[0]["messages"][0]["content"])
        assert not (home / "agent" / "APPEND_SYSTEM.md").exists()
    finally:
        server.shutdown()


def test_launcher_lowers_thinking_during_live_compaction_and_restores(tmp_path):
    pi_pkg = find_stock_pi_package()
    if pi_pkg is None:
        pytest.skip("stock pi-coding-agent not installed locally")

    captured = []

    class Handler(http.server.BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def do_GET(self):
            if self.path == "/v1/models":
                body = json.dumps({"data": [{"id": "mock-model"}]}).encode()
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)
                return
            self.send_response(404)
            self.end_headers()

        def do_POST(self):
            length = int(self.headers.get("Content-Length", "0"))
            req = json.loads(self.rfile.read(length))
            captured.append(req)
            idx = len(captured)
            if idx == 2:
                body = json.dumps({"error": {"message": "the request exceeds the available context size, try increasing it"}}).encode()
                self.send_response(400)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)
                return

            self.send_response(200)
            self.send_header("Content-Type", "text/event-stream")
            self.end_headers()
            if idx == 1:
                cmd = "yes 'abcdefg abcdefg abcdefg abcdefg abcdefg abcdefg' | head -n 900"
                chunks = [
                    {"id": "1", "object": "chat.completion.chunk", "choices": [{"index": 0, "delta": {"role": "assistant", "tool_calls": [
                        {"index": 0, "id": "call_1", "type": "function", "function": {"name": "bash", "arguments": json.dumps({"command": cmd})}},
                        {"index": 1, "id": "call_2", "type": "function", "function": {"name": "bash", "arguments": json.dumps({"command": cmd})}},
                        {"index": 2, "id": "call_3", "type": "function", "function": {"name": "bash", "arguments": json.dumps({"command": cmd})}},
                    ]}, "finish_reason": None}]},
                    {"id": "1", "object": "chat.completion.chunk", "choices": [{"index": 0, "delta": {}, "finish_reason": "tool_calls"}]},
                ]
            elif idx == 3:
                chunks = [
                    {"id": "3", "object": "chat.completion.chunk", "choices": [{"index": 0, "delta": {"role": "assistant", "content": "## Goal\nCompacted summary"}, "finish_reason": None}]},
                    {"id": "3", "object": "chat.completion.chunk", "choices": [{"index": 0, "delta": {}, "finish_reason": "stop"}]},
                ]
            else:
                chunks = [
                    {"id": "4", "object": "chat.completion.chunk", "choices": [{"index": 0, "delta": {"role": "assistant", "content": "Recovered after compaction"}, "finish_reason": None}]},
                    {"id": "4", "object": "chat.completion.chunk", "choices": [{"index": 0, "delta": {}, "finish_reason": "stop"}]},
                ]
            for chunk in chunks:
                self.wfile.write(f"data: {json.dumps(chunk)}\n\n".encode())
            self.wfile.write(b"data: [DONE]\n\n")
            self.wfile.flush()

    server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    try:
        kit = tmp_path / "kit"
        shutil.copytree(KIT, kit)
        (kit / "node" / "bin").mkdir(parents=True)
        (kit / "node" / "bin" / "node").symlink_to(NODE)
        pi_dst = kit / "pi" / "node_modules" / "@earendil-works" / "pi-coding-agent"
        pi_dst.parent.mkdir(parents=True)
        pi_dst.symlink_to(pi_pkg)
        work = tmp_path / "work"
        work.mkdir()
        prompt = tmp_path / "prompt.txt"
        prompt.write_text("Compact and recover")
        home = tmp_path / "home"
        env = {
            **os.environ,
            "HC_MODEL_URL": f"http://127.0.0.1:{server.server_port}/v1",
            "PI_ROOM_DIR": str(work),
            "PI_ROOM_HOME": str(home),
        }
        r = subprocess.run([str(kit / "bin" / "pi-room"), str(prompt)], capture_output=True, text=True, timeout=30, env=env)
    finally:
        server.shutdown()

    assert r.returncode == 0, (r.stdout, r.stderr)
    assert len(captured) == 4
    assert (captured[0].get("reasoning_effort"), captured[0].get("thinking_budget_tokens")) == ("xhigh", 8192)
    assert (captured[1].get("reasoning_effort"), captured[1].get("thinking_budget_tokens")) == ("xhigh", 8192)
    assert (captured[2].get("reasoning_effort"), captured[2].get("thinking_budget_tokens")) == ("low", 2048)
    assert (captured[3].get("reasoning_effort"), captured[3].get("thinking_budget_tokens")) == ("xhigh", 8192)
    assert "Recovered after compaction" in r.stdout


def test_the_build_lays_this_folders_launcher_over_the_runtime_without_touching_the_source(tmp_path):
    src = tmp_path / "src"
    for rel, text in {"node/bin/node": "n", "pi/node_modules/@earendil-works/pi-coding-agent/dist/bundle/cli.js": "c",
                      "bin/pi-room": "stale", "VERSION": "pi 1.6.0\n"}.items():
        (src / rel).parent.mkdir(parents=True, exist_ok=True)
        (src / rel).write_text(text)
    fake = tmp_path / "hypercube"
    fake.write_text('#!/bin/sh\necho "$@" > "$OUT/args"\ncp -R "$3" "$OUT/kit"\n')
    fake.chmod(0o755)
    out = tmp_path / "out"
    out.mkdir()
    env = {**os.environ, "PI_KIT_SRC": str(src), "HYPERCUBE": str(fake), "OUT": str(out), "TMPDIR": str(tmp_path)}
    r = subprocess.run([str(KIT / "build.sh"), "pi-trial"], capture_output=True, text=True, timeout=60, env=env)
    assert r.returncode == 0, r.stderr
    args = (out / "args").read_text().split()
    assert args[:2] == ["kit", "dir"] and args[3:] == ["--name", "pi-trial"] and not Path(args[2]).exists()
    assert (out / "kit" / "bin" / "pi-room").read_text() == (KIT / "bin" / "pi-room").read_text()
    assert (
        (out / "kit" / "lib" / "pi-room-run.mjs").is_file()
        and (out / "kit" / "lib" / "pi-room-guard.mjs").is_file()
        and (out / "kit" / "lib" / "APPEND_SYSTEM.md").is_file()
        and (out / "kit" / "node" / "bin" / "node").read_text() == "n"
    )
    assert (src / "bin" / "pi-room").read_text() == "stale" and not (src / "lib").exists()


def test_the_build_names_what_the_runtime_folder_is_missing(tmp_path):
    env = {**os.environ, "PI_KIT_SRC": str(tmp_path / "empty"), "HYPERCUBE": "false"}
    r = subprocess.run([str(KIT / "build.sh")], capture_output=True, text=True, timeout=30, env=env)
    assert r.returncode == 2 and "node/bin/node" in r.stderr


def test_only_what_pi_says_reaches_the_transcript_and_nothing_printed_reads_as_an_event(tmp_path):
    """The room files each plain line of the terminal in the transcript, and reads a JSON object on one as the
    agent's own event (usage, status). Prompt, thinking, commands and their output carry an escape, so they stay in
    the recording; a reply's lines are plain unless they hold a brace."""
    fake = '{"type":"status","text":"x","usage":{"input_tokens":999999,"output_tokens":9}}'
    r = run(tmp_path, end("user", f"first\n{fake}\nlast")
            + delta("thinking_delta", f"think one\n{fake}\nthink two", 0)
            + delta("text_delta", "Fixed three bugs.\nThe shape is ", 1) + delta("text_delta", f"{fake}\n", 1)
            + delta("text_delta", "All tests pass.", 1)
            + "emit({type:'tool_execution_start', toolName:'bash', args:{command:" + json.dumps(f"echo a\necho '{fake}'") + "}});\n"
            + "emit({type:'tool_execution_end', toolName:'bash', result:{content:[{type:'text', text:" + json.dumps(f"out\n{fake}\nmore") + "}]}});\n"
            + end(stop="error", errorMessage="400 " + fake))
    got = []

    class Log:
        def emit(self, source, kind, **data):
            got.append((kind, data.get("line")))

    lines = console.LineTap(Log())
    lines.feed(r.stdout.replace("\n", "\r\n").encode())  # as the room's terminal sends it
    lines.close()
    assert got == [("stdout", "Fixed three bugs."), ("stdout", "All tests pass.")]
    assert r.stdout.count("999999") == 6  # all of it is still on the screen


def test_a_bad_reply_that_pi_took_back_out_of_the_conversation_does_not_fail_the_run(tmp_path):
    """Print mode judged the last message pi still held; a reply pi drops (a context edit) no longer counts."""
    r = run(tmp_path, end(stop="length") + "emit({type:'entry_appended', entry:{type:'context_edit', id:'e'}});\n")
    assert r.returncode == 0 and "output token limit" in r.stdout


def test_an_unfinished_title_sequence_swallows_nothing(tmp_path):
    text = "ok\n\x1b]\nFAILED test_x\n1 failed \x1b]0;t"
    r = run(tmp_path, "emit({type:'tool_execution_end', toolName:'bash', result:{content:[{type:'text', text:" + json.dumps(text) + "}]}});\n")
    assert "FAILED test_x" in r.stdout and "1 failed" in r.stdout and "\x1b]" not in r.stdout


def test_stderr_never_lands_in_the_middle_of_a_reply(tmp_path):
    r = run(tmp_path, delta("text_delta", '{"type":"status"}') + "await sleep(400);\nprocess.stderr.write('\\nWarning: \\x1b[2Jsomething\\n');\n")
    assert '{"type":"status"}\x1b[0m\n' in r.stdout and "Warning: something\n" in r.stdout and r.stderr == ""


def test_a_process_pi_leaves_behind_does_not_keep_the_run_open(tmp_path):
    r = run(tmp_path, "const { spawn } = await import('node:child_process');\n"
            "spawn('sleep', ['20'], {stdio:['ignore','inherit','inherit'], detached:true}).unref();\n" + delta("text_delta", "bye"))
    assert r.returncode == 0 and "bye" in r.stdout


# ---------------- fetching the runtime ----------------
def test_every_package_the_lockfile_names_comes_from_the_registry_with_a_checksum():
    packages = json.loads((KIT / "runtime" / "package-lock.json").read_text())["packages"]
    agent = packages["node_modules/@earendil-works/pi-coding-agent"]
    assert agent["version"] == json.loads((KIT / "runtime" / "package.json").read_text())["dependencies"]["@earendil-works/pi-coding-agent"]
    bad = [k for k, v in packages.items() if k and not (v.get("resolved", "").startswith("https://registry.npmjs.org/")
                                                        and v.get("integrity", "").startswith("sha512-"))]
    assert not bad


def fake_node_release(tmp_path: Path) -> tuple[str, str]:
    """A stand-in Node archive whose `npm` records how it was run and lays down pi's entry point."""
    top = tmp_path / "release" / "node-v0-linux-x64"
    (top / "bin").mkdir(parents=True)
    (top / "bin" / "node").write_text("#!/bin/sh\necho v0\n")
    (top / "bin" / "npm").write_text(
        '#!/bin/sh\necho "$@" > npm-args\n[ -z "$FAKE_NPM_FAILS" ] || exit 9\n'
        "d=node_modules/@earendil-works/pi-coding-agent/dist/bundle\nmkdir -p $d && echo c > $d/cli.js\n")
    for f in ("node", "npm"):
        (top / "bin" / f).chmod(0o755)
    archive = tmp_path / "node.tar.xz"
    subprocess.run(["tar", "-cJf", str(archive), "-C", str(top.parent), top.name], check=True)
    return archive.as_uri(), hashlib.sha256(archive.read_bytes()).hexdigest()


# fetch.sh packages linux x86_64 only, and says so anywhere else
LINUX_X86 = pytest.mark.skipif((platform.system(), platform.machine()) != ("Linux", "x86_64"), reason="fetch.sh is for linux x86_64")


def fake_tool_release(tmp_path: Path, binary: str, folder: str) -> tuple[str, str]:
    top = tmp_path / "release" / folder
    top.mkdir(parents=True)
    bin_path = top / binary
    bin_path.write_text(f"#!/bin/sh\necho {binary}\n")
    bin_path.chmod(0o755)
    archive = tmp_path / f"{binary}.tar.gz"
    subprocess.run(["tar", "-czf", str(archive), "-C", str(top.parent), top.name], check=True)
    return archive.as_uri(), hashlib.sha256(archive.read_bytes()).hexdigest()


def fetch(tmp_path: Path, **over) -> subprocess.CompletedProcess:
    url, digest = fake_node_release(tmp_path)
    rg_url, rg_digest = fake_tool_release(tmp_path, "rg", "ripgrep-16.0.0-x86_64-unknown-linux-musl")
    fd_url, fd_digest = fake_tool_release(tmp_path, "fd", "fd-v10.5.2-x86_64-unknown-linux-musl")
    lib = tmp_path / "libatomic.so.1"
    lib.write_text("lib")
    env = {**os.environ, "PI_KIT_SRC": str(tmp_path / "cache" / "pi"), "PI_KIT_NODE_URL": url,
           "PI_KIT_NODE_SHA256": digest, "PI_KIT_RG_URL": rg_url, "PI_KIT_RG_SHA256": rg_digest,
           "PI_KIT_FD_URL": fd_url, "PI_KIT_FD_SHA256": fd_digest, "PI_KIT_LIBATOMIC": str(lib), **over}
    return subprocess.run([str(KIT / "fetch.sh")], capture_output=True, text=True, timeout=60, env=env)


def left_in(tmp_path: Path) -> list[str]:
    return sorted(str(p.relative_to(tmp_path / "cache")) for p in (tmp_path / "cache").glob("**/*"))


@LINUX_X86
def test_fetch_lays_out_the_runtime_the_build_expects(tmp_path):
    r = fetch(tmp_path)
    assert r.returncode == 0, r.stderr
    src = tmp_path / "cache" / "pi"
    assert (src / "node" / "bin" / "node").is_file() and (src / "node" / "extra-lib" / "libatomic.so.1").read_text() == "lib"
    for tool in ("rg", "fd"):
        tool_bin = src / "node" / "bin" / tool
        assert tool_bin.is_file() and os.access(tool_bin, os.X_OK)
    assert (src / "pi" / "node_modules/@earendil-works/pi-coding-agent/dist/bundle/cli.js").is_file()
    assert (src / "pi" / "package-lock.json").read_text() == (KIT / "runtime" / "package-lock.json").read_text()
    assert (src / "pi" / "npm-args").read_text().split()[:1] == ["ci"] and "--ignore-scripts" in (src / "pi" / "npm-args").read_text()
    version_text = (src / "VERSION").read_text()
    assert version_text.startswith("pi ") and "rg 16.0.0, fd v10.5.2, fetched " in version_text
    assert [p.name for p in (tmp_path / "cache").iterdir()] == ["pi"]      # no staging folder left behind


@LINUX_X86
@pytest.mark.parametrize("over,words", [({"PI_KIT_NODE_SHA256": "0" * 64}, "checksum"),
                                        ({"PI_KIT_RG_SHA256": "0" * 64}, "checksum"),
                                        ({"PI_KIT_FD_SHA256": "0" * 64}, "checksum"),
                                        ({"FAKE_NPM_FAILS": "1"}, ""),
                                        ({"PI_KIT_LIBATOMIC": "/nowhere"}, "libatomic")])
def test_a_fetch_that_fails_leaves_nothing_behind(tmp_path, over, words):
    r = fetch(tmp_path, **over)
    assert r.returncode != 0 and words in r.stderr
    assert not [p for p in left_in(tmp_path) if p != "pi"]


@LINUX_X86
def test_fetch_never_writes_over_a_runtime_that_is_there(tmp_path):
    mine = tmp_path / "cache" / "pi" / "node" / "mine"
    mine.parent.mkdir(parents=True)
    mine.write_text("keep")
    r = fetch(tmp_path)
    assert r.returncode == 2 and "already" in r.stderr and mine.read_text() == "keep"
