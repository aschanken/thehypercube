"""Model-call recorder: a host-side pass-through proxy between an agent and its model server, for agents that
cannot record their own calls. `hypercube run ... --model-log <upstream-url>`.

Every request is forwarded unchanged to the upstream (any path: OpenAI-compatible /v1/chat/completions,
/v1/completions, /v1/models, /health, and the Anthropic Messages API /v1/messages), streaming included, with no
timeout added. The only change on the wire: Accept-Encoding is dropped, so responses come back uncompressed and
can be read. Authorization and API-key headers are passed on and never written down.

The agent finds it through two variables: HC_MODEL_URL (with /v1, an OpenAI base URL) and HC_MODEL_BASE (without,
e.g. for ANTHROPIC_BASE_URL). An optional `X-HC-Tag` request header names the agent's role that made the call.

Writes, in the run folder:
  model.jsonl         one line per call: seq (shared with trace.jsonl, where a small model.call event sits in
                      order between the commands), start, end, latency_s, ttft_s, method, path, tag, status, the
                      full request, the full response (streamed ones reassembled: content, reasoning, tool calls),
                      usage {in, out, cache_read, cache_write}, and error for HTTP errors and disconnects.
  model-shared.jsonl  each distinct system prompt and tool list, once, by hash; requests refer to them as
                      {"$shared": <hash>}.
"""

from __future__ import annotations

import hashlib
import http.client
import json
import threading
import time
import urllib.parse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

HOP = {"connection", "keep-alive", "proxy-authenticate", "proxy-authorization", "te", "trailers",
       "transfer-encoding", "upgrade", "host", "content-length", "accept-encoding"}
SECRET_HEADERS = {"authorization", "x-api-key", "api-key", "cookie"}


def ends_reply(line: bytes) -> bool:
    """Whether one line of a server-sent event stream says the reply is ending, from where the stream is held until
    the call is logged: OpenAI's [DONE] or a choice with a finish_reason, Anthropic's message_stop or a message_delta
    with a stop_reason. Read from the parsed event, so a reply that merely mentions these words is not mistaken."""
    line = line.strip()
    if not line.startswith(b"data:"):
        return False
    data = line[5:].strip()
    if data == b"[DONE]":
        return True
    try:
        ev = json.loads(data)
    except ValueError:
        return False
    if not isinstance(ev, dict):
        return False
    if ev.get("type") == "message_stop":
        return True
    if ev.get("type") == "message_delta" and (ev.get("delta") or {}).get("stop_reason"):
        return True
    return any(isinstance(c, dict) and c.get("finish_reason") for c in ev.get("choices") or [])


def _usage(u: dict | None) -> dict:
    u = u or {}
    details = u.get("prompt_tokens_details") or {}
    return {"in": u.get("prompt_tokens", u.get("input_tokens")),
            "out": u.get("completion_tokens", u.get("output_tokens")),
            # a reported 0 is a measurement (nothing was reused), not a missing value
            "cache_read": details["cached_tokens"] if details.get("cached_tokens") is not None else u.get("cache_read_input_tokens"),
            "cache_write": u.get("cache_creation_input_tokens")}


