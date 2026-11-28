"""`hypercube context`: where the context goes, where the prompt prefix broke, and why tool calls failed, on small
synthetic model logs with planted compaction, prefix breaks and failures."""

import json

from hypercube import context

SYS = "You are a careful agent. Work in /workspace."                              # 44 characters
TOOLS = [{"type": "function", "function": {"name": "run", "description": "Run a shell command.",
                                           "parameters": {"type": "object", "properties": {"command": {"type": "string"}}}}},
         {"type": "function", "function": {"name": "read", "description": "Read a file.",
                                           "parameters": {"type": "object", "properties": {"path": {"type": "string"}}}}}]


def write_log(d, calls, trace=(), shared=True):
    d.mkdir(parents=True, exist_ok=True)
    lines, sh = [], {}
    for c in calls:
        req = json.loads(json.dumps(c["request"])) if isinstance(c.get("request"), dict) else c.get("request")
        if shared and isinstance(req, dict):
            for m in req.get("messages") or []:
                if m.get("role") == "system" and m["content"] == SYS:
                    sh["s1"] = ("system", SYS)
                    m["content"] = {"$shared": "s1"}
            if req.get("tools") == TOOLS:
                sh["t1"] = ("tools", TOOLS)
                req["tools"] = {"$shared": "t1"}
        lines.append({"seq": c["seq"], "path": c.get("path", "/v1/chat/completions"), "tag": c.get("tag"), "status": 200,
                      "request": req, "response": c.get("response"), "usage": c.get("usage") or {}, "error": c.get("error")})
    (d / "model.jsonl").write_text("".join(json.dumps(x) + "\n" for x in lines) + "{not json\n")
    if shared:
        (d / "model-shared.jsonl").write_text("".join(json.dumps({"hash": h, "kind": k, "content": v}) + "\n" for h, (k, v) in sh.items()))
    (d / "trace.jsonl").write_text("".join(json.dumps({"seq": s, "source": "agent", "kind": k, "data": data}) + "\n"
                                           for s, k, data in trace))
    return d


def stream(content="", calls=(), finish="stop", prompt=None, cached=None, reasoning=None):
    u = {"completion_tokens": 10, **({"prompt_tokens": prompt} if prompt is not None else {}),
         **({"prompt_tokens_details": {"cached_tokens": cached}} if cached is not None else {})}
    return {"stream": True, "content": content, "finish": finish, "usage": u,
            **({"reasoning_content": reasoning} if reasoning else {}),
            **({"tool_calls": [{"id": i, "name": n, "arguments": a} for i, n, a in calls]} if calls else {})}


def chat(*msgs, tools=True, system=SYS):
    return {"model": "m", "stream": True, "messages": [{"role": "system", "content": system}, *msgs], **({"tools": TOOLS} if tools else {})}


U1 = {"role": "user", "content": "Fix the failing test."}                          # 21
A1 = {"role": "assistant", "content": "Looking.", "reasoning_content": "think first",  # 8 text, 11 reasoning
      "tool_calls": [{"id": "c1", "type": "function", "function": {"name": "run", "arguments": '{"command":"pytest -q"}'}}]}
T1 = {"role": "tool", "tool_call_id": "c1", "content": "exit 1\n1 failed"}         # 15
TOOLS_CHARS = len(json.dumps(TOOLS, ensure_ascii=False, separators=(",", ":"), sort_keys=True))


