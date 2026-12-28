"""Losing the model mid-campaign: probing the server, voiding the attempts that lost it, and holding the campaign
until it answers again. No Docker: the run's sandbox is a stand-in, the model server is the stub engine."""

import json
import socket
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import pytest

from hypercube import inference, pausing, runner
from hypercube.adapters import Adapter
from hypercube.task import discover

sys.path.insert(0, str(Path(__file__).parent))
from stubs.stub_engine import serve_in_thread  # noqa: E402


def free_port():
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    port = s.getsockname()[1]
    s.close()
    return port


def serve(handler_status: dict):
    """A server whose /health and /v1/models answer with the given statuses (None: 404)."""
    class H(BaseHTTPRequestHandler):
        def log_message(self, *a):
            pass

        def do_GET(self):
            code = handler_status.get(self.path.rstrip("/"), 404)
            self.send_response(code)
            self.send_header("Content-Length", "2")
            self.end_headers()
            self.wfile.write(b"{}")
    srv = ThreadingHTTPServer(("127.0.0.1", 0), H)
    srv.daemon_threads = True
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    return srv, f"http://127.0.0.1:{srv.server_address[1]}"


# ---------------- probing ----------------
def test_probe_tells_a_live_server_from_a_dead_or_loading_one():
    eng = serve_in_thread([])
    try:
        url = f"http://127.0.0.1:{eng.server_address[1]}/v1"
        assert inference.probe(url)[0]
    finally:
        eng.shutdown()
        eng.server_close()
    ok, what = inference.probe(f"http://127.0.0.1:{free_port()}/v1", timeout=2)
    assert not ok and "refused" in what.lower()

    srv, base = serve({"/health": 503})          # llama.cpp while its model loads
    assert inference.probe(base) == (False, "HTTP 503 (still loading its model)")
    srv.shutdown()
    srv, base = serve({"/v1/models": 200})       # no /health (Ollama, LM Studio): the model list answers
    assert inference.probe(base + "/v1")[0] and inference.probe(base)[0]
    srv.shutdown()
    srv, base = serve({"/v1/models": 502})
    assert not inference.probe(base)[0]
    srv.shutdown()


def test_which_server_is_watched():
    sf = inference.server_for
    assert sf(model_log="http://127.0.0.1:8091") == "http://127.0.0.1:8091"
    assert sf(endpoint="http://localhost:1234/v1") == "http://localhost:1234/v1"
    assert sf(command="pi --base-url http://100.101.102.103:8091/v1 -p {prompt_file}") == "http://100.101.102.103:8091/v1"
    assert sf(command="mytool --api http://workbox.example-tailnet.ts.net:8091/v1") is not None
    assert sf(relays=["8091"]) == "http://127.0.0.1:8091"
    assert sf(relays=["9000=192.168.1.20:8080"]) == "http://192.168.1.20:8080"
    # a paid API is not watched; an explicit address always is, and `off` turns it off
    assert sf(endpoint="https://api.openai.com/v1", command="claude -p {prompt_file}") is None
    assert sf(explicit="https://api.example.com/v1") == "https://api.example.com/v1"
    assert sf(explicit="off", model_log="http://127.0.0.1:8091") is None


def test_watch_confirms_an_outage_before_calling_it_lost():
    answers = iter([True, False, True, False, False, False])
    seen = []
    w = inference.Watch("http://x", on_lost=seen.append, probe_fn=lambda u: (next(answers), "refused"))
    t0 = time.time()
    assert w.check() and not w.check() and w.check()   # one failure alone is not an outage
    assert not seen and len(w.failed_between(t0, time.time())) == 1
    assert not w.check() and not w.check()
    assert len(seen) == 1 and seen[0]["url"] == "http://x" and w.lost
    w.check()
    assert len(seen) == 1                              # called once


# ---------------- a run that loses its model ----------------
class FakeSandbox:
    def __init__(self, run_id, *a, trace=None, **kw):
        self.name, self.sidecars, self.command_count, self.exempt_count, self.budget_exhausted = f"hc-{run_id}", [], 0, 0, None
        self.after_agent_command = None

    def start(self): pass
    def copy_in(self, *a, **k): pass
    def exec(self, *a, **k): return type("R", (), {"ok": True, "stdout": ""})()
    def open_for_agent(self, *a): pass
    def close_for_agent(self): pass
    def collect_logs(self, *a): pass
    def destroy(self): pass
    def oom_killed(self): return False


class Sampler:
    def __init__(self, *a, **k): pass
    def start(self): pass
    def stop(self): return {}