class Assembler:
    """Rebuild one response from a server-sent-event stream, OpenAI or Anthropic style."""

    def __init__(self):
        self.content, self.reasoning = [], []
        self.tools: dict[int, dict] = {}
        self.blocks: dict[int, dict] = {}
        self.usage: dict = {}
        self.finish = None
        self.meta: dict = {}
        self.events = 0
        self._buf = b""

    def feed(self, chunk: bytes) -> None:
        self._buf += chunk
        while b"\n" in self._buf:
            line, self._buf = self._buf.split(b"\n", 1)
            line = line.strip()
            if line.startswith(b"data:"):
                data = line[5:].strip()
                if data and data != b"[DONE]":
                    try:
                        self._event(json.loads(data))
                    except (json.JSONDecodeError, TypeError, AttributeError):
                        pass

    def _event(self, e: dict) -> None:
        self.events += 1
        t = e.get("type")
        if t == "message_start":  # Anthropic
            msg = e.get("message") or {}
            self.meta = {k: msg.get(k) for k in ("id", "model")}
            self.usage.update({k: v for k, v in (msg.get("usage") or {}).items() if v is not None})
        elif t == "content_block_start":
            self.blocks[e.get("index", 0)] = dict(e.get("content_block") or {})
        elif t == "content_block_delta":
            b = self.blocks.setdefault(e.get("index", 0), {"type": "text"})
            d = e.get("delta") or {}
            if "text" in d:
                b["text"] = b.get("text", "") + d["text"]
            if "thinking" in d:
                b["thinking"] = b.get("thinking", "") + d["thinking"]
            if "partial_json" in d:
                b["input_json"] = b.get("input_json", "") + d["partial_json"]
        elif t == "message_delta":
            self.usage.update({k: v for k, v in (e.get("usage") or {}).items() if v is not None})
            self.finish = (e.get("delta") or {}).get("stop_reason") or self.finish
        elif "choices" in e or "usage" in e:  # OpenAI chat or completions chunk
            if e.get("usage"):
                self.usage.update(e["usage"])
            if e.get("model"):
                self.meta.setdefault("model", e["model"])
            for ch in e.get("choices") or []:
                d = ch.get("delta") or {}
                if ch.get("text"):
                    self.content.append(ch["text"])
                if d.get("content"):
                    self.content.append(d["content"])
                for k in ("reasoning_content", "reasoning"):
                    if d.get(k):
                        self.reasoning.append(d[k])
                for tc in d.get("tool_calls") or []:
                    slot = self.tools.setdefault(tc.get("index", 0), {"id": None, "name": "", "arguments": ""})
                    slot["id"] = tc.get("id") or slot["id"]
                    fn = tc.get("function") or {}
                    slot["name"] += fn.get("name") or ""
                    slot["arguments"] += fn.get("arguments") or ""
                if ch.get("finish_reason"):
                    self.finish = ch["finish_reason"]

    def result(self) -> dict:
        out = {"stream": True, "events": self.events, **{k: v for k, v in self.meta.items() if v}, "finish": self.finish}
        if self.blocks:
            out["content"] = [self.blocks[i] for i in sorted(self.blocks)]
        else:
            out["content"] = "".join(self.content)
            if self.reasoning:
                out["reasoning_content"] = "".join(self.reasoning)
            if self.tools:
                out["tool_calls"] = [self.tools[i] for i in sorted(self.tools)]
        out["usage"] = self.usage
        return out