def test_sizes_by_category_tokens_as_an_estimate_growth_and_a_planted_compaction(tmp_path):
    big = {"role": "tool", "tool_call_id": "c2", "content": "x" * 5000}
    A2 = {"role": "assistant", "content": "", "tool_calls": [{"id": "c2", "type": "function",
                                                              "function": {"name": "read", "arguments": '{"path":"a.py"}'}}]}
    calls = [
        {"seq": 1, "request": chat(U1), "response": stream(calls=[("c1", "run", '{"command":"pytest -q"}')], finish="tool_calls", prompt=100)},
        {"seq": 3, "request": chat(U1, A1, T1), "response": stream(calls=[("c2", "read", '{"path":"a.py"}')], finish="tool_calls")},
        {"seq": 4, "request": chat(U1, A1, T1, A2, big), "response": stream("ok", prompt=2000)},
        # the harness cleared the big result: the context shrinks
        {"seq": 5, "request": chat(U1, A1, T1, A2, {**big, "content": "[cleared]"}), "response": stream("done")},
    ]
    d = write_log(tmp_path / "r", calls, trace=[(2, "exec.end", {"cmd": "pytest -q", "exit_code": 1})])
    r = context.analyze(d)
    assert r["log"]["lines"] == 5 and r["log"]["unreadable"] == 1 and r["log"]["analysed"] == 4 and r["shared_missing"] == []
    c1, c2 = r["calls"][0], r["calls"][1]
    assert c1["chars"] == {"system": 44, "tools": TOOLS_CHARS, "user": 21, "assistant_text": 0, "reasoning": 0, "tool_args": 0,
                           "tool_results": 0, "other": 0}
    total = 44 + TOOLS_CHARS + 21
    assert c1["total_chars"] == total and c1["tokens"]["prompt"] == 100
    assert c1["est_tokens"]["user"] == round(21 * 100 / total)                       # shared out by characters
    assert c2["chars"]["assistant_text"] == 8 and c2["chars"]["reasoning"] == 11 and c2["chars"]["tool_results"] == 15
    assert c2["chars"]["tool_args"] == len("run") + len('{"command":"pytest -q"}') and c2["est_tokens"] is None   # no prompt tokens
    peak = r["context"]["peak"]
    assert peak["seq"] == 4 and peak["largest"]["category"] == "tool_results" and peak["largest"]["chars"] == 5015
    assert r["context"]["largest_tool_result"]["chars"] == 5000 and r["context"]["largest_tool_result"]["seq"] == 4
    comp = r["context"]["compactions"]
    assert len(comp) == 1 and comp[0]["seq"] == 5 and comp[0]["shrank_by"] == 5000 - len("[cleared]")
    assert r["prefix"]["breaks"][0]["seq"] == 5 and "message 6 (tool result) was rewritten" in r["prefix"]["breaks"][0]["what"]
    assert r["context"]["growth"]["chat #1"]["calls"] == 4
    assert "est." in context.render(r) and "context shrank 1 time" in context.render(r)


def test_a_planted_system_prompt_change_is_a_break_and_switching_seats_is_not(tmp_path):
    judge_sys = "You judge whether a step is done."
    J = {"role": "user", "content": "Is step 1 done? Evidence: ..."}
    sys2 = SYS[:20] + "TODAY IS MONDAY. " + SYS[20:]
    calls = [
        {"seq": 1, "request": chat(U1), "response": stream(calls=[("c1", "run", '{"command":"pytest -q"}')], finish="tool_calls", prompt=100)},
        {"seq": 3, "tag": "judge", "request": chat(J, tools=False, system=judge_sys), "response": stream("no")},
        {"seq": 4, "request": chat(U1, A1, T1), "response": stream("x", prompt=150, cached=120)},          # extends the worker
        {"seq": 5, "tag": "judge", "request": chat({"role": "user", "content": "Is step 2 done?"}, tools=False, system=judge_sys),
         "response": stream("yes")},                                                                        # a new question
        {"seq": 6, "request": chat(U1, A1, T1, {"role": "assistant", "content": "x"}, {"role": "user", "content": "go on"}, system=sys2),
         "response": stream("y", prompt=170, cached=8)},
    ]
    d = write_log(tmp_path / "r", calls, trace=[(2, "exec.end", {"cmd": "pytest -q", "exit_code": 1})])
    r = context.analyze(d)
    seats = {s["id"]: s for s in r["seats"]}
    assert set(seats) == {"chat #1", "judge #1", "judge #2"} and seats["chat #1"]["calls"] == 3 and seats["judge #1"]["tag"] == "judge"
    kinds = [c["prefix"]["kind"] for c in r["calls"]]
    assert kinds == ["new conversation", "new conversation", "extends", "new conversation", "break"]
    assert r["prefix"]["seat_switches"] == 4
    (b,) = r["prefix"]["breaks"]
    assert b["seq"] == 6 and b["after_seq"] == 4 and b["element"] == "system prompt"
    assert b["what"] == "system prompt changed at character 20" and b["shared_chars"] == 20
    # the prefix is counted over the elements as compared (message text with its reasoning, calls and call id)
    prev_total = sum(len(e["body"]) for e in context.elements(chat(U1, A1, T1), "chat", context.Shared(d))[0])
    assert b["previous_chars"] == prev_total and b["not_reusable_chars"] == prev_total - 20
    assert "TODAY IS MONDAY" in b["after"] and "TODAY" not in b["before"]
    # cached tokens agree with the shared prefix: 20 chars of ~170 tokens' worth is ~ a couple of tokens; 8 is within 32
    assert b["cache"]["verdict"] == "agrees" and b["cache"]["reported"] == 8
    assert r["calls"][2]["prefix"]["cache"]["verdict"] == "agrees"               # 120 cached: about the previous prompt's share of 150 tokens


