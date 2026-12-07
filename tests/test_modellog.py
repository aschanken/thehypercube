"""The model-call recorder against the stub engine: pass-through, streaming, shared seq, dedupe, metrics."""
import json
import sys
import urllib.request
from pathlib import Path

from hypercube import metrics
from hypercube.modellog import ModelRecorder
from hypercube.trace import EventLog, read_events

sys.path.insert(0, str(Path(__file__).parent))
from stubs.stub_engine import serve_in_thread  # noqa: E402

SCRIPT = [{"tool": "bash", "args": {"cmd": "ls"}, "think": "look first"}]


def post(url, body, tag=None):
    h = {"Content-Type": "application/json", "Authorization": "Bearer secret-key"}
    if tag:
        h["X-HC-Tag"] = tag
    with urllib.request.urlopen(urllib.request.Request(url, data=json.dumps(body).encode(), headers=h)) as r:
        return r.read()


def test_recorder_passes_through_and_logs(tmp_path):
    engine = serve_in_thread(SCRIPT)
    trace = EventLog(tmp_path / "trace.jsonl", "r")
    rec = ModelRecorder(f"http://127.0.0.1:{engine.server_address[1]}/v1", tmp_path, trace)
    env = rec.start()
    base, v1 = env["HC_MODEL_BASE"], env["HC_MODEL_URL"]
    try:
        assert json.loads(urllib.request.urlopen(base + "/health").read()) == {"status": "ok"}
        assert json.loads(urllib.request.urlopen(v1 + "/models").read())["data"][0]["id"] == "stub"
        msgs = [{"role": "system", "content": "be brief"}, {"role": "user", "content": "hi"}]
        plain = json.loads(post(v1 + "/chat/completions", {"messages": msgs, "tools": [{"t": 1}]}, tag="planner"))
        assert plain["choices"][0]["message"]["tool_calls"][0]["function"]["name"] == "bash"
        trace.emit("agent", "exec.end", cmd="ls")
        streamed = post(v1 + "/chat/completions", {"messages": msgs, "tools": [{"t": 1}], "stream": True}, tag="builder")
        assert streamed.count(b"data:") >= 4 and streamed.rstrip().endswith(b"[DONE]")
        post(base + "/v1/messages", {"system": "be brief", "messages": [{"role": "user", "content": "hi"}], "stream": True})
    finally:
        rec.stop()
        engine.shutdown()
    trace.close()
    calls = [json.loads(x) for x in (tmp_path / "model.jsonl").read_text().splitlines()]
    assert len(calls) == 3  # /health and /models are forwarded, not logged
    a, b, c = calls
    assert a["tag"] == "planner" and a["request_headers"]["Authorization"] == "[hidden]"
    assert "secret-key" not in (tmp_path / "model.jsonl").read_text()
    assert a["request"]["messages"][0]["content"] == b["request"]["messages"][0]["content"] == c["request"]["system"]
    shared = [json.loads(x) for x in (tmp_path / "model-shared.jsonl").read_text().splitlines()]
    assert sorted(s["kind"] for s in shared) == ["system", "tools"]  # each stored once
    assert b["response"]["stream"] and b["response"]["reasoning_content"] == "look first"
    assert json.loads(b["response"]["tool_calls"][0]["arguments"]) == {"cmd": "ls"}
    assert c["response"]["content"][0]["thinking"] == "hm" and c["usage"]["out"] == 2
    seqs = [(e["seq"], e["kind"]) for e in read_events(tmp_path / "trace.jsonl")]
    assert [k for _, k in seqs] == ["model.call", "exec.end", "model.call", "model.call"]
    assert [x["seq"] for x in calls] == [s for s, k in seqs if k == "model.call"]
    # metrics: model.calls, tokens and seconds, by tag
    (tmp_path / "manifest.json").write_text(json.dumps({"run_id": "r", "task": {"id": "t"}, "agent": {"adapter": "command"},
                                                         "limits": {"timeout_minutes": 10}}))
    md = metrics.compute(tmp_path)["model"]
    assert md["calls"] == 3 and md["errors"] == 0 and md["tokens_out"] > 0 and md["source"] == "recorder"
    assert md["by_model_tag"]["planner"]["calls"] == 1 and md["by_model_tag"]["builder"]["calls"] == 1


def test_recorder_reports_a_dead_upstream(tmp_path):
    trace = EventLog(tmp_path / "trace.jsonl", "r")
    rec = ModelRecorder("http://127.0.0.1:9", tmp_path, trace)
    v1 = rec.start()["HC_MODEL_URL"]
    try:
        post(v1 + "/chat/completions", {"messages": []})
    except urllib.error.HTTPError as e:
        assert e.code == 502 and b"model recorder" in e.read()
    else:
        raise AssertionError("expected a 502")
    finally:
        rec.stop()
    line = json.loads((tmp_path / "model.jsonl").read_text())
    assert line["error"].startswith("upstream:") and line["status"] is None


def test_a_reported_zero_cache_is_kept_as_zero():
    from hypercube.modellog import _usage
    assert _usage({"prompt_tokens": 10, "prompt_tokens_details": {"cached_tokens": 0}})["cache_read"] == 0
    assert _usage({"prompt_tokens": 10})["cache_read"] is None
    assert _usage({"input_tokens": 10, "cache_read_input_tokens": 7})["cache_read"] == 7