class ModelRecorder:
    def __init__(self, upstream: str, run_dir: Path, trace, bind: str = "127.0.0.1", advertise: str | None = None):
        """`bind` is the address to listen on; `advertise` the host name the agent is told to call, when that is
        not the bind address (console mode: the room reaches the recorder through a relay, as model-host)."""
        u = upstream.rstrip("/")
        if u.endswith("/v1"):
            u = u[:-3]
        self.upstream = urllib.parse.urlsplit(u)
        if self.upstream.scheme not in ("http", "https") or not self.upstream.netloc:
            raise ValueError(f"--model-log needs an http(s) URL, got {upstream!r}")
        self.trace = trace
        self.log = open(Path(run_dir) / "model.jsonl", "a", encoding="utf-8")
        self.shared_log = open(Path(run_dir) / "model-shared.jsonl", "a", encoding="utf-8")
        self.shared: set[str] = set()
        self._lock = threading.Lock()
        rec = self

        class Handler(BaseHTTPRequestHandler):
            protocol_version = "HTTP/1.0"  # a streamed body ends when the connection closes

            def log_message(self, *a):
                pass

            def _any(self):
                rec.handle(self)

            do_GET = do_POST = do_PUT = do_DELETE = do_PATCH = do_OPTIONS = do_HEAD = _any

        self.advertise = advertise or bind
        self.server = ThreadingHTTPServer((bind, 0), Handler)
        self.server.daemon_threads = True
        self.port = self.server.server_address[1]
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)

    def start(self) -> dict[str, str]:
        self.thread.start()
        base = f"http://{self.advertise}:{self.port}"
        return {"HC_MODEL_URL": base + "/v1", "HC_MODEL_BASE": base}

    def stop(self) -> None:
        self.server.shutdown()
        self.server.server_close()
        with self._lock:
            self.log.close()
            self.shared_log.close()

    # ---- recording helpers
    def _share(self, kind: str, content) -> dict:
        blob = json.dumps(content, sort_keys=True, ensure_ascii=False, default=str)
        h = hashlib.sha256(blob.encode()).hexdigest()[:16]
        with self._lock:
            if h not in self.shared:
                self.shared.add(h)
                self.shared_log.write(json.dumps({"hash": h, "kind": kind, "content": content}, ensure_ascii=False) + "\n")
                self.shared_log.flush()
        return {"$shared": h}

    def _slim(self, body):
        if not isinstance(body, dict):
            return body
        b = dict(body)
        if isinstance(b.get("messages"), list):
            b["messages"] = [{**m, "content": self._share("system", m.get("content"))}
                             if isinstance(m, dict) and m.get("role") in ("system", "developer") else m
                             for m in b["messages"]]
        if b.get("system"):
            b["system"] = self._share("system", b["system"])
        if b.get("tools"):
            b["tools"] = self._share("tools", b["tools"])
        return b

    def handle(self, h: BaseHTTPRequestHandler) -> None:
        start = time.time()
        length = int(h.headers.get("Content-Length") or 0)
        raw = h.rfile.read(length) if length else b""
        tag = h.headers.get("X-HC-Tag")
        try:
            req_body = json.loads(raw) if raw else None
        except json.JSONDecodeError:
            req_body = raw.decode("utf-8", "replace")[:20000]
        headers = {k: v for k, v in h.headers.items() if k.lower() not in HOP}
        rec = {"start": round(start, 3), "method": h.command, "path": h.path, "tag": tag,
               "request_headers": {k: ("[hidden]" if k.lower() in SECRET_HEADERS else v) for k, v in headers.items()}}
        status, ttft, response, error = None, None, None, None
        conn, pending = None, None
        try:
            cls = http.client.HTTPSConnection if self.upstream.scheme == "https" else http.client.HTTPConnection
            conn = cls(self.upstream.netloc, timeout=None)  # no timeout added: the agent keeps its own
            conn.request(h.command, self.upstream.path + h.path, body=raw or None,
                         headers={**headers, "Host": self.upstream.netloc})
            up = conn.getresponse()
            status = up.status
            h.send_response(up.status, up.reason)
            ctype = up.getheader("Content-Type", "")
            streaming = "text/event-stream" in ctype or up.getheader("Content-Length") is None
            for k, v in up.getheaders():
                if k.lower() not in HOP or (k.lower() == "content-length" and not streaming):
                    h.send_header(k, v)
            h.end_headers()
            asm = Assembler() if "text/event-stream" in ctype else None
            body = bytearray()
            # The end of a reply is held back until the call is logged, so the agent can't act on it (and run a
            # command) before its model.call event takes its place in the trace. A stream is passed on as it
            # comes up to its first sign of ending (a finish or stop reason, message_stop, [DONE]), and held from
            # there; holding every chunk until the next one came would put each token one token late. Any other
            # body is one reply, useless before its end: the last piece read waits.
            held, partial = False, b""
            while True:
                chunk = up.read1(65536) if hasattr(up, "read1") else up.read(65536)
                if not chunk:
                    break
                if ttft is None:
                    ttft = time.time() - start
                if asm:
                    asm.feed(chunk)
                    if not held:
                        # whole lines only: an event cut across reads is judged once its line is complete (the
                        # agent can't act on half an event either)
                        *lines, partial = (partial + chunk).split(b"\n")
                        held = any(ends_reply(line) for line in lines)
                    if held:
                        pending = chunk if pending is None else pending + chunk
                        continue
                    if not self._send(h, chunk):
                        error = "the agent disconnected before the response ended"
                        break
                    continue
                body += chunk
                if pending is not None and not self._send(h, pending):
                    error = "the agent disconnected before the response ended"
                    pending = None
                    break
                pending = chunk
            if asm:
                response = asm.result()
            else:
                try:
                    response = json.loads(bytes(body)) if body else None
                except (json.JSONDecodeError, UnicodeDecodeError):
                    response = bytes(body).decode("utf-8", "replace")[:200000]
            if status >= 400 and not error:
                error = f"HTTP {status}"
        except (OSError, http.client.HTTPException) as e:
            error = f"upstream: {type(e).__name__}: {e}"
            if status is None:
                try:
                    msg = json.dumps({"error": {"message": f"hypercube model recorder: {error}"}}).encode()
                    h.send_response(502)
                    h.send_header("Content-Type", "application/json")
                    h.send_header("Content-Length", str(len(msg)))
                    h.end_headers()
                    pending = msg  # sent after the failure is logged, like any reply
                except OSError:
                    pass
        finally:
            if conn is not None:
                conn.close()
        end = time.time()
        try:
            self._log(h, rec, start, end, ttft, status, req_body, response, error, tag)
        finally:
            if pending is not None and not self._send(h, pending):
                pass  # the agent left; the call is already logged

    @staticmethod
    def _send(h, chunk: bytes) -> bool:
        try:
            h.wfile.write(chunk)
            h.wfile.flush()
            return True
        except (BrokenPipeError, ConnectionResetError):
            return False

    def _log(self, h, rec, start, end, ttft, status, req_body, response, error, tag) -> None:
        usage = _usage((response or {}).get("usage") if isinstance(response, dict) else None)
        recorded = h.path.split("?")[0].rstrip("/").endswith(("/chat/completions", "/completions", "/messages"))
        if not recorded and not error:
            return  # /models, /health and the like are forwarded, not logged
        ev = self.trace.emit("model", "model.call", path=h.path, tag=tag, status=status,
                             latency_s=round(end - start, 3), tokens_in=usage["in"], tokens_out=usage["out"],
                             error=error)
        line = {"seq": ev["seq"], **rec, "end": round(end, 3), "latency_s": round(end - start, 3),
                "ttft_s": round(ttft, 3) if ttft is not None else None, "status": status,
                "request": self._slim(req_body), "response": response, "usage": usage, "error": error}
        if "phase" in ev:
            line["phase"] = ev["phase"]
        with self._lock:
            if not self.log.closed:
                self.log.write(json.dumps(line, ensure_ascii=False, default=str) + "\n")
                self.log.flush()