def test_a_reordered_tool_list_and_a_changed_tool_description_are_named(tmp_path):
    swapped = [TOOLS[1], TOOLS[0]]
    edited = [TOOLS[0], {"type": "function", "function": {**TOOLS[1]["function"], "description": "Read a file, numbered."}}]
    calls = [{"seq": 1, "request": chat(U1), "response": stream("a")},
             {"seq": 2, "request": {**chat(U1, {"role": "assistant", "content": "a"}), "tools": swapped}, "response": stream("b")},
             {"seq": 3, "request": {**chat(U1, {"role": "assistant", "content": "a"}), "tools": edited}, "response": stream("c")}]
    r = context.analyze(write_log(tmp_path / "r", calls))
    whats = [b["what"] for b in r["prefix"]["breaks"]]
    assert whats[0] == "tool #1 was `run` and is now `read` (the tool list changed or was reordered)"
    assert whats[1].startswith("tool #1 was `read` and is now `run`")
    calls[2]["request"]["tools"] = edited
    r = context.analyze(write_log(tmp_path / "s", [calls[0], calls[2]]))
    assert r["prefix"]["breaks"][0]["what"].startswith("tool #2 `read` description changed at character")


def test_tool_call_failures_are_attributed_on_recorded_evidence_only(tmp_path):
    calls = [
        {"seq": 1, "request": chat(U1), "response": stream(finish="tool_calls", calls=[
            ("k1", "run", '{"command":"pytest -q"}'),          # ran, exit 2 in the trace
            ("k2", "run", '{"command":"rm -rf /"}'),           # never reached the shell: the harness refused it
            ("k3", "run", '{"command":"ls"}'),                 # ran, exit 0
            ("k4", "read", '{"path":"nope.py"}'),              # a file tool whose result reads as a failure
            ("k5", "frobnicate", '{"x":1}'),                   # not a tool the request offered
        ])},
        {"seq": 5, "request": chat(U1, {"role": "assistant", "content": None, "tool_calls": []},
                                   {"role": "tool", "tool_call_id": "k1", "content": "exit 2\nE assert 1 == 2"},
                                   {"role": "tool", "tool_call_id": "k2", "content": "This command was not allowed."},
                                   {"role": "tool", "tool_call_id": "k3", "content": "exit 0\nfoo.py"},
                                   {"role": "tool", "tool_call_id": "k4", "content": "Error: no such file nope.py"}),
         "response": stream(finish="length", calls=[("k6", "run", '{"command":"cat <<EOF\\nhalf a fi')])},
        {"seq": 6, "request": chat({"role": "user", "content": "another job"}),
         "response": stream(content='<tool_call>{"name": "run", "arguments": {"command": "ls"}}</tool_call>', finish="stop")},
        {"seq": 7, "request": chat({"role": "user", "content": "a third job"}), "response": stream(finish="tool_calls")},
        {"seq": 8, "request": chat({"role": "user", "content": "a fourth"}), "response": stream(finish="tool_calls",
                                                                                                 calls=[("k9", "run", '{"command":"make"}')])},
    ]
    trace = [(2, "exec.start", {"cmd": "pytest -q"}), (3, "exec.end", {"cmd": "pytest -q", "exit_code": 2}),
             (4, "exec.end", {"cmd": "ls", "exit_code": 0})]
    r = context.analyze(write_log(tmp_path / "r", calls, trace=trace))
    tc = r["tool_calls"]
    got = {(f["seq"], f["tool"]): f for f in tc["failures"]}
    assert got[(1, "run")]["class"] in ("command_failed", "harness_rejected")
    by = {f.get("id"): f for f in tc["failures"] if f.get("id")}
    assert by["k1"]["class"] == "command_failed" and by["k1"]["evidence"] == "trace" and by["k1"]["exit"] == 2
    assert by["k2"]["class"] == "harness_rejected" and by["k2"]["evidence"] == "trace" and "never reached" in by["k2"]["why"]
    assert "k3" not in by
    assert by["k4"]["class"] == "not_attributable" and by["k4"]["by_wording"] and "no command the trace could show" in by["k4"]["why"]
    assert by["k5"]["class"] == "model_malformed" and "not a tool the request offered" in by["k5"]["why"]
    assert by["k6"]["class"] == "model_malformed" and "not valid JSON" in by["k6"]["why"] and "output limit" in by["k6"]["why"]
    assert by["k9"]["class"] == "unanswered"
    written = [f for f in tc["failures"] if f["seq"] == 6]
    assert written[0]["class"] == "model_malformed" and written[0]["by_wording"]
    assert [f["class"] for f in tc["failures"] if f["seq"] == 7] == ["model_malformed"]
    assert (tc["ok"], tc["command_failed"], tc["harness_rejected"], tc["not_attributable"], tc["unanswered"], tc["model_malformed"]) \
        == (1, 1, 1, 1, 1, 4)
    assert tc["by_tool"]["run"]["calls"] == 5 and tc["by_tool"]["run"]["command_failed"] == 1


