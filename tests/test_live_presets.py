"""Live presets: launches a machine defines in its own file, each naming whatever its model server serves just now."""
import json
import socket
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import pytest

from hypercube import inference
from hypercube.control import presets
from hypercube.control.campaigns import validate

FALLBACK = "http://127.0.0.1:1"
EXAMPLE = Path(__file__).resolve().parent.parent / "docs" / "examples" / "live-presets.json"


@pytest.fixture
def settings_server():
    """A stand-in for a server that says which endpoint it uses; set `.endpoint`, or `.reply` for raw bytes."""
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
    server.url = f"http://127.0.0.1:{server.server_port}/api/settings"
    threading.Thread(target=server.serve_forever, daemon=True).start()
    yield server
    server.shutdown()
    server.server_close()


def test_a_followed_servers_local_endpoint_is_used_without_its_version_path(settings_server):
    settings_server.endpoint = {"preset": "custom", "baseUrl": "http://127.0.0.1:1234/v1/"}
    assert presets.model_url(FALLBACK, settings_server.url) == "http://127.0.0.1:1234"


def test_without_a_server_to_follow_the_named_one_is_used():
    assert presets.model_url(FALLBACK, None) == FALLBACK


@pytest.mark.parametrize("endpoint", [{"preset": "cloud", "baseUrl": "https://api.example.com/v1"}, {}, {"baseUrl": "file:///x"}])
def test_a_cloud_or_unusable_endpoint_falls_back(settings_server, endpoint):
    settings_server.endpoint = endpoint
    assert presets.model_url(FALLBACK, settings_server.url) == FALLBACK


@pytest.mark.parametrize("reply", [b"[]", b'{"settings": []}', b'{"settings": {"endpoint": "x"}}', b"not json"])
def test_another_service_on_that_port_falls_back(settings_server, reply):
    settings_server.reply = reply
    assert presets.model_url(FALLBACK, settings_server.url) == FALLBACK


def test_nothing_listening_falls_back(settings_server):
    settings_server.shutdown()
    settings_server.server_close()
    assert presets.model_url(FALLBACK, settings_server.url) == FALLBACK


def test_a_listener_that_does_not_speak_http_falls_back():
    with socket.create_server(("127.0.0.1", 0)) as listener:
        def greet():
            conn, _ = listener.accept()
            with conn:
                conn.recv(4096)
                conn.sendall(b"SSH-2.0-nothing\r\n")

        t = threading.Thread(target=greet, daemon=True)
        t.start()
        assert presets.model_url(FALLBACK, f"http://127.0.0.1:{listener.getsockname()[1]}/api/settings") == FALLBACK
        t.join(5)


def entry(**over):
    return {"name": "pi here", "harness": "pi", "kit": "pi", "command": "pi-room {prompt_file}",
            "model_server": "http://127.0.0.1:8080", **over}


def write(tmp_path, body) -> Path:
    f = tmp_path / "live-presets.json"
    f.write_text(body if isinstance(body, str) else json.dumps(body))
    return f


def served(url):
    return "Some_Model/with a very long name that has to be cut down to fit a subject's part", "answers"


def test_a_clone_with_no_file_has_no_live_presets(tmp_path):
    assert presets.builtin(served, tmp_path / "absent.json") == []


def test_the_file_is_named_by_the_environment(tmp_path, monkeypatch):
    monkeypatch.setenv("HC_LIVE_PRESETS", str(write(tmp_path, {"presets": [entry()]})))
    assert [p["name"] for p in presets.builtin(served)] == ["pi here"]