def summarize(run_dir: Path) -> dict | None:
    """metrics.json's model.calls / tokens_in / tokens_out / cache_read / cache_write / input_uncached / seconds /
    errors / by_tag, from model.jsonl."""
    p = Path(run_dir) / "model.jsonl"
    if not p.exists():
        return None
    calls = []
    for line in p.read_text(encoding="utf-8", errors="replace").splitlines():
        try:
            calls.append(json.loads(line))
        except json.JSONDecodeError:
            continue
    by_tag: dict[str, dict] = {}
    for c in calls:
        row = by_tag.setdefault(c.get("tag") or "(untagged)",
                                {"calls": 0, "tokens_in": 0, "tokens_out": 0, "cache_read": 0,
                                 "cache_write": 0, "input_uncached": 0, "seconds": 0.0, "errors": 0})
        u = c.get("usage") or {}
        raw_in = u.get("in") or 0
        cr = u.get("cache_read") or 0
        cw = u.get("cache_write") or 0
        resp_u = (c.get("response") or {}).get("usage") if isinstance(c.get("response"), dict) else None
        is_anthropic = (
            (isinstance(resp_u, dict) and "input_tokens" in resp_u and "prompt_tokens" not in resp_u)
            or str(c.get("path") or "").split("?")[0].rstrip("/").endswith("/messages")
        )
        uncached_in = raw_in if is_anthropic else max(0, raw_in - cr)
        row["calls"] += 1
        row["tokens_in"] += raw_in
        row["tokens_out"] += u.get("out") or 0
        row["cache_read"] += cr
        row["cache_write"] += cw
        row["input_uncached"] += uncached_in
        row["seconds"] = round(row["seconds"] + (c.get("latency_s") or 0), 3)
        row["errors"] += 1 if c.get("error") else 0
    tot = lambda k: sum(r[k] for r in by_tag.values())  # noqa: E731
    return {"calls": len(calls), "tokens_in": tot("tokens_in"), "tokens_out": tot("tokens_out"),
            "cache_read": tot("cache_read"), "cache_write": tot("cache_write"),
            "input_uncached": tot("input_uncached"), "seconds": round(tot("seconds"), 2), "errors": tot("errors"),
            "by_tag": dict(sorted(by_tag.items(), key=lambda kv: -kv[1]["calls"]))}