def _gated_stream(gate, sent_finish):
    """An SSE server that sends one delta, waits for `gate`, then the finish and [DONE]."""
    import threading
    from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

    class H(BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.0"

        def log_message(self, *a):
            pass

        def do_POST(self):
            self.rfile.read(int(self.headers.get("content-length") or 0))
            self.send_response(200)
            self.send_header("content-type", "text/event-stream")
            self.end_headers()
            delta = {"choices": [{"index": 0, "delta": {"content": "hel"}, "finish_reason": None}]}
            self.wfile.write(b"data: " + json.dumps(delta).encode() + b"\n\n")
            self.wfile.flush()
            gate.wait(10)
            end = {"choices": [{"index": 0, "delta": {}, "finish_reason": "stop"}], "usage": {"prompt_tokens": 1, "completion_tokens": 1}}
            self.wfile.write(b"data: " + json.dumps(end).encode() + b"\n\ndata: [DONE]\n\n")
            self.wfile.flush()
            sent_finish.set()

    srv = ThreadingHTTPServer(("127.0.0.1", 0), H)
    srv.daemon_threads = True
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    return srv


def test_a_stream_reaches_the_agent_as_it_comes_and_only_its_end_waits_for_the_log(tmp_path):
    """Each delta is passed on at once (no token held until the next one arrives); the finish is held until the
    call's model.call event is in the trace, so the agent cannot act on the reply before it is recorded."""
    import http.client
    import threading
    gate, sent_finish = threading.Event(), threading.Event()
    srv = _gated_stream(gate, sent_finish)
    trace = EventLog(tmp_path / "trace.jsonl", "r")
    rec = ModelRecorder(f"http://127.0.0.1:{srv.server_address[1]}", tmp_path, trace)
    logged_before_end = []
    real_log = rec._log

    def log(*a, **k):
        real_log(*a, **k)
        logged_before_end.append(True)
    rec._log = log
    base = rec.start()["HC_MODEL_BASE"]
    c = http.client.HTTPConnection("127.0.0.1", int(base.rsplit(":", 1)[1]), timeout=3)  # held back = timed out
    c.request("POST", "/v1/chat/completions", body=b'{"stream": true}', headers={"content-type": "application/json"})
    r = c.getresponse()
    first = r.fp.readline()
    assert b'"hel"' in first and not gate.is_set()          # arrived while the server still held the rest back
    gate.set()
    rest = r.read()
    assert b"[DONE]" in rest and b'"stop"' in rest and logged_before_end == [True]
    c.close()
    rec.stop()
    srv.shutdown()
    trace.close()
    calls = [e for e in read_events(tmp_path / "trace.jsonl") if e["kind"] == "model.call"]
    assert len(calls) == 1 and calls[0]["data"]["status"] == 200
    line = json.loads((tmp_path / "model.jsonl").read_text().splitlines()[0])
    assert line["response"]["content"] == "hel" and line["usage"]["out"] == 1


def test_a_reply_ends_on_its_finish_events_not_on_words_that_mention_them():
    from hypercube.modellog import ends_reply
    delta = lambda text, fin=None: b"data: " + json.dumps({"choices": [{"delta": {"content": text}, "finish_reason": fin}]}).encode()  # noqa: E731
    assert not ends_reply(delta('he typed [DONE] and "finish_reason": "stop" and message_stop'))
    assert ends_reply(delta("", "stop")) and ends_reply(b"data: [DONE]") and ends_reply(b"data: [DONE]\r")
    assert ends_reply(b'data: {"type": "message_stop"}')
    assert ends_reply(b'data: {"type": "message_delta", "delta": {"stop_reason": "end_turn"}}')
    assert not ends_reply(b'data: {"type": "message_delta", "delta": {"stop_reason": null}}')
    assert not ends_reply(b"event: message_stop") and not ends_reply(b"data: {not json") and not ends_reply(b"")


def test_calibration_calls_keep_the_upstreams_scheme_port_and_path():
    import http.client
    from hypercube.calibrate import _connect
    c, prefix = _connect("https://models.example.com/proxy/", 5)
    assert isinstance(c, http.client.HTTPSConnection) and (c.host, c.port, prefix) == ("models.example.com", 443, "/proxy")
    c, prefix = _connect("http://127.0.0.1:8080", 5)
    assert type(c) is http.client.HTTPConnection and (c.port, prefix) == (8080, "")


def test_summarize_normalizes_openai_and_anthropic_cache_tokens(tmp_path):
    from hypercube.modellog import summarize
    lines = [
        # OpenAI: prompt_tokens=100 includes cached_tokens=60
        {"tag": "planner", "path": "/v1/chat/completions", "latency_s": 1.2,
         "response": {"usage": {"prompt_tokens": 100, "completion_tokens": 20,
                                "prompt_tokens_details": {"cached_tokens": 60}}},
         "usage": {"in": 100, "out": 20, "cache_read": 60, "cache_write": None}},
        # Anthropic: input_tokens=100 is already uncached; cache_read=60, cache_write=5
        {"tag": "builder", "path": "/v1/messages", "latency_s": 0.8,
         "response": {"usage": {"input_tokens": 100, "output_tokens": 20,
                                "cache_read_input_tokens": 60, "cache_creation_input_tokens": 5}},
         "usage": {"in": 100, "out": 20, "cache_read": 60, "cache_write": 5}},
    ]
    (tmp_path / "model.jsonl").write_text("".join(json.dumps(x) + "\n" for x in lines))
    s = summarize(tmp_path)
    assert s["calls"] == 2
    assert s["tokens_in"] == 200
    assert s["tokens_out"] == 40
    assert s["cache_read"] == 120
    assert s["cache_write"] == 5
    assert s["input_uncached"] == 140
    assert s["by_tag"]["planner"]["input_uncached"] == 40
    assert s["by_tag"]["planner"]["cache_read"] == 60
    assert s["by_tag"]["builder"]["input_uncached"] == 100
    assert s["by_tag"]["builder"]["cache_write"] == 5