class Agent(Adapter):
    """Works for `seconds`, calling `during` once a second in; stops when the run is asked to."""
    name = "command"

    def __init__(self, seconds=2.0, during=None):
        self.seconds, self.during = seconds, during

    def describe(self):
        return {"adapter": "command", "command": "agent {prompt_file}"}

    def run(self, ctx):
        t = time.time()
        while time.time() - t < self.seconds:
            if runner.STOP.is_set():
                return {"status": "stopped", "exit_code": -15}
            if self.during and time.time() - t > 0.5:
                self.during()
                self.during = None
            time.sleep(0.05)
        return {"status": "done", "exit_code": 1}


@pytest.fixture
def harness(tmp_path, monkeypatch):
    monkeypatch.setattr(runner, "build_task", lambda task, d: {"base": "b", "task": "t", "services": {}})
    monkeypatch.setattr(runner, "Sandbox", lambda run_id, image, trace, **kw: FakeSandbox(run_id))
    monkeypatch.setattr(runner.snapshot, "take", lambda *a: {})
    monkeypatch.setattr(runner.snapshot, "diff", lambda *a: {"added": [], "changed": [], "deleted": [], "ports_opened": []})
    monkeypatch.setattr(runner, "grade_sandbox", lambda *a, **k: {"task": "x", "passed": False, "score": 0.0, "infra_errors": [], "checks": []})
    monkeypatch.setattr(runner.shotsmod, "take", lambda *a, **k: [])
    monkeypatch.setattr(runner, "Sampler", Sampler)
    monkeypatch.setattr(runner, "STOP", threading.Event())
    monkeypatch.setattr(runner, "STOP_REASON", "stopped")
    monkeypatch.setattr(inference, "INTERVAL", 0.2)
    task = next(t for t in discover() if t.status == "ready")
    eng = serve_in_thread([])
    url = f"http://127.0.0.1:{eng.server_address[1]}/v1"

    def lost(info):
        runner.STOP_REASON = "inference"
        runner.STOP.set()
    w = inference.Watch(url, on_lost=lost, interval=0.2, timeout=2).start()
    monkeypatch.setattr(runner, "WATCH", w)
    yield task, eng, w, tmp_path / "runs"
    w.stop()


def manifest(out):
    return json.loads((Path(out["run_dir"]) / "manifest.json").read_text())


def test_the_attempt_that_loses_its_model_is_cut_off_and_the_next_never_starts(harness):
    task, eng, w, runs = harness

    def crash():
        eng.shutdown()
        eng.server_close()
    t = time.time()
    out = runner.run(task, Agent(seconds=60, during=crash), runs_dir=runs, quiet=True, campaign="c-x", repeat=(1, 2))
    m = manifest(out)
    assert time.time() - t < 20                                   # cut off, not left to its time limit
    assert m["stopped"].startswith("inference lost") and m["paused"] and m["inference_lost"]["url"] == w.url
    assert not m["inference_lost"]["answers_now"] and m["inference_lost"]["failed_probes"] >= 2
    assert pausing.graded(runs, "c-x") == {}                       # no verdict
    nxt = manifest(runner.run(task, Agent(seconds=1), runs_dir=runs, quiet=True, campaign="c-x", repeat=(2, 2)))
    assert nxt["paused"] and nxt["stopped"].startswith("inference lost") and "agent" not in nxt["phases"]
    assert pausing.graded(runs, "c-x") == {}


def test_a_server_that_comes_back_still_voids_the_attempt_it_failed_during(harness, monkeypatch):
    task, eng, w, runs = harness
    blip, real = [], w.probe
    monkeypatch.setattr(w, "probe", lambda u: blip.pop() if blip else real(u))
    m = manifest(runner.run(task, Agent(seconds=1.5, during=lambda: blip.append((False, "ConnectionRefusedError: refused"))),
                            runs_dir=runs, quiet=True, campaign="c-y"))
    assert m["paused"] and m["inference_lost"]["answers_now"] and not runner.STOP.is_set()
    # and with the server answering throughout, the attempt is graded as usual
    m = manifest(runner.run(task, Agent(seconds=1), runs_dir=runs, quiet=True, campaign="c-y"))
    assert not m.get("stopped") and not m.get("inference_lost")
    assert pausing.graded(runs, "c-y") == {task.id: {1}}


def test_every_manifest_carries_the_sandbox_revision_and_whether_the_room_was_oom_killed(harness):
    task, eng, w, runs = harness
    m = manifest(runner.run(task, Agent(seconds=1), runs_dir=runs, quiet=True))
    assert m["sandbox_rev"] == 3 and m["oom_killed"] is False