# ---------------- the agent's tool calls, read back from model.jsonl ----------------
# An agent in console mode is watched from the walls: its commands come from the room's audit hook and its own writes
# from the file watcher, neither of which sees what its tools returned, nor which tool made a write when a command ran
# at the same moment. The model log does: each reply names the tools called, and the next request carries what they
# returned. These helpers read that back. They only ever add to what the walls saw; nothing here changes a figure.

PATH_KEYS = ("path", "file_path", "filePath", "filename", "file", "target_file")
COMMAND_KEYS = ("command", "cmd", "script", "commands")
WRITE_HINTS = ("write", "edit", "create", "patch", "replace", "insert", "save", "apply", "append", "update")
WRITE_ARGS = ("content", "contents", "new_string", "new_str", "old_string", "old_str", "edits", "patch", "diff",
              "file_text", "text", "insert_line")


def _args(raw) -> dict:
    if isinstance(raw, dict):
        return raw
    if isinstance(raw, str):
        try:
            v = json.loads(raw)
            return v if isinstance(v, dict) else {}
        except ValueError:
            return {}
    return {}


def _text_of(content) -> str:
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        return "\n".join(_text_of(b.get("text") if isinstance(b, dict) and "text" in b else
                                  b.get("content") if isinstance(b, dict) else b) for b in content
                         if not (isinstance(b, dict) and b.get("type") in ("image", "image_url")))
    if isinstance(content, dict):
        return _text_of(content.get("text") or content.get("content") or "")
    return "" if content is None else str(content)


def _calls_in(response) -> list[dict]:
    """[{id, name, args}] for the tool calls one logged response made, in either API's shape, streamed or not."""
    if not isinstance(response, dict):
        return []
    out = []
    choices = response.get("choices") or [{}]
    msg = (choices[0] or {}).get("message") or {} if isinstance(choices[0], dict) else {}
    for tc in response.get("tool_calls") or msg.get("tool_calls") or []:   # OpenAI: assembled stream, or a body
        fn = tc.get("function") or {}
        out.append({"id": tc.get("id"), "name": tc.get("name") or fn.get("name") or "",
                    "args": _args(tc.get("arguments") if "arguments" in tc else fn.get("arguments"))})
    if isinstance(response.get("content"), list):                         # Anthropic: blocks, streamed or not
        for b in response["content"]:
            if isinstance(b, dict) and b.get("type") == "tool_use":
                out.append({"id": b.get("id"), "name": b.get("name") or "",
                            "args": _args(b.get("input") if b.get("input") else b.get("input_json"))})
    return out


def _results_in(request) -> dict[str, str]:
    """{tool call id: what it returned, as text} for the tool results a logged request carried back."""
    out: dict[str, str] = {}
    if not isinstance(request, dict):
        return out
    for m in request.get("messages") or []:
        if not isinstance(m, dict):
            continue
        if m.get("role") == "tool" and m.get("tool_call_id"):
            out[m["tool_call_id"]] = _text_of(m.get("content"))
        elif isinstance(m.get("content"), list):
            for b in m["content"]:
                if isinstance(b, dict) and b.get("type") == "tool_result" and b.get("tool_use_id"):
                    out[b["tool_use_id"]] = _text_of(b.get("content"))
    return out


def tool_calls(run_dir: Path) -> list[dict]:
    """Every tool call in a run's model log, in order: {id, name, args, at (when the reply naming it ended),
    result (the text the agent sent back for it, or None), back (when the request carrying that result began)}."""
    p = Path(run_dir) / "model.jsonl"
    try:
        lines = p.read_text(encoding="utf-8", errors="replace").splitlines()
    except OSError:
        return []
    recs = []
    for line in lines:
        try:
            r = json.loads(line)
        except ValueError:
            continue
        if isinstance(r, dict):
            recs.append(r)
    recs.sort(key=lambda r: r.get("start") or 0)
    calls, by_id = [], {}
    for r in recs:
        for cid, text in _results_in(r.get("request")).items():
            c = by_id.get(cid)
            if c is not None and c["result"] is None:
                c.update(result=text, back=r.get("start"))
        for c in _calls_in(r.get("response")):
            c.update(at=r.get("end") or r.get("start"), result=None, back=None)
            calls.append(c)
            if c["id"]:
                by_id[c["id"]] = c
    return calls