def test_each_entry_becomes_a_launch_ready_but_for_its_rooms(tmp_path):
    f = write(tmp_path, {"presets": [entry(), entry(name="watched", setup="mirror", diagnostics={"checkpoints": True})]})
    first, second = presets.builtin(served, f)
    part = presets.model_part(served("")[0])
    assert first["builtin"] and first["served"] == {"url": "http://127.0.0.1:8080", "model": served("")[0], "part": part, "detail": "answers"}
    assert first["config"]["subject"] == {"harness": "pi", "model": part, "setup": "in-room"}
    assert first["agent"] == first["config"]["agent"] == {"adapter": "console", "command": "pi-room {prompt_file}", "kit": "pi", "size": "120x36"}
    assert first["config"]["diagnostics"] == {"checkpoints": False, "phases": False, "grader_detail": False, "audit_scripts": False, "model_log": "http://127.0.0.1:8080"}
    assert second["config"]["subject"]["setup"] == "mirror" and second["config"]["diagnostics"]["checkpoints"] is True
    assert validate({**first["config"], "tasks": ["fix-failing-tests"]}, ["fix-failing-tests"])["label"].startswith("pi-Some_Model")


def test_a_silent_server_leaves_the_model_empty_rather_than_made_up(tmp_path):
    p, = presets.builtin(lambda url: (None, "ConnectionRefusedError: refused"), write(tmp_path, {"presets": [entry()]}))
    assert p["config"]["subject"]["model"] == "" and p["served"]["part"] is None and "refused" in p["served"]["detail"]


def test_a_server_shared_by_two_entries_is_asked_once(tmp_path):
    asked = []
    f = write(tmp_path, {"presets": [entry(), entry(name="two")]})
    presets.builtin(lambda url: asked.append(url) or (None, "silent"), f)
    assert asked == ["http://127.0.0.1:8080"]


@pytest.mark.parametrize("body", ["not json", "[]", '{"presets": {}}'])
def test_a_broken_file_is_reported_and_lists_nothing(tmp_path, caplog, body):
    assert presets.builtin(served, write(tmp_path, body)) == []
    assert "live-presets.json" in caplog.text


@pytest.mark.parametrize("bad", ["text", {}, entry(name=""), entry(command=7), entry(kit=None),
                                 entry(model_server="file:///x"), entry(follow=5), entry(diagnostics=[]),
                                 entry(diagnostics={"model_log": "x"}), entry(name="pi here")])
def test_a_bad_entry_is_reported_and_skipped_and_the_rest_stay(tmp_path, caplog, bad):
    got = presets.builtin(served, write(tmp_path, {"presets": [entry(), bad, entry(name="last")]}))
    assert [p["name"] for p in got] == ["pi here", "last"]
    assert "entry 2" in caplog.text


def test_the_example_file_is_good_as_it_stands(caplog):
    names = [p["name"] for p in presets.builtin(served, EXAMPLE)]
    assert names and len(names) == len(json.loads(EXAMPLE.read_text())["presets"]) and not caplog.text


def other_protocol():
    """A listener that answers one connection with something that is not HTTP."""
    listener = socket.create_server(("127.0.0.1", 0))

    def greet():
        with listener:
            conn, _ = listener.accept()
            with conn:
                conn.recv(4096)
                conn.sendall(b"SSH-2.0-nothing\r\n")

    threading.Thread(target=greet, daemon=True).start()
    return f"http://127.0.0.1:{listener.getsockname()[1]}"


@pytest.mark.parametrize("address", ["http://127.0.0.1:808o", "http://local host:8080", "http://[::1", None])
def test_an_address_that_cannot_be_asked_is_shown_as_silent_not_a_failed_list(tmp_path, address):
    f = write(tmp_path, {"presets": [entry(model_server=address or other_protocol()), entry(name="fine")]})
    first, second = presets.builtin(path=f)
    assert first["served"]["model"] is None and first["served"]["detail"] and second["name"] == "fine"


@pytest.mark.parametrize("address", ["http://127.0.0.1:808o", "http://[::1", None])
def test_the_model_watch_reports_such_an_address_as_not_answering(address):
    ok, detail = inference.probe(address or other_protocol(), timeout=2)
    assert not ok and detail
