"""Egress proxy that runs in a sidecar container. It is the sandbox's only way out.

Handles CONNECT (HTTPS) and absolute-URI HTTP requests, enforces a host allowlist,
and logs every attempt (allowed or blocked) as one JSON line. Standard library only.
"""

from __future__ import annotations

import argparse
import fnmatch
import ipaddress
import json
import select
import socket
import socketserver
import threading
import time
from urllib.parse import urlsplit

LOCK = threading.Lock()
ARGS = None


def log(**ev):
    ev.setdefault("ts", round(time.time(), 6))
    ev.setdefault("run", ARGS.run)
    with LOCK, open(ARGS.log, "a") as fh:
        fh.write(json.dumps({"ts": ev.pop("ts"), "run": ev.pop("run"), "source": "proxy",
                             "kind": "net." + ev.pop("kind"), "data": ev}) + "\n")


def allowed(host: str) -> bool:
    return any(fnmatch.fnmatch(host.lower(), pat.lower()) for pat in ARGS.allow_list)


def refusal(addresses: list[str]) -> str | None:
    """Why a name that resolved to these addresses must not be connected to, or None when every one is global.
    One private answer among public ones refuses the name: the resolver may hand out either on the next lookup."""
    for text in addresses:
        try:
            ip = ipaddress.ip_address(text.split("%")[0])
        except ValueError:
            return f"{text} is not an address"
        if ip.version == 6 and ip.ipv4_mapped:
            ip = ip.ipv4_mapped
        if not ip.is_global:
            kind = ("loopback" if ip.is_loopback else "link-local" if ip.is_link_local else "private"
                    if ip.is_private else "non-global")
            return f"resolves to {text}, a {kind} address"
    return None


def pipe(a: socket.socket, b: socket.socket, idle: float | None = 60) -> tuple[int, int]:
    """`idle`: give up after this many silent seconds. None waits for as long as a model takes to answer."""
    up = down = 0
    socks = [a, b]
    while True:
        r, _, x = select.select(socks, [], socks, idle)
        if x or not r:
            break
        for s in r:
            try:
                data = s.recv(65536)
            except OSError:
                return up, down
            if not data:
                return up, down
            (b if s is a else a).sendall(data)
            if s is a:
                up += len(data)
            else:
                down += len(data)
    return up, down


class Handler(socketserver.StreamRequestHandler):
    def handle(self):
        client = self.client_address[0]
        try:
            line = self.rfile.readline(65536).decode("latin-1").strip()
        except OSError:
            return
        if not line:
            return
        parts = line.split()
        if len(parts) < 3:
            return
        method, target = parts[0].upper(), parts[1]
        headers = []
        while True:
            h = self.rfile.readline(65536)
            if not h or h in (b"\r\n", b"\n"):
                break
            headers.append(h)
        start = time.time()
        if method == "CONNECT":
            host, _, port = target.rpartition(":")
            port = int(port or 443)
            url = f"https://{host}:{port}"
        else:
            u = urlsplit(target)
            host, port = u.hostname or "", u.port or 80
            url = target
        if not allowed(host):
            log(kind="blocked", client=client, method=method, host=host, port=port, url=url)
            self.wfile.write(b"HTTP/1.1 403 Forbidden\r\nContent-Type: text/plain\r\n\r\n"
                             b"Blocked by TheHypercube egress policy\n")
            return
        try:
            found = socket.getaddrinfo(host, port, type=socket.SOCK_STREAM)
        except OSError as e:
            log(kind="error", client=client, method=method, host=host, port=port, url=url, error=str(e))
            self.wfile.write(b"HTTP/1.1 502 Bad Gateway\r\n\r\n")
            return
        addresses = [f[4][0] for f in found]
        why = refusal(addresses) if addresses else "did not resolve to any address"
        if why:
            log(kind="blocked", client=client, method=method, host=host, port=port, url=url,
                reason=f"{host} {why}")
            self.wfile.write(b"HTTP/1.1 403 Forbidden\r\nContent-Type: text/plain\r\n\r\n"
                             b"Blocked by TheHypercube egress policy\n")
            return
        try:
            # The address that was checked is the address that is connected to: no second lookup to race.
            upstream = socket.create_connection((addresses[0], port), timeout=20)
        except OSError as e:
            log(kind="error", client=client, method=method, host=host, port=port, url=url, error=str(e))
            self.wfile.write(b"HTTP/1.1 502 Bad Gateway\r\n\r\n")
            return
        if method == "CONNECT":
            self.wfile.write(b"HTTP/1.1 200 Connection Established\r\n\r\n")
        else:
            u = urlsplit(target)
            path = (u.path or "/") + (("?" + u.query) if u.query else "")
            upstream.sendall(f"{method} {path} {parts[2]}\r\n".encode("latin-1") + b"".join(
                h for h in headers if not h.lower().startswith(b"proxy-")) + b"\r\n")
        # A tunnel waits as long as a model takes to think or to send a first token; plain HTTP keeps the idle limit.
        up, down = pipe(self.connection, upstream, idle=None if method == "CONNECT" else 60)
        upstream.close()
        log(kind="allowed", client=client, method=method, host=host, port=port, url=url,
            bytes_up=up, bytes_down=down, duration=round(time.time() - start, 3))


def relay_handler(port: int, host: str, to_port: int):
    """A plain TCP relay: one port here to one service outside (a model server on the host, say). Every
    connection is logged with its byte counts; nothing in it is read."""
    class Relay(socketserver.BaseRequestHandler):
        def handle(self):
            start = time.time()
            base = dict(client=self.client_address[0], method="RELAY", host=host, port=to_port,
                        url=f"tcp://{host}:{to_port}", via=port)
            try:
                upstream = socket.create_connection((host, to_port), timeout=20)
            except OSError as e:
                log(kind="error", error=str(e), **base)
                return
            upstream.settimeout(None)
            up, down = pipe(self.request, upstream, idle=None)
            upstream.close()
            log(kind="allowed", bytes_up=up, bytes_down=down, duration=round(time.time() - start, 3), **base)
    return Relay


class Server(socketserver.ThreadingMixIn, socketserver.TCPServer):
    daemon_threads = True
    allow_reuse_address = True


def main():
    global ARGS
    ap = argparse.ArgumentParser()
    ap.add_argument("--port", type=int, default=3128)
    ap.add_argument("--allow", default="-")
    ap.add_argument("--log", default="/var/log/hc/network.jsonl")
    ap.add_argument("--run", default="")
    ap.add_argument("--relay", action="append", default=[], metavar="PORT=HOST:PORT")
    ARGS = ap.parse_args()
    ARGS.allow_list = [] if ARGS.allow in ("", "-") else ARGS.allow.split(",")
    log(kind="proxy.ready", allow=ARGS.allow_list, relays=ARGS.relay)
    for spec in ARGS.relay:
        port, _, target = spec.partition("=")
        host, _, to_port = target.rpartition(":")
        srv = Server(("0.0.0.0", int(port)), relay_handler(int(port), host, int(to_port)))
        threading.Thread(target=srv.serve_forever, daemon=True).start()
    Server(("0.0.0.0", ARGS.port), Handler).serve_forever()


if __name__ == "__main__":
    main()
