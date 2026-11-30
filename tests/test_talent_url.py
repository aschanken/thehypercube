"""Where the built-in presets look for the model server Talent is using."""
import json
import socket
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest

from hypercube.control import presets


@pytest.fixture
def talent(monkeypatch):
    """A stand-in for Talent's /api/settings; set `talent.endpoint` to what it should report."""
    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):
            body = server.reply or json.dumps({"settings": {"endpoint": server.endpoint}}).encode()
            self.send_response(200 if self.path == "/api/settings" else 404)
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, *a):
            pass

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    server.reply = None
    threading.Thread(target=server.serve_forever, daemon=True).start()
    monkeypatch.delenv("HC_TALENT_MODEL_URL", raising=False)
    monkeypatch.setenv("HC_TALENT_URL", f"http://127.0.0.1:{server.server_port}")
    yield server
    server.shutdown()
    server.server_close()


def test_the_named_model_url_wins(talent, monkeypatch):
    talent.endpoint = {"baseUrl": "http://127.0.0.1:1234/v1"}
    monkeypatch.setenv("HC_TALENT_MODEL_URL", "http://127.0.0.1:9999")
    assert presets.talent_model_url() == "http://127.0.0.1:9999"


def test_talents_local_endpoint_is_followed_without_its_version_path(talent):
    talent.endpoint = {"preset": "custom", "baseUrl": "http://127.0.0.1:1234/v1/"}
    assert presets.talent_model_url() == "http://127.0.0.1:1234"


@pytest.mark.parametrize("endpoint", [{"preset": "cloud", "baseUrl": "https://api.example.com/v1"}, {}, {"baseUrl": "file:///x"}])
def test_a_cloud_or_unusable_endpoint_falls_back(talent, endpoint):
    talent.endpoint = endpoint
    assert presets.talent_model_url() == presets.TALENT_URL


def test_no_talent_falls_back(talent):
    talent.shutdown()
    talent.server_close()
    assert presets.talent_model_url() == presets.TALENT_URL


@pytest.mark.parametrize("reply", [b"[]", b'{"settings": []}', b'{"settings": {"endpoint": "x"}}', b"not json"])
def test_another_service_on_talents_port_falls_back(talent, reply):
    talent.reply = reply
    assert presets.talent_model_url() == presets.TALENT_URL


def test_a_listener_that_does_not_speak_http_falls_back(monkeypatch):
    with socket.create_server(("127.0.0.1", 0)) as listener:
        def greet():
            conn, _ = listener.accept()
            with conn:
                conn.recv(4096)
                conn.sendall(b"SSH-2.0-nothing\r\n")

        t = threading.Thread(target=greet, daemon=True)
        t.start()
        monkeypatch.delenv("HC_TALENT_MODEL_URL", raising=False)
        monkeypatch.setenv("HC_TALENT_URL", f"http://127.0.0.1:{listener.getsockname()[1]}")
        assert presets.talent_model_url() == presets.TALENT_URL
        t.join(5)
