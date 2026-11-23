"""Exec bridge: lets an agent CLI on the host run commands inside the sandbox, with every call logged.

The runner starts a small HTTP server on 127.0.0.1 with a random token and puts three shims on the
agent's PATH:
  hc-exec  "<bash command>"        run a command in the sandbox; prints stdout/stderr, exits with its code
  hc-read  <path>                   print a file from the sandbox
  hc-write <path>  (stdin)          write stdin to a file in the sandbox
"""

from __future__ import annotations

import base64
import json
import secrets
import stat
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from .sandbox import Sandbox, SandboxClosed

SHIM = r'''#!/usr/bin/env python3
import base64, json, os, sys, urllib.request
URL, TOKEN = os.environ["HC_BRIDGE_URL"], os.environ["HC_BRIDGE_TOKEN"]
def call(path, payload):
    req = urllib.request.Request(URL + path, data=json.dumps(payload).encode(),
                                 headers={"Content-Type": "application/json", "X-HC-Token": TOKEN})
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    with opener.open(req, timeout=3600) as r:
        return json.loads(r.read())
MODE = "%s"
if MODE == "exec":
    if len(sys.argv) < 2:
        sys.exit("usage: hc-exec '<bash command>' [cwd]")
    res = call("/exec", {"cmd": sys.argv[1], "cwd": sys.argv[2] if len(sys.argv) > 2 else "/workspace"})
    if "error" in res:
        sys.stderr.write("hc-exec: " + res["error"] + "\n"); sys.exit(125)
    sys.stdout.write(res["stdout"]); sys.stderr.write(res["stderr"]); sys.exit(res["exit_code"])
elif MODE == "read":
    res = call("/read", {"path": sys.argv[1]})
    if "error" in res:
        sys.stderr.write("hc-read: " + res["error"] + "\n"); sys.exit(1)
    sys.stdout.buffer.write(base64.b64decode(res["data"]))
elif MODE == "write":
    data = sys.stdin.buffer.read()
    res = call("/write", {"path": sys.argv[1], "data": base64.b64encode(data).decode()})
    if "error" in res:
        sys.stderr.write("hc-write: " + res["error"] + "\n"); sys.exit(1)
'''


class Bridge:
    def __init__(self, sb: Sandbox, bin_dir: Path):
        self.sb = sb
        self.token = secrets.token_hex(16)
        self.bin_dir = bin_dir
        bridge = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *a):  # silence default stderr logging
                pass

            def do_POST(self):
                if self.headers.get("X-HC-Token") != bridge.token:
                    self.send_response(403)
                    self.end_headers()
                    return
                body = json.loads(self.rfile.read(int(self.headers.get("Content-Length", 0))) or b"{}")
                try:
                    if self.path == "/exec":
                        res = bridge.sb.exec(body["cmd"], cwd=body.get("cwd", "/workspace"),
                                             timeout=float(body.get("timeout", 600))).as_dict()
                    elif self.path == "/read":
                        data = bridge.sb.read_file(body["path"])
                        res = {"error": "no such file"} if data is None else {"data": base64.b64encode(data).decode()}
                    elif self.path == "/write":
                        bridge.sb.write_file(body["path"], base64.b64decode(body["data"]))
                        res = {"ok": True}
                    else:
                        res = {"error": "unknown endpoint"}
                except SandboxClosed as e:
                    res = {"error": str(e)}
                except Exception as e:
                    res = {"error": f"{type(e).__name__}: {e}"}
                out = json.dumps(res).encode()
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(out)))
                self.end_headers()
                self.wfile.write(out)

        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.url = f"http://127.0.0.1:{self.server.server_address[1]}"
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)

    def start(self) -> dict[str, str]:
        self.bin_dir.mkdir(parents=True, exist_ok=True)
        for name, mode in (("hc-exec", "exec"), ("hc-read", "read"), ("hc-write", "write")):
            p = self.bin_dir / name
            p.write_text(SHIM % mode)
            p.chmod(p.stat().st_mode | stat.S_IEXEC | stat.S_IXGRP | stat.S_IXOTH)
        self.thread.start()
        return {"HC_BRIDGE_URL": self.url, "HC_BRIDGE_TOKEN": self.token}

    def stop(self) -> None:
        self.server.shutdown()
        self.server.server_close()
