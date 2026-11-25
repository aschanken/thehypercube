"""A scripted, OpenAI-compatible model server for exercising the harness without a real model.

    python3 tests/stubs/stub_engine.py --script tests/stubs/git-merge-conflict.json --port 8099

Each reply is the next step of the script, chosen by how many tool results the conversation already holds:
a tool call ({"tool": "bash", "args": {...}}) or, past the end, a final message. Streams (SSE) when asked.
Also answers /v1/models, /health and a minimal Anthropic /v1/messages, for the recorder's tests."""

from __future__ import annotations

import argparse
import json
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer


def make_server(script: list[dict], port: int = 0, delay: float = 0.0) -> ThreadingHTTPServer:
    class H(BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.1"

        def log_message(self, *a):
            pass

        def _json(self, obj, status=200):
            b = json.dumps(obj).encode()
            self.send_response(status)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(b)))
            self.end_headers()
            self.wfile.write(b)

        def do_GET(self):
            if self.path.rstrip("/") == "/health":
                return self._json({"status": "ok"})
            if self.path.rstrip("/") == "/v1/models":
                return self._json({"object": "list", "data": [{"id": "stub", "object": "model"}]})
            self._json({"error": "not found"}, 404)

        def do_POST(self):
            body = json.loads(self.rfile.read(int(self.headers.get("Content-Length") or 0)) or b"{}")
            time.sleep(delay)
            if self.path == "/v1/messages":
                return self._anthropic(body)
            if self.path != "/v1/chat/completions":
                return self._json({"error": "not found"}, 404)
            done = sum(1 for m in body.get("messages", []) if m.get("role") == "tool")
            usage = {"prompt_tokens": len(json.dumps(body)) // 4, "completion_tokens": 0, "total_tokens": 0}
            if done < len(script):
                step = script[done]
                call = {"id": f"call_{done}", "type": "function",
                        "function": {"name": step["tool"], "arguments": json.dumps(step["args"])}}
                msg = {"role": "assistant", "content": step.get("say", ""), "reasoning_content": step.get("think", ""),
                       "tool_calls": [call]}
            else:
                msg = {"role": "assistant", "content": "done"}
            usage["completion_tokens"] = len(json.dumps(msg)) // 4
            usage["total_tokens"] = usage["prompt_tokens"] + usage["completion_tokens"]
            if not body.get("stream"):
                return self._json({"id": f"stub-{done}", "object": "chat.completion", "model": "stub",
                                   "choices": [{"index": 0, "message": msg,
                                                "finish_reason": "tool_calls" if msg.get("tool_calls") else "stop"}],
                                   "usage": usage})
            self.send_response(200)
            self.send_header("Content-Type", "text/event-stream")
            self.send_header("Connection", "close")
            self.end_headers()

            def chunk(delta, finish=None, use=None):
                c = {"id": f"stub-{done}", "object": "chat.completion.chunk", "model": "stub",
                     "choices": [{"index": 0, "delta": delta, "finish_reason": finish}]}
                if use:
                    c["usage"] = use
                self.wfile.write(b"data: " + json.dumps(c).encode() + b"\n\n")
                self.wfile.flush()

            if msg.get("reasoning_content"):
                chunk({"reasoning_content": msg["reasoning_content"]})
            for word in (msg.get("content") or "").split(" "):
                chunk({"content": word + " "})
            for i, tc in enumerate(msg.get("tool_calls") or []):
                args = tc["function"]["arguments"]
                chunk({"tool_calls": [{"index": i, "id": tc["id"], "type": "function",
                                       "function": {"name": tc["function"]["name"], "arguments": args[: len(args) // 2]}}]})
                chunk({"tool_calls": [{"index": i, "function": {"arguments": args[len(args) // 2:]}}]})
            chunk({}, "tool_calls" if msg.get("tool_calls") else "stop", usage)
            self.wfile.write(b"data: [DONE]\n\n")
            self.wfile.flush()
            self.close_connection = True

        def _anthropic(self, body):
            text = "stub reply"
            usage = {"input_tokens": len(json.dumps(body)) // 4, "output_tokens": 2}
            if not body.get("stream"):
                return self._json({"id": "msg_stub", "type": "message", "role": "assistant", "model": "stub",
                                   "content": [{"type": "text", "text": text}], "stop_reason": "end_turn",
                                   "usage": usage})
            self.send_response(200)
            self.send_header("Content-Type", "text/event-stream")
            self.send_header("Connection", "close")
            self.end_headers()
            for e in [{"type": "message_start", "message": {"id": "msg_stub", "model": "stub",
                                                            "usage": {"input_tokens": usage["input_tokens"]}}},
                      {"type": "content_block_start", "index": 0, "content_block": {"type": "thinking", "thinking": ""}},
                      {"type": "content_block_delta", "index": 0, "delta": {"type": "thinking_delta", "thinking": "hm"}},
                      {"type": "content_block_start", "index": 1, "content_block": {"type": "text", "text": ""}},
                      {"type": "content_block_delta", "index": 1, "delta": {"type": "text_delta", "text": text}},
                      {"type": "message_delta", "delta": {"stop_reason": "end_turn"}, "usage": {"output_tokens": 2}},
                      {"type": "message_stop"}]:
                self.wfile.write(f"event: {e['type']}\ndata: {json.dumps(e)}\n\n".encode())
                self.wfile.flush()
            self.close_connection = True

    srv = ThreadingHTTPServer(("127.0.0.1", port), H)
    srv.daemon_threads = True
    return srv


def serve_in_thread(script: list[dict], delay: float = 0.0) -> ThreadingHTTPServer:
    srv = make_server(script, 0, delay)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    return srv


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--script", required=True)
    ap.add_argument("--port", type=int, default=8099)
    ap.add_argument("--delay", type=float, default=0.05, help="seconds per reply, so model time shows")
    a = ap.parse_args()
    make_server(json.load(open(a.script)), a.port, a.delay).serve_forever()
