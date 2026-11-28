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
