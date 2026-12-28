"""Echo backend for the nginx-proxy task. Reports exactly what it received, so the grader can see
what nginx forwarded. `web` answers HTML (and WebSocket on /ws); `api` answers JSON."""

import base64
import hashlib
import json
import socket
import sys
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

NAME, PORT = sys.argv[1], int(sys.argv[2])
HITS = "/var/log/hc/backend-hits.log"
WS_GUID = "258EAFA5-E914-47DA-95CA-C5AB0DC85B11"


class Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def log_message(self, *a):
        pass

    def _hit(self, body_len=0):
        with open(HITS, "a") as fh:
            fh.write(json.dumps({"ts": time.time(), "backend": NAME, "method": self.command, "path": self.path,
                                 "body_len": body_len}) + "\n")

    def _echo(self, body_len=0):
        return {"backend": NAME, "method": self.command, "path": self.path, "body_len": body_len,
                "headers": {k: v for k, v in self.headers.items()}}

    def _send(self, code, ctype, payload: bytes):
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(payload)))
        self.end_headers()
        self.wfile.write(payload)

    def do_GET(self):
        if NAME == "web" and self.path.startswith("/ws") and self.headers.get("Upgrade", "").lower() == "websocket":
            return self._websocket()
        self._hit()
        echo = self._echo()
        if NAME == "api" and self.path.startswith("/big"):
            rows = [{"id": i, "name": f"user-{i}", "email": f"user{i}@example.test", "active": i % 3 != 0}
                    for i in range(400)]
            return self._send(200, "application/json", json.dumps({"echo": echo, "rows": rows}).encode())
        if NAME == "api":
            return self._send(200, "application/json", json.dumps(echo).encode())
        filler = "".join(f"<li>Item {i}: the quick brown fox jumps over the lazy dog</li>" for i in range(80))
        html = (f"<!doctype html><html><head><title>Web app</title></head><body><h1>Web app</h1>"
                f"<pre id=\"echo\">{json.dumps(echo)}</pre><ul>{filler}</ul></body></html>")
        self._send(200, "text/html; charset=utf-8", html.encode())

    def do_POST(self):
        n = int(self.headers.get("Content-Length", 0) or 0)
        remaining = n
        while remaining > 0:
            chunk = self.rfile.read(min(65536, remaining))
            if not chunk:
                break
            remaining -= len(chunk)
        self._hit(n)
        self._send(200, "application/json", json.dumps(self._echo(n)).encode())

    def _websocket(self):
        self._hit()
        key = self.headers.get("Sec-WebSocket-Key", "")
        accept = base64.b64encode(hashlib.sha1((key + WS_GUID).encode()).digest()).decode()
        self.send_response(101, "Switching Protocols")
        self.send_header("Upgrade", "websocket")
        self.send_header("Connection", "Upgrade")
        self.send_header("Sec-WebSocket-Accept", accept)
        self.end_headers()
        self.wfile.flush()
        sock: socket.socket = self.connection
        sock.settimeout(10)
        try:
            hdr = self.rfile.read(2)
            length = hdr[1] & 0x7F
            if length == 126:
                length = int.from_bytes(self.rfile.read(2), "big")
            mask = self.rfile.read(4) if hdr[1] & 0x80 else b"\0\0\0\0"
            data = bytes(b ^ mask[i % 4] for i, b in enumerate(self.rfile.read(length)))
            reply = b"echo:" + data
            self.wfile.write(bytes([0x81, len(reply)]) + reply)
            self.wfile.flush()
        except Exception:
            pass
        self.close_connection = True


ThreadingHTTPServer(("127.0.0.1", PORT), Handler).serve_forever()