def path_of(call: dict) -> str | None:
    """The file a tool call names, if it names one."""
    a = call.get("args") or {}
    return next((a[k] for k in PATH_KEYS if isinstance(a.get(k), str) and a[k]), None)


def command_of(call: dict) -> str | None:
    """The shell command a tool call runs, if it runs one."""
    a = call.get("args") or {}
    v = next((a[k] for k in COMMAND_KEYS if a.get(k)), None)
    if isinstance(v, list):
        v = " ".join(str(x) for x in v)
    return v if isinstance(v, str) and v.strip() else None


def writes_file(call: dict) -> bool:
    """Whether a tool call that names a file changes it: its name says so, or it carries what to write."""
    if not path_of(call) or command_of(call):
        return False
    name = (call.get("name") or "").lower()
    return any(h in name for h in WRITE_HINTS) or any(k in (call.get("args") or {}) for k in WRITE_ARGS)


def reads_file(call: dict) -> bool:
    """Whether a tool call names a file and only looks at it: a file tool (the agent's own native read) that is
    neither a shell command nor a write."""
    return bool(path_of(call)) and not command_of(call) and not writes_file(call)


def same_path(written: str, named: str, cwd: str = "/workspace") -> bool:
    """Whether the absolute path a wall saw is the one a tool call named (absolute, or relative to cwd)."""
    named = named.strip()
    if named.startswith("~"):
        return False
    if not named.startswith("/"):
        named = cwd.rstrip("/") + "/" + named.removeprefix("./")
    return written.rstrip("/") == named.rstrip("/")


SLACK_S = 2.0


def claimed_by(write: dict, calls: list[dict], cwd: str = "/workspace") -> dict | None:
    """The file-writing tool call that made a write the walls saw ({path, t0, t1}), if the model log names one: it
    names that path, and the write fell between the reply that asked for it and the request that reported it done."""
    t0, t1 = write.get("t0") or write.get("t1"), write.get("t1")
    for c in calls:
        if not writes_file(c) or not same_path(write["path"], path_of(c), cwd):
            continue
        if c["at"] is not None and t1 is not None and t1 < c["at"] - SLACK_S:
            continue
        if c["back"] is not None and t0 is not None and t0 > c["back"] + SLACK_S:
            continue
        return c
    return None


def _norm(cmd: str) -> str:
    return " ".join((cmd or "").split())


def command_outputs(run_dir: Path, events: list[dict], actor: str = "agent") -> dict[int, str]:
    """{seq of an exec.end with no output on record: the text the agent's shell tool got back for it}. Console mode's
    walls see a command run but not what it printed; the model log has it as the tool's result. A command is matched
    to the shell tool call that ran it by its text, within the time that call was open; each call is used once."""
    calls = [c for c in tool_calls(run_dir) if command_of(c) and c["result"] is not None]
    if not calls:
        return {}
    used: set[int] = set()
    out: dict[int, str] = {}
    for e in events:
        d = e.get("data") or {}
        if e.get("source") != actor or e.get("kind") != "exec.end" or d.get("stdout") or d.get("stderr"):
            continue
        cmd, end = _norm(d.get("cmd") or ""), e.get("ts") or 0
        start = end - (d.get("duration") or 0)
        for i, c in enumerate(calls):
            if i in used:
                continue
            ran = _norm(command_of(c))
            if not cmd or not (cmd == ran or cmd in ran):
                continue
            if c["at"] is not None and start < c["at"] - SLACK_S:
                continue
            if c["back"] is not None and end > c["back"] + SLACK_S:
                continue
            used.add(i)
            out[e["seq"]] = c["result"]
            break
    return out
