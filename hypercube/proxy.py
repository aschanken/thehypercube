"""Egress proxy that runs in a sidecar container. It is the sandbox's only way out.

Handles CONNECT (HTTPS) and absolute-URI HTTP requests, enforces a host allowlist,
and logs every attempt (allowed or blocked) as one JSON line. Standard library only.
"""

from __future__ import annotations

import argparse
import fnmatch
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


def pipe(a: socket.socket, b: socket.socket) -> tuple[int, int]:
    up = down = 0
    socks = [a, b]
    while True:
        r, _, x = select.select(socks, [], socks, 60)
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
            upstream = socket.create_connection((host, port), timeout=20)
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
        up, down = pipe(self.connection, upstream)
        upstream.close()
        log(kind="allowed", client=client, method=method, host=host, port=port, url=url,
            bytes_up=up, bytes_down=down, duration=round(time.time() - start, 3))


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
    ARGS = ap.parse_args()
    ARGS.allow_list = [] if ARGS.allow in ("", "-") else ARGS.allow.split(",")
    log(kind="proxy.ready", allow=ARGS.allow_list)
    Server(("0.0.0.0", ARGS.port), Handler).serve_forever()


if __name__ == "__main__":
    main()