def serve_json(routes: dict[str, tuple[int, bytes]]):
    """A server returning (status, raw_body) per path (default 404)."""
    class H(BaseHTTPRequestHandler):
        def log_message(self, *a):
            pass

        def do_GET(self):
            code, body = routes.get(self.path, (404, b'{"error": "not found"}'))
            self.send_response(code)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

    srv = ThreadingHTTPServer(("127.0.0.1", 0), H)
    srv.daemon_threads = True
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    return srv, f"http://127.0.0.1:{srv.server_address[1]}"


def test_served_context_reads_props_and_handles_missing_or_bad_servers():
    # llama.cpp /props with default_generation_settings.n_ctx (even when url includes /v1)
    srv, base = serve_json({"/props": (200, json.dumps({"default_generation_settings": {"n_ctx": 98304}}).encode())})
    try:
        assert inference.served_context(base + "/v1") == (98304, "answers")
        assert inference.served_context(base) == (98304, "answers")
    finally:
        srv.shutdown()
        srv.server_close()

    # top-level n_ctx fallback
    srv, base = serve_json({"/props": (200, json.dumps({"n_ctx": 32768}).encode())})
    try:
        assert inference.served_context(base) == (32768, "answers")
    finally:
        srv.shutdown()
        srv.server_close()

    # 404 (non-llama.cpp server) and 503 (still loading)
    srv, base = serve_json({})
    try:
        assert inference.served_context(base) == (None, "HTTP 404")
    finally:
        srv.shutdown()
        srv.server_close()

    srv, base = serve_json({"/props": (503, b"{}")})
    try:
        assert inference.served_context(base) == (None, "HTTP 503 (still loading its model)")
    finally:
        srv.shutdown()
        srv.server_close()

    # malformed / boolean / non-positive / missing n_ctx
    for body in (b'{"default_generation_settings": {"n_ctx": true}}',
                 b'{"default_generation_settings": {"n_ctx": false}}',
                 b'{"default_generation_settings": {"n_ctx": 0}}',
                 b'{"default_generation_settings": {"n_ctx": -4096}}',
                 b'{"default_generation_settings": {"n_ctx": "8192"}}',
                 b'{}',
                 b'null',
                 b'[]'):
        srv, base = serve_json({"/props": (200, body)})
        try:
            assert inference.served_context(base) == (None, "answers, but reports no context size")
        finally:
            srv.shutdown()
            srv.server_close()

    srv, base = serve_json({"/props": (200, b"{not json")})
    try:
        ctx, reason = inference.served_context(base)
        assert ctx is None and reason
    finally:
        srv.shutdown()
        srv.server_close()

    # dead port
    ctx, reason = inference.served_context(f"http://127.0.0.1:{free_port()}/v1", timeout=2)
    assert ctx is None and "refused" in reason.lower()


def test_runner_model_id_sets_model_and_context_independently(monkeypatch):
    srv, base = serve_json({
        "/v1/models": (200, json.dumps({"data": [{"id": "qwen-coder"}]}).encode()),
        "/props": (200, json.dumps({"default_generation_settings": {"n_ctx": 65536}}).encode()),
    })
    try:
        assert runner._model_id(base + "/v1") == {"HC_MODEL_ID": "qwen-coder", "HC_MODEL_CTX": "65536"}
    finally:
        srv.shutdown()
        srv.server_close()

    # /props 404 never drops HC_MODEL_ID
    srv, base = serve_json({"/v1/models": (200, json.dumps({"data": [{"id": "qwen-coder"}]}).encode())})
    try:
        assert runner._model_id(base + "/v1") == {"HC_MODEL_ID": "qwen-coder"}
    finally:
        srv.shutdown()
        srv.server_close()

    # /v1/models failure never drops HC_MODEL_CTX
    srv, base = serve_json({"/props": (200, json.dumps({"default_generation_settings": {"n_ctx": 131072}}).encode())})
    try:
        assert runner._model_id(base + "/v1") == {"HC_MODEL_CTX": "131072"}
    finally:
        srv.shutdown()
        srv.server_close()

    # paid API is not queried
    monkeypatch.setattr(inference, "served_model", lambda *a, **k: (_ for _ in ()).throw(AssertionError("called")))
    monkeypatch.setattr(inference, "served_context", lambda *a, **k: (_ for _ in ()).throw(AssertionError("called")))
    assert runner._model_id("https://api.openai.com/v1") == {}
