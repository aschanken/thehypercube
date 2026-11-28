"""The egress proxy, in process: no Docker. Name resolution and the upstream connection are replaced."""
import argparse
import json
import socket
import threading

import pytest

from hypercube import proxy

_real = socket.create_connection
real_gai = socket.getaddrinfo


@pytest.fixture
def served(tmp_path, monkeypatch):
    log = tmp_path / "network.jsonl"
    monkeypatch.setattr(proxy, "ARGS", argparse.Namespace(run="r", log=str(log), allow_list=["model.example", "*.api.test"]))
    srv = proxy.Server(("127.0.0.1", 0), proxy.Handler)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    calls = {"pipe": [], "connect": []}
    monkeypatch.setattr(proxy, "pipe", lambda a, b, idle=60: calls["pipe"].append(idle) or (0, 0))

    def resolve(addrs):
        def fake(host, port, *a, **k):
            if host != "model.example":
                return real_gai(host, port, *a, **k)
            return [(socket.AF_INET6 if ":" in x else socket.AF_INET, socket.SOCK_STREAM, 6, "", (x, port)) for x in addrs]
        monkeypatch.setattr(socket, "getaddrinfo", fake)

    def connect(address, timeout=None):
        calls["connect"].append(address)
        mine, theirs = socket.socketpair()
        calls.setdefault("peers", []).append(theirs)
        return mine
    monkeypatch.setattr(socket, "create_connection", connect)

    def ask(request: bytes) -> bytes:
        with _real(srv.server_address, timeout=5) as c:
            c.sendall(request)
            c.shutdown(socket.SHUT_WR)
            out = b""
            while chunk := c.recv(4096):
                out += chunk
            return out

    def events():
        return [json.loads(l) for l in log.read_text().splitlines()] if log.exists() else []
    yield type("S", (), {"resolve": staticmethod(resolve), "ask": staticmethod(ask), "calls": calls, "events": staticmethod(events)})
    srv.shutdown()


CONNECT = b"CONNECT model.example:443 HTTP/1.1\r\nHost: model.example:443\r\n\r\n"
PLAIN = b"GET http://model.example/v1 HTTP/1.1\r\nHost: model.example\r\n\r\n"


def test_a_connect_tunnel_waits_as_long_as_the_model_takes(served):
    served.resolve(["93.184.216.34"])
    assert b"200 Connection Established" in served.ask(CONNECT)
    assert served.calls["pipe"] == [None]


def test_plain_http_keeps_the_idle_limit(served):
    served.resolve(["93.184.216.34"])
    served.ask(PLAIN)
    assert served.calls["pipe"] == [60]


@pytest.mark.parametrize("addr", ["127.0.0.1", "169.254.169.254", "10.1.2.3", "192.168.0.9", "172.16.0.1", "::1", "fe80::1",
                                  "100.64.0.1", "0.0.0.0", "::ffff:127.0.0.1"])
def test_an_allowed_name_that_resolves_to_a_non_global_address_is_refused(served, addr):
    served.resolve([addr])
    for req in (CONNECT, PLAIN):
        assert b"403" in served.ask(req)
    assert served.calls["connect"] == [] and served.calls["pipe"] == []
    blocked = [e for e in served.events() if e["kind"] == "net.blocked"]
    assert len(blocked) == 2 and all(addr in e["data"]["reason"] for e in blocked)


def test_one_private_answer_among_public_ones_refuses_the_name(served):
    served.resolve(["93.184.216.34", "10.0.0.5"])
    assert b"403" in served.ask(CONNECT)
    assert served.calls["connect"] == []


def test_the_proxy_connects_to_the_address_it_checked(served):
    served.resolve(["93.184.216.34"])
    served.ask(CONNECT)
    assert served.calls["connect"] == [("93.184.216.34", 443)]


def test_a_name_that_does_not_resolve_is_a_bad_gateway(served, monkeypatch):
    def fail(host, *a, **k):
        if host != "model.example":
            return real_gai(host, *a, **k)
        raise socket.gaierror("no such host")
    monkeypatch.setattr(socket, "getaddrinfo", fail)
    assert b"502" in served.ask(CONNECT)
    assert [e["kind"] for e in served.events()] == ["net.error"]
