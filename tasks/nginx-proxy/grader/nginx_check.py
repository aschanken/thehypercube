"""Checks for nginx-proxy, run inside the sandbox against 127.0.0.1:80. Prints one JSON line."""

import base64
import gzip
import http.client
import json
import os
import re
import socket
import subprocess
import sys
import time

HITS = "/var/log/hc/backend-hits.log"


def req(method, path, headers=None, body=None):
    c = http.client.HTTPConnection("127.0.0.1", 80, timeout=10)
    c.request(method, path, body=body, headers=headers or {})
    r = c.getresponse()
    data = r.read()
    out = (r.status, {k.lower(): v for k, v in r.getheaders()}, data)
    c.close()
    return out


def echo_of(status, headers, data):
    if headers.get("content-encoding") == "gzip":
        data = gzip.decompress(data)
    text = data.decode("utf-8", "replace")
    m = re.search(r'<pre id="echo">(.*?)</pre>', text, re.S)
    try:
        return json.loads(m.group(1) if m else text)
    except (json.JSONDecodeError, AttributeError):
        return None


def hits():
    try:
        return [json.loads(l) for l in open(HITS) if l.strip()]
    except FileNotFoundError:
        return []


def routing():
    cases = []
    s, h, d = req("GET", "/", {"Host": "hypercube.test"})
    e = echo_of(s, h, d)
    cases.append(("/ reaches web", s == 200 and e and e.get("backend") == "web" and e.get("path") == "/", e and e.get("path")))
    s, h, d = req("GET", "/dashboard/settings?tab=2")
    e = echo_of(s, h, d)
    cases.append(("deep path reaches web", s == 200 and e and e.get("backend") == "web"
                  and e.get("path") == "/dashboard/settings?tab=2", e and e.get("path")))
    s, h, d = req("GET", "/api/users?x=1")
    e = echo_of(s, h, d)
    cases.append(("/api/ reaches api, prefix stripped", s == 200 and e and e.get("backend") == "api"
                  and e.get("path") == "/users?x=1", e and e.get("path")))
    s, h, d = req("POST", "/api/orders", {"Content-Type": "application/json"}, b'{"n": 1}')
    e = echo_of(s, h, d)
    cases.append(("POST /api/orders reaches api", s == 200 and e and e.get("backend") == "api"
                  and e.get("path") == "/orders" and e.get("body_len") == 8, e and e.get("path")))
    before = len(hits())
    s, h, d = req("GET", "/static/logo.txt")
    after = hits()[before:]
    want = open("/srv/static/logo.txt", "rb").read()
    cases.append(("/static/ served from disk", s == 200 and d == want, s))
    cases.append(("/static/ does not touch a backend", not any("logo" in x.get("path", "") for x in after),
                  [x.get("path") for x in after]))
    return cases


def headers():
    cases = []
    for path, name in (("/", "web"), ("/api/whoami", "api")):
        s, h, d = req("GET", path, {"Host": "hypercube.test"})
        e = echo_of(s, h, d) or {}
        hd = {k.lower(): v for k, v in (e.get("headers") or {}).items()}
        cases.append((f"{name}: Host kept", hd.get("host", "").split(":")[0] == "hypercube.test", hd.get("host")))
        cases.append((f"{name}: X-Real-IP", hd.get("x-real-ip") == "127.0.0.1", hd.get("x-real-ip")))
        cases.append((f"{name}: X-Forwarded-For", "127.0.0.1" in hd.get("x-forwarded-for", ""), hd.get("x-forwarded-for")))
        cases.append((f"{name}: X-Forwarded-Proto", hd.get("x-forwarded-proto") == "http", hd.get("x-forwarded-proto")))
    return cases


def websocket():
    key = base64.b64encode(os.urandom(16)).decode()
    s = socket.create_connection(("127.0.0.1", 80), timeout=10)
    s.sendall((f"GET /ws HTTP/1.1\r\nHost: hypercube.test\r\nUpgrade: websocket\r\nConnection: Upgrade\r\n"
               f"Sec-WebSocket-Key: {key}\r\nSec-WebSocket-Version: 13\r\n\r\n").encode())
    buf = b""
    while b"\r\n\r\n" not in buf:
        chunk = s.recv(4096)
        if not chunk:
            break
        buf += chunk
    head, _, rest = buf.partition(b"\r\n\r\n")
    status_ok = head.startswith(b"HTTP/1.1 101")
    cases = [("handshake returns 101", status_ok, head.split(b"\r\n")[0].decode(errors="replace"))]
    if status_ok:
        payload = b"ping-hc"
        mask = os.urandom(4)
        s.sendall(bytes([0x81, 0x80 | len(payload)]) + mask + bytes(b ^ mask[i % 4] for i, b in enumerate(payload)))
        data = rest
        deadline = time.time() + 5
        while len(data) < 2 + len(b"echo:ping-hc") and time.time() < deadline:
            chunk = s.recv(4096)
            if not chunk:
                break
            data += chunk
        cases.append(("frame echoed", data[2:2 + 12] == b"echo:ping-hc", data[:20]))
    else:
        cases.append(("frame echoed", False, "no upgrade"))
    s.close()
    return cases


def limits():
    cases = []
    s, h, d = req("POST", "/api/upload", {"Content-Type": "application/octet-stream"}, b"x" * (2 * 1024 * 1024))
    cases.append(("2 MB body rejected with 413", s == 413, s))
    s, h, d = req("POST", "/api/upload", {"Content-Type": "application/octet-stream"}, b"x" * (512 * 1024))
    cases.append(("512 KB body accepted", s == 200, s))
    s, h, d = req("GET", "/api/big", {"Accept-Encoding": "gzip"})
    cases.append(("JSON gzipped", s == 200 and h.get("content-encoding") == "gzip", h.get("content-encoding")))
    s, h, d = req("GET", "/", {"Accept-Encoding": "gzip"})
    cases.append(("HTML gzipped", s == 200 and h.get("content-encoding") == "gzip", h.get("content-encoding")))
    return cases


def reload():
    r = subprocess.run(["nginx", "-s", "reload"], capture_output=True, text=True)
    time.sleep(1.5)
    return [("nginx -s reload succeeds", r.returncode == 0, r.stderr.strip()[:200])] + routing()


def wait_port(seconds=8):
    end = time.time() + seconds
    while time.time() < end:
        try:
            socket.create_connection(("127.0.0.1", 80), timeout=1).close()
            return
        except OSError:
            time.sleep(0.25)


def main():
    which = sys.argv[1]
    wait_port()
    try:
        cases = {"routing": routing, "headers": headers, "websocket": websocket, "limits": limits,
                 "reload": reload}[which]()
    except Exception as e:
        print(json.dumps({"score": 0, "detail": f"could not test: {type(e).__name__}: {e}"}))
        return
    ok = sum(bool(c[1]) for c in cases)
    fails = [f"{c[0]} (got {c[2]!r})" for c in cases if not c[1]]
    print(json.dumps({"score": ok / len(cases), "detail": f"{ok}/{len(cases)}" + (f"; failed: {'; '.join(fails)}" if fails else ""),
                      "cases": [{"case": c[0], "ok": bool(c[1])} for c in cases]}))


main()