def test_without_a_trace_an_exit_code_in_the_result_is_used_and_said_to_be_wording(tmp_path):
    calls = [{"seq": 1, "request": chat(U1), "response": stream(finish="tool_calls", calls=[("k1", "run", '{"command":"make"}')])},
             {"seq": 2, "request": chat(U1, {"role": "tool", "tool_call_id": "k1", "content": "exit 3 in 0.1 s"}), "response": stream("x")}]
    r = context.analyze(write_log(tmp_path / "r", calls))
    (f,) = r["tool_calls"]["failures"]
    assert f["class"] == "command_failed" and f["by_wording"] and f["evidence"] == "tool result" and "no commands" in f["why"]


def test_anthropic_whole_responses_errored_calls_and_other_paths(tmp_path):
    sys_text = "You are Claude, working in a room."
    req1 = {"model": "c", "system": sys_text, "tools": [{"name": "bash", "description": "run", "input_schema": {"type": "object"}}],
            "messages": [{"role": "user", "content": [{"type": "text", "text": "hello"}]}]}
    resp1 = {"type": "message", "content": [{"type": "thinking", "thinking": "hmm"},
                                            {"type": "tool_use", "id": "t1", "name": "bash", "input": {"command": "ls"}}],
             "stop_reason": "tool_use", "usage": {"input_tokens": 40, "cache_read_input_tokens": 0, "output_tokens": 9}}
    req2 = {**req1, "messages": [*req1["messages"],
                                 {"role": "assistant", "content": resp1["content"]},
                                 {"role": "user", "content": [{"type": "tool_result", "tool_use_id": "t1", "content": "a.py"}]}]}
    calls = [{"seq": 1, "path": "/v1/messages", "request": req1, "response": resp1},
             {"seq": 2, "path": "/v1/models", "request": None, "response": {"data": []}},
             {"seq": 4, "path": "/v1/messages", "request": req2, "response": None, "error": "upstream: ConnectionRefusedError"}]
    r = context.analyze(write_log(tmp_path / "r", calls, trace=[(3, "exec.end", {"cmd": "ls", "exit_code": 0})], shared=False))
    assert r["log"]["other_paths"] == 1 and r["log"]["errors"] == 1 and r["log"]["whole"] == 1 and r["log"]["analysed"] == 2
    c1, c2 = r["calls"]
    assert c1["chars"]["system"] == len(sys_text) and c1["chars"]["user"] == 5 and c1["tokens"] == {"prompt": 40, "completion": 9, "cached": 0}
    assert c2["prefix"]["kind"] == "extends" and c2["chars"]["reasoning"] == 3 and c2["chars"]["tool_results"] == 4
    assert c2["chars"]["tool_args"] == len("bash") + len('{"command":"ls"}') and c2["tokens"]["prompt"] is None
    assert r["tool_calls"]["ok"] == 1 and r["tool_calls"]["failures"] == []


def test_a_run_without_a_model_log_says_how_to_get_one(tmp_path):
    (tmp_path / "r").mkdir()
    r = context.analyze(tmp_path / "r")
    assert r["available"] is False and "--model-log" in r["why"] and "--model-log" in context.render(r)


def test_the_cli_and_the_api_give_the_same_analysis(tmp_path, capsys):
    import pytest
    pytest.importorskip("fastapi")
    from fastapi.testclient import TestClient
    from hypercube import cli
    from hypercube.control.auth import Auth
    from hypercube.control.server import create_app
    runs = tmp_path / "runs"
    mail = {"role": "user", "content": "mail me at a.person@realmail.net"}
    calls = [{"seq": 1, "request": chat(mail), "response": stream("a", prompt=100)},
             {"seq": 2, "request": chat(mail, {"role": "assistant", "content": "a"}, U1), "response": stream("b")}]
    d = write_log(runs / "run-1", calls)
    (d / "manifest.json").write_text(json.dumps({"run_id": "run-1", "task": {"id": "t"}, "agent": {"adapter": "command"}}))
    cli.main(["context", str(d), "--json"])
    got = json.loads(capsys.readouterr().out)
    assert got["calls"][1]["prefix"]["kind"] == "extends"
    c = TestClient(create_app(runs, auth=Auth(tmp_path / "control.json", open=True), presets_path=tmp_path / "p.json"))
    api = c.get("/api/runs/run-1/context").json()
    assert api["calls"] == got["calls"] and api["prefix"] == got["prefix"]
    assert "mail me at" in api["seats"][0]["first_message_starts"] and "realmail.net" not in json.dumps(api)   # masked
    assert c.get("/api/runs/nope/context").status_code == 404
    cli.main(["context", str(d)])
    assert "Prefix breaks: 0" in capsys.readouterr().out


def test_only_a_results_first_line_is_read_for_wording_and_growth_needs_no_call_list(tmp_path):
    calls = [{"seq": 1, "request": chat(U1), "response": stream(finish="tool_calls", calls=[("k1", "read", '{"path":"v.py"}')])},
             {"seq": 2, "request": chat(U1, {"role": "tool", "tool_call_id": "k1",
                                             "content": "v.py lines 1-3 of 3\n1| # schema validation failed: refused\n2| raise Error"}),
              "response": stream("x")}]
    r = context.analyze(write_log(tmp_path / "r", calls), keep_calls=False)
    assert r["tool_calls"]["ok"] == 1 and r["tool_calls"]["failures"] == [] and r["calls"] is None
    assert r["context"]["growth"]["chat #1"]["calls"] == 2 and "growth chat #1" in context.render(r)
    (tmp_path / "e").mkdir()
    (tmp_path / "e" / "model.jsonl").write_text(json.dumps({"seq": 1, "path": "/v1/models", "request": None}) + "\n")
    assert "no completion calls" in context.render(context.analyze(tmp_path / "e"))
