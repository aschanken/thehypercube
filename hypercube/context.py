"""`hypercube context <run_dir>`: where a model's context went, where the prompt prefix broke, and why tool calls
failed, from a run's model log (`model.jsonl`, written by `--model-log`).

Everything is read from the run folder: model.jsonl (one line per call), model-shared.jsonl (the system prompts
and tool lists those lines refer to by hash) and trace.jsonl (the commands that reached the room's shell). The log
is read one line at a time and only the latest request of each conversation is held, so a long log is not loaded
whole.

**Sizes** are characters of the request as sent: exact. Where the server reported the call's prompt tokens, each
category is also given in tokens as an *estimate*: the reported prompt tokens shared out in proportion to
characters (the template's own tokens are spread with them). Nothing else is estimated.

**Conversations (seats).** One log can hold several conversations at once: a worker, its sub-agents, a judge, a
planner asked one question. A call belongs to the same conversation as an earlier one when both have the same
`X-HC-Tag`, the same endpoint and the same structured-output schema name, and it continues it: its first message
after the system prompt is the same, or at least half the messages they both have are identical in place. Anything
else starts a new conversation. Switching between conversations is not a prefix break; a server with one cache slot
(llama.cpp with --parallel 1) still loses its cache at each switch, so switches are counted apart.

**Prefix.** A server reuses its cached prompt only up to the first character that differs from what it saw last.
The prompt is modelled as a sequence of elements in the order chat templates render them: for OpenAI-style chat,
the leading system message(s), then the tool schemas (llama.cpp's templates put them in the system turn), then each
message; for Anthropic's Messages API, the tools, the system prompt, then the messages. A call that only adds
elements after the previous request's last one extends it; a call that changes, reorders or drops an earlier element
breaks the prefix there, and everything after that point of the previous prompt could not be reused.

**Tool-call failures** are attributed only on recorded evidence: the response itself (arguments that are not JSON,
a tool name the request did not offer, a `tool_calls` finish with no call, the output limit hit mid-call), the
trace (whether the command a call asked for reached the room's shell, and its exit code), and the tool result the
harness sent back in the conversation's next request. Where the only evidence is the wording of a tool result, it
says so (`by_wording`).
"""

from __future__ import annotations

import json
import re
from pathlib import Path

CATS = ("system", "tools", "user", "assistant_text", "reasoning", "tool_args", "tool_results", "other")
CAT_WORDS = {"system": "system prompt", "tools": "tool schemas", "user": "user turns", "assistant_text": "assistant text",
             "reasoning": "assistant reasoning", "tool_args": "tool-call arguments", "tool_results": "tool results",
             "other": "anything else"}
ROLE_WORDS = {"user": "user turn", "assistant": "assistant turn", "tool": "tool result", "system": "system message",
              "developer": "developer message"}
REJECT = re.compile(r"not (been )?executed|not allowed|did not allow|refus|unknown tool|no such tool|invalid (tool|argument|json|param)"
                    r"|missing (a )?required|validation|schema|could not (be )?parse|malformed|not a valid", re.I)
FAILED = re.compile(r"\berror\b|no such file|not found|failed|exception|traceback|cannot|could not", re.I)
EXIT = re.compile(r"\bexit(?:ed)?(?: code| status)?[: =]+(-?\d+|none|null)\b", re.I)
MARKUP = re.compile(r"<tool_call>|<function[=>]|<\|tool_call|\"(name|function)\"\s*:\s*\"[A-Za-z_][\w.-]*\"\s*,\s*\"(arguments|parameters)\"")
EXCERPT = 60


def _mask(x):
    try:
        from .control.store import mask
    except Exception:   # the control room's extras are optional; the masking itself is not
        from .html_report import redact
        import os
        return redact(x, os.environ.get("HC_REDACT", "").split(","))[0]
    return mask(x)


def _dumps(x) -> str:
    return json.dumps(x, ensure_ascii=False, separators=(",", ":"), sort_keys=True, default=str)


def _text(x) -> str:
    return x if isinstance(x, str) else "" if x is None else _dumps(x)


class Shared:
    """model-shared.jsonl: {hash: content}."""

    def __init__(self, run_dir: Path):
        self.by_hash: dict[str, object] = {}
        p = Path(run_dir) / "model-shared.jsonl"
        if p.exists():
            with p.open(encoding="utf-8", errors="replace") as fh:
                for line in fh:
                    try:
                        e = json.loads(line)
                        self.by_hash[e["hash"]] = e.get("content")
                    except (ValueError, KeyError, TypeError):
                        continue
        self.missing: set[str] = set()

    def resolve(self, x):
        if isinstance(x, dict) and set(x) == {"$shared"}:
            if x["$shared"] in self.by_hash:
                return self.by_hash[x["$shared"]]
            self.missing.add(x["$shared"])
            return None
        if isinstance(x, str) and x.startswith('{"$shared"'):
            try:
                return self.resolve(json.loads(x))
            except ValueError:
                return x
        return x


# ---------------- a request as elements, and its size by category ----------------
def _parts(content) -> list[tuple[str, str]]:
    """(kind, text) for a message's content: kind is text, reasoning, tool_use, tool_result or other."""
    if content is None:
        return []
    if isinstance(content, str):
        return [("text", content)]
    if not isinstance(content, list):
        return [("other", _dumps(content))]
    out = []
    for b in content:
        if not isinstance(b, dict):
            out.append(("text", str(b)))
            continue
        t = b.get("type")
        if t in ("text", "input_text", "output_text"):
            out.append(("text", str(b.get("text") or "")))
        elif t in ("thinking", "redacted_thinking"):
            out.append(("reasoning", str(b.get("thinking") or b.get("data") or "")))
        elif t == "tool_use":
            out.append(("tool_use", str(b.get("name") or "") + _text(b.get("input"))))
        elif t == "tool_result":
            out.append(("tool_result", "".join(x for _, x in _parts(b.get("content")))))
        else:
            out.append(("other", _dumps(b)))
    return out


def _message_body(m: dict) -> str:
    """What one message puts into the prompt, as one string (content, then reasoning, then calls)."""
    body = "".join(x for _, x in _parts(m.get("content")))
    for k in ("reasoning_content", "reasoning", "thinking"):
        if m.get(k):
            body += "\n[reasoning] " + _text(m[k])
    if m.get("tool_calls"):
        body += "\n[tool_calls] " + _dumps(m["tool_calls"])
    if m.get("tool_call_id"):
        body += "\n[tool_call_id] " + str(m["tool_call_id"])
    return body


def elements(req: dict, kind: str, shared: Shared) -> tuple[list[dict], dict, list[dict]]:
    """(the prompt's elements in render order, chars by category, the messages with shared parts resolved)."""
    chars = dict.fromkeys(CATS, 0)
    msgs = [dict(m, content=shared.resolve(m.get("content"))) if isinstance(m, dict) else {"role": "?", "content": m}
            for m in (req.get("messages") or [])]
    tools = shared.resolve(req.get("tools")) or []
    tools = tools if isinstance(tools, list) else [tools]
    chars["tools"] = len(_dumps(tools)) if tools else 0
    tool_els = [{"kind": "tool", "index": i + 1, "name": _tool_name(t), "body": _dumps(t)} for i, t in enumerate(tools)]
    msg_els = []
    for i, m in enumerate(msgs):
        role = m.get("role")
        msg_els.append({"kind": "message", "index": i + 1, "role": role, "body": _message_body(m)})
        for k, x in _parts(m.get("content")):
            n = len(x)
            if role in ("system", "developer"):
                chars["system"] += n
            elif k == "reasoning":
                chars["reasoning"] += n
            elif k == "tool_use":
                chars["tool_args"] += n
            elif k == "tool_result" or role == "tool":
                chars["tool_results"] += n
            elif k == "other" or role not in ("user", "assistant"):
                chars["other"] += n
            else:
                chars["user" if role == "user" else "assistant_text"] += n
        for k in ("reasoning_content", "reasoning", "thinking"):
            if m.get(k):
                chars["reasoning"] += len(_text(m[k]))
        for tc in m.get("tool_calls") or []:
            fn = (tc or {}).get("function") or {}
            chars["tool_args"] += len(str(fn.get("name") or "")) + len(_text(fn.get("arguments")))
    if kind == "messages":
        system = shared.resolve(req.get("system"))
        sys_text = "".join(x for _, x in _parts(system))
        chars["system"] += len(sys_text)
        sys_els = [{"kind": "system", "index": 0, "body": sys_text}] if system else []
        return tool_els + sys_els + msg_els, chars, msgs
    if kind == "completions":
        prompt = _text(req.get("prompt"))
        chars["user"] += len(prompt)
        return [{"kind": "prompt", "index": 1, "body": prompt}], chars, msgs
    lead = 0
    while lead < len(msg_els) and msg_els[lead]["role"] in ("system", "developer"):
        msg_els[lead]["kind"] = "system"
        lead += 1
    return msg_els[:lead] + tool_els + msg_els[lead:], chars, msgs


def _tool_name(t) -> str:
    if not isinstance(t, dict):
        return "?"
    return str((t.get("function") or {}).get("name") or t.get("name") or "?")


def _kind(path: str) -> str | None:
    p = (path or "").split("?")[0].rstrip("/")
    if p.endswith("/chat/completions"):
        return "chat"
    if p.endswith("/messages"):
        return "messages"
    if p.endswith("/completions"):
        return "completions"
    return None


def _label(e: dict) -> str:
    if e["kind"] == "system":
        return "system prompt" if e.get("role") is None or e["index"] <= 1 else f"system message {e['index']}"
    if e["kind"] == "tool":
        return f"tool #{e['index']} `{e['name']}`"
    if e["kind"] == "prompt":
        return "the prompt"
    return f"message {e['index']} ({ROLE_WORDS.get(e.get('role'), e.get('role') or '?')})"


# ---------------- the response ----------------
def response_view(resp) -> dict:
    """{content, reasoning, calls: [{id, name, raw, args, error}], finish, usage} from a streamed (reassembled) or a
    whole response, OpenAI or Anthropic style."""
    out = {"content": "", "reasoning": "", "calls": [], "finish": None, "usage": {}}
    if not isinstance(resp, dict):
        return out
    out["usage"] = resp.get("usage") or {}
    if "choices" in resp:   # a whole OpenAI response
        ch = (resp.get("choices") or [{}])[0] or {}
        msg = ch.get("message") or {}
        out["finish"] = ch.get("finish_reason")
        out["content"] = _text(msg.get("content") if msg else ch.get("text"))
        out["reasoning"] = _text(msg.get("reasoning_content") or msg.get("reasoning"))
        raw_calls = [{"id": tc.get("id"), "name": (tc.get("function") or {}).get("name"),
                      "arguments": (tc.get("function") or {}).get("arguments")} for tc in msg.get("tool_calls") or []]
    elif isinstance(resp.get("content"), list):   # Anthropic, whole or streamed
        out["finish"] = resp.get("finish") or resp.get("stop_reason")
        raw_calls = []
        for b in resp["content"]:
            if not isinstance(b, dict):
                continue
            if b.get("type") == "text":
                out["content"] += str(b.get("text") or "")
            elif b.get("type") == "thinking":
                out["reasoning"] += str(b.get("thinking") or "")
            elif b.get("type") == "tool_use":
                raw_calls.append({"id": b.get("id"), "name": b.get("name"),
                                  "arguments": b.get("input_json") if "input_json" in b else b.get("input")})
    else:   # a reassembled OpenAI stream
        out["finish"] = resp.get("finish")
        out["content"] = _text(resp.get("content"))
        out["reasoning"] = _text(resp.get("reasoning_content"))
        raw_calls = resp.get("tool_calls") or []
    for tc in raw_calls:
        raw = tc.get("arguments")
        args, err = None, None
        if isinstance(raw, dict):
            args = raw
        elif raw in (None, ""):
            args = {}
        else:
            try:
                args = json.loads(raw)
                if not isinstance(args, dict):
                    args, err = None, "the arguments are JSON but not an object"
            except (ValueError, TypeError) as e:
                err = f"the arguments are not valid JSON ({e})"
        out["calls"].append({"id": tc.get("id"), "name": tc.get("name") or "", "raw": _text(raw), "args": args, "error": err})
    return out


def _tokens(rec: dict, resp: dict) -> dict:
    """What the server reported for the call's prompt: {prompt, completion, cached}; None where it reported nothing.
    The raw usage is read, so a reported 0 stays 0."""
    u = resp.get("usage") or {}
    if "input_tokens" in u:   # Anthropic: input_tokens excludes the cached part
        parts = [u.get("input_tokens"), u.get("cache_read_input_tokens"), u.get("cache_creation_input_tokens")]
        prompt = sum(x or 0 for x in parts) if u.get("input_tokens") is not None else None
        return {"prompt": prompt, "completion": u.get("output_tokens"), "cached": u.get("cache_read_input_tokens")}
    det = u.get("prompt_tokens_details") or {}
    rec_u = rec.get("usage") or {}
    return {"prompt": u.get("prompt_tokens", rec_u.get("in")), "completion": u.get("completion_tokens", rec_u.get("out")),
            "cached": det.get("cached_tokens") if "cached_tokens" in det else rec_u.get("cache_read")}


# ---------------- the analysis ----------------
class Thread:
    def __init__(self, tid: str, key: tuple, n: int):
        self.id, self.key, self.n = tid, key, n
        self.els: list[dict] = []
        self.msgs: list[str] = []      # non-system message bodies, in order
        self.calls = 0
        self.first_seq = self.last_seq = None
        self.total = 0
        self.n_msgs = 0
        self.growth, self.grown = 0, 0
        self.pending: list[dict] = []  # the tool calls of its last response, waiting for their results
        self.pending_seq = None
        self.system_head = ""
        self.first_user = ""


def _continues(t: Thread, msgs: list[str]) -> bool:
    if not t.msgs or not msgs:
        return False
    if t.msgs[0] == msgs[0]:
        return True
    m = min(len(t.msgs), len(msgs))
    return m >= 2 and sum(1 for a, b in zip(t.msgs, msgs) if a == b) / m >= 0.5


def _common(a: str, b: str) -> int:
    n = min(len(a), len(b))
    lo, hi = 0, n
    while lo < hi:   # the longest common prefix, by halving
        mid = (lo + hi + 1) // 2
        if a[:mid] == b[:mid]:
            lo = mid
        else:
            hi = mid - 1
    return lo


def _shared_prefix(prev: list[dict], new: list[dict]) -> tuple[int, int, int]:
    """(index of the first element that differs, characters shared up to it, offset inside that element)."""
    chars = 0
    for j, (a, b) in enumerate(zip(prev, new)):
        if a["body"] != b["body"] or a["kind"] != b["kind"]:
            off = _common(a["body"], b["body"])
            return j, chars + off, off
        chars += len(a["body"])
    return min(len(prev), len(new)), chars, 0


def _excerpt(s: str, off: int) -> str:
    lo = max(0, off - EXCERPT // 2)
    return _mask(("…" if lo else "") + s[lo:off + EXCERPT] + ("…" if off + EXCERPT < len(s) else ""))


def _what_changed(a: dict, b: dict | None, off: int) -> str:
    if b is None:
        return f"{_label(a)} was dropped (the request ends before it)"
    if a["kind"] == "tool" and b["kind"] == "tool":
        if a["name"] != b["name"]:
            return f"tool #{a['index']} was `{a['name']}` and is now `{b['name']}` (the tool list changed or was reordered)"
        try:
            ta, tb = json.loads(a["body"]), json.loads(b["body"])
            fa, fb = ta.get("function") or ta, tb.get("function") or tb
            field = next((k for k in ("description", "parameters", "input_schema", "strict") if fa.get(k) != fb.get(k)), None)
        except (ValueError, AttributeError):
            field = None
        return f"{_label(a)}" + (f" {field}" if field else "") + f" changed at character {off:,}"
    if a["kind"] != b["kind"]:
        return f"{_label(a)} became {_label(b)}"
    if a["kind"] == "system":
        return f"{_label(a)} changed at character {off:,}"
    return f"{_label(a)} was rewritten, from character {off:,}"


def _exec_events(run_dir: Path) -> list[dict]:
    """The commands that reached the room's shell (trace exec.start/exec.end of the agent), in seq order."""
    p = Path(run_dir) / "trace.jsonl"
    out = []
    if not p.exists():
        return out
    with p.open(encoding="utf-8", errors="replace") as fh:
        for line in fh:
            if '"exec.' not in line:
                continue
            try:
                e = json.loads(line)
            except ValueError:
                continue
            if e.get("kind") in ("exec.start", "exec.end") and e.get("source") == "agent":
                d = e.get("data") or {}
                out.append({"seq": e.get("seq") or 0, "kind": e["kind"], "cmd": str(d.get("cmd") or ""),
                            "exit": d.get("exit_code"), "timed_out": d.get("timed_out")})
    return out


def _command_of(args: dict | None) -> str | None:
    if not isinstance(args, dict):
        return None
    for k in ("command", "cmd", "script"):
        if isinstance(args.get(k), str):
            return args[k]
    return None


def _ran(cmd: str, execs: list[dict], lo: int, hi: int | None) -> dict | None:
    """The trace's record of `cmd` reaching the shell between seq lo and hi: its exec.end, or its exec.start with
    exit None when it never ended."""
    c = cmd.strip()
    start = None
    for e in execs:
        if e["seq"] <= lo or (hi is not None and e["seq"] >= hi):
            continue
        t = e["cmd"].strip()
        if t == c or (len(c) > 20 and (c in t or t in c)):
            if e["kind"] == "exec.end":
                return e
            start = start or e
    return start and {**start, "exit": None, "never_ended": True}


def analyze(run_dir: Path, keep_calls: bool = True) -> dict:
    run_dir = Path(run_dir)
    log = run_dir / "model.jsonl"
    if not log.exists():
        return {"run_id": run_dir.name, "available": False,
                "why": "no model.jsonl: run the attempt with --model-log <model server> to record its model calls"}
    shared = Shared(run_dir)
    execs = _exec_events(run_dir)
    threads: list[Thread] = []
    counts = {"lines": 0, "unreadable": 0, "analysed": 0, "other_paths": 0, "errors": 0, "truncated": 0, "streamed": 0,
              "whole": 0, "no_request": 0}
    calls, breaks, compactions, failures = [], [], [], []
    largest_result = None
    peak = None
    switches = 0
    last_thread = None
    tool = {"calls": 0, "ok": 0, "model_malformed": 0, "harness_rejected": 0, "command_failed": 0, "not_attributable": 0,
            "unanswered": 0, "by_tool": {}}
    cache_checks = {"agrees": 0, "more": 0, "less": 0}

    def settle(t: Thread, msgs: list[dict], seq: int, prev_len: int) -> None:
        """The results of t's pending tool calls, from the new request's messages after the previous ones."""
        def found(ms):
            results = [m for m in ms if isinstance(m, dict) and m.get("role") == "tool"]
            blocks = [b for m in ms if isinstance(m, dict) and m.get("role") == "user" and isinstance(m.get("content"), list)
                      for b in m["content"] if isinstance(b, dict) and b.get("type") == "tool_result"]
            return ([(m.get("tool_call_id"), "".join(x for _, x in _parts(m.get("content")))) for m in results]
                    + [(b.get("tool_use_id"), "".join(x for _, x in _parts(b.get("content")))) for b in blocks])
        by_id = {str(i): x for i, x in found(msgs) if i}          # by id anywhere in the request (history may be rewritten)
        ordered = [x for _, x in found(msgs[prev_len:])]           # without ids: in order, after the previous messages
        for k, c in enumerate(t.pending):
            res = by_id.get(str(c["id"])) if c["id"] else (ordered[k] if k < len(ordered) else None)
            judge(c, res, t.pending_seq, seq)
        t.pending = []

    def judge(c: dict, result: str | None, seq: int, next_seq: int | None) -> None:
        """Attribute one well-formed tool call, given its result (None when the log has none)."""
        row = {"seq": seq, "seat": c["seat"], "tool": c["name"], "id": c["id"]}
        cmd = _command_of(c["args"])
        bucket, why = "ok", None
        if result is None:
            bucket = "unanswered"
            why = "no tool result for it in any later request of its conversation (the conversation ended, or the harness never answered it)"
        elif cmd is not None and execs:
            ran = _ran(cmd, execs, seq, next_seq)
            if ran is None:
                rej = bool(REJECT.search(_head(result)))
                bucket = "harness_rejected"
                why = ("the command never reached the room's shell (no matching exec in the trace between this call and "
                       "the next request)" + ("; the result reads as a refusal" if rej else "") + f": {_first(result)}")
                row["evidence"] = "trace"
                row["finish_length"] = c["finish"] == "length"
            elif ran.get("never_ended") or ran["exit"] is None or str(ran["exit"]) != "0" or ran.get("timed_out"):
                bucket = "command_failed"
                how = ("never ended" if ran.get("never_ended") else "timed out" if ran.get("timed_out") else
                       "ended without an exit code" if ran["exit"] is None else f"exited {ran['exit']}")
                why = f"the command ran and {how} (trace seq {ran['seq']})"
                row["evidence"], row["exit"] = "trace", ran["exit"]
        else:
            m = EXIT.search(_head(result))
            if m and m.group(1).lower() not in ("0",):
                bucket, row["evidence"] = "command_failed", "tool result"
                row["exit"], row["by_wording"] = m.group(1), True
                why = f"the tool result reports exit {m.group(1)}" + ("" if execs else " (the trace recorded no commands to check it against)")
            elif not m and REJECT.search(_head(result)):
                bucket, row["by_wording"], row["evidence"] = "harness_rejected", True, "tool result"
                why = f"the harness's result reads as a refusal: {_first(result)}"
            elif not m and FAILED.search(_head(result)):
                bucket, row["by_wording"] = "not_attributable", True
                why = (f"the result reads as a failure ({_first(result)}), but nothing recorded says whether the tool or the "
                       "harness failed: " + ("this tool runs no command the trace could show" if cmd is None else
                                              "the trace recorded no commands"))
        tool["calls"] += 1
        tool[bucket] += 1
        bt = tool["by_tool"].setdefault(c["name"], {"calls": 0, "ok": 0, "model_malformed": 0, "harness_rejected": 0,
                                                    "command_failed": 0, "not_attributable": 0, "unanswered": 0})
        bt["calls"] += 1
        bt[bucket] += 1
        if bucket != "ok":
            failures.append({**row, "class": bucket, "why": _mask(why)})

    with log.open(encoding="utf-8", errors="replace") as fh:
        for line in fh:
            counts["lines"] += 1
            try:
                rec = json.loads(line)
            except ValueError:
                counts["unreadable"] += 1
                continue
            kind = _kind(rec.get("path"))
            if kind is None:
                counts["other_paths"] += 1
                continue
            req = rec.get("request")
            if not isinstance(req, dict):
                counts["no_request"] += 1
                continue
            counts["analysed"] += 1
            seq = rec.get("seq")
            resp = rec.get("response") if isinstance(rec.get("response"), dict) else {}
            rv = response_view(resp)
            counts["streamed" if resp.get("stream") else "whole"] += 1 if resp else 0
            if rec.get("error"):
                counts["errors"] += 1
            if rv["finish"] == "length":
                counts["truncated"] += 1
            els, chars, msgs = elements(req, kind, shared)
            total = sum(chars.values())
            body_msgs = [e["body"] for e in els if e["kind"] == "message"]
            rf = (req.get("response_format") or {}) if isinstance(req.get("response_format"), dict) else {}
            key = (rec.get("tag") or "", kind, (rf.get("json_schema") or {}).get("name") or rf.get("type") or "")
            cands = [t for t in threads if t.key == key and _continues(t, body_msgs)]
            t = max(cands, key=lambda t: _shared_prefix(t.els, els)[1]) if cands else None
            prefix: dict
            if t is None:
                n = sum(1 for x in threads if x.key == key) + 1
                name = key[2] or key[0] or ("chat" if kind == "chat" else kind)
                t = Thread(f"{name} #{n}", key, n)
                sys_el = next((e for e in els if e["kind"] == "system"), None)
                t.system_head = _mask((sys_el or {}).get("body", "")[:80])
                t.first_user = _mask((body_msgs[0] if body_msgs else "")[:80])
                t.first_seq = seq
                threads.append(t)
                prefix = {"kind": "new conversation"}
                prev_len = 0
            else:
                j, shared_chars, off = _shared_prefix(t.els, els)
                prev_total = sum(len(e["body"]) for e in t.els)
                prev_len = t.n_msgs
                if j >= len(t.els):
                    prefix = {"kind": "extends", "shared_chars": shared_chars}
                else:
                    lost = prev_total - shared_chars
                    b = {"seq": seq, "seat": t.id, "after_seq": t.last_seq,
                         "element": _label(t.els[j]), "what": _what_changed(t.els[j], els[j] if j < len(els) else None, off),
                         "before": _excerpt(t.els[j]["body"], off),
                         "after": _excerpt(els[j]["body"], off) if j < len(els) else None,
                         "shared_chars": shared_chars, "previous_chars": prev_total, "not_reusable_chars": lost,
                         "not_reusable_share": round(lost / prev_total, 4) if prev_total else None}
                    prefix = {"kind": "break", **{k: b[k] for k in ("element", "what", "shared_chars", "not_reusable_chars")}}
                    breaks.append(b)
                if total < t.total:
                    compactions.append({"seq": seq, "seat": t.id, "from_chars": t.total, "to_chars": total,
                                        "shrank_by": t.total - total, "share": round((t.total - total) / t.total, 4)})
                prefix["growth_chars"] = total - t.total
                t.growth += total - t.total
                t.grown += 1
            tok = _tokens(rec, resp)
            est = None
            if isinstance(tok["prompt"], (int, float)) and tok["prompt"] and total:
                scale = tok["prompt"] / total
                est = {k: round(v * scale) for k, v in chars.items()}
                if prefix.get("shared_chars") is not None and tok["cached"] is not None:
                    want = prefix["shared_chars"] * scale
                    got = tok["cached"]
                    verdict = "agrees" if abs(got - want) <= max(32, 0.1 * tok["prompt"]) else "more" if got > want else "less"
                    prefix["cache"] = {"reported": got, "shared_prefix_est_tokens": round(want), "verdict": verdict}
                    cache_checks[verdict] += 1
                    if prefix["kind"] == "break":
                        breaks[-1]["cache"] = prefix["cache"]
            switched = last_thread is not None and last_thread is not t
            switches += switched
            last_thread = t
            # this call's tool results answer the pending calls of the conversation's last response
            if t.pending:
                settle(t, msgs, seq, prev_len)
            for m in msgs:
                if isinstance(m, dict) and m.get("role") == "tool":
                    txt = _text(m.get("content"))
                    if largest_result is None or len(txt) > largest_result["chars"]:
                        largest_result = {"seq": seq, "seat": t.id, "chars": len(txt), "tool_call_id": m.get("tool_call_id"),
                                          "start": _mask(txt[:120])}
            t.els, t.msgs, t.total, t.n_msgs = els, body_msgs, total, len(msgs)
            t.calls += 1
            t.last_seq = seq
            # the response: what the model emitted
            offered = {e["name"] for e in els if e["kind"] == "tool"}
            row = {"seq": seq, "seat": t.id, "status": rec.get("status"), "error": rec.get("error"), "finish": rv["finish"],
                   "stream": bool(resp.get("stream")), "chars": chars, "total_chars": total, "tokens": tok,
                   "est_tokens": est, "prefix": prefix, "switched": switched, "tool_calls": len(rv["calls"])}
            if keep_calls:
                calls.append(row)
            if peak is None or total > peak["total_chars"]:
                top = max(chars, key=lambda k: chars[k])
                peak = {"seq": seq, "seat": t.id, "total_chars": total, "largest": {"category": top, "chars": chars[top],
                                                                                     "est_tokens": est and est[top]},
                        "chars": chars, "est_tokens": est}
            if rec.get("error") and not rv["calls"]:
                continue
            if rv["finish"] in ("tool_calls", "tool_use") and not rv["calls"]:
                failures.append({"seq": seq, "seat": t.id, "tool": None, "class": "model_malformed",
                                 "why": f"the response ended as `{rv['finish']}` but carried no tool call", "evidence": "response"})
                tool["calls"] += 1
                tool["model_malformed"] += 1
            if offered and not rv["calls"] and MARKUP.search(rv["content"] or ""):
                failures.append({"seq": seq, "seat": t.id, "tool": None, "class": "model_malformed", "by_wording": True,
                                 "evidence": "response",
                                 "why": _mask("tools were offered, no call came back, and the text looks like a call written out: "
                                              + _first(rv["content"]))})
                tool["calls"] += 1
                tool["model_malformed"] += 1
            for c in rv["calls"]:
                bad = c["error"] or (f"`{c['name']}` is not a tool the request offered" if offered and c["name"] not in offered else None)
                if bad:
                    if rv["finish"] == "length":
                        bad += "; the response hit the output limit (finish: length)"
                    failures.append({"seq": seq, "seat": t.id, "tool": c["name"], "id": c["id"], "class": "model_malformed",
                                     "evidence": "response", "why": _mask(bad), "raw_end": _mask(c["raw"][-80:])})
                    tool["calls"] += 1
                    tool["model_malformed"] += 1
                    bt = tool["by_tool"].setdefault(c["name"], {"calls": 0, "ok": 0, "model_malformed": 0, "harness_rejected": 0,
                                                                "command_failed": 0, "not_attributable": 0, "unanswered": 0})
                    bt["calls"] += 1
                    bt["model_malformed"] += 1
                else:
                    t.pending.append({**c, "seat": t.id, "finish": rv["finish"]})
            t.pending_seq = seq
    for t in threads:   # calls whose conversation never continued
        for c in t.pending:
            judge(c, None, t.pending_seq, None)
    growth = {t.id: {"calls": t.calls, "mean_chars_per_call": round(t.growth / t.grown, 1), "last_chars": t.total}
              for t in threads if t.grown}
    attrib = {k: tool[k] for k in ("model_malformed", "harness_rejected", "command_failed")}
    return _mask({
        "run_id": run_dir.name, "available": True, "log": counts,
        "shared_missing": sorted(shared.missing),
        "seats": [{"id": t.id, "tag": t.key[0] or None, "endpoint": t.key[1], "schema": t.key[2] or None, "calls": t.calls,
                   "first_seq": t.first_seq, "last_seq": t.last_seq, "last_chars": t.total, "system_starts": t.system_head,
                   "first_message_starts": t.first_user} for t in threads],
        "context": {"peak": peak, "growth": growth, "largest_tool_result": largest_result, "compactions": compactions},
        "prefix": {"breaks": breaks, "seat_switches": switches, "cache_checks": cache_checks},
        "tool_calls": {**tool, "attributed": attrib, "failures": failures},
        "calls": calls if keep_calls else None,
        "method": METHOD,
    })


METHOD = {
    "sizes": "characters of the request as sent, by category (exact)",
    "est_tokens": "an estimate: the call's server-reported prompt tokens shared out over the categories in proportion to "
                  "characters; given only where the server reported prompt tokens",
    "seats": "same X-HC-Tag, endpoint and structured-output schema name, and the call continues the conversation (same first "
             "message after the system prompt, or at least half the messages they share identical in place)",
    "prefix_chars": "the prefix is counted in characters of the elements as compared: a message's text with its reasoning, "
                    "tool calls (as JSON) and tool-call id, so it runs a little over the category sizes",
    "prefix": "elements in render order (OpenAI chat: leading system messages, tools, messages; Anthropic: tools, system, "
              "messages); a break is the first element of the previous request that the new one changed, reordered or dropped",
    "cache": "where the server reported cached prompt tokens: they agree with the shared prefix when within 10% of the prompt "
             "(or 32 tokens) of its estimated size in tokens; less means the server had lost part of it (another conversation "
             "ran in between, or it was evicted); more is usual when the server also kept the reply it generated, which the "
             "new request repeats",
    "tool_calls": "model_malformed: evidence in the response; harness_rejected: a well-formed call answered without its "
                  "command reaching the room's shell (trace), or a result that reads as a refusal (by_wording); command_failed: "
                  "non-zero exit or no end in the trace, or an exit code in the tool result (by_wording); not_attributable: a "
                  "result that reads as a failure with nothing recorded to say whose; unanswered: no result in the log",
}


def _head(s: str) -> str:
    """A tool result's first line: where a harness says what happened, before any output or file content (which
    can say anything)."""
    return (s or "").lstrip().split("\n", 1)[0][:200]


def _first(s: str, n: int = 140) -> str:
    s = " ".join(str(s or "").split())
    return s if len(s) <= n else s[: n - 1] + "…"


# ---------------- reading it ----------------
def _k(n) -> str:
    return "-" if n is None else f"{n:,}"


def render(r: dict, show_calls: bool = False, limit: int = 12) -> str:
    if not r.get("available"):
        return f"{r['run_id']}: {r['why']}"
    lg = r["log"]
    out = [f"# {r['run_id']}  model log: {lg['analysed']} calls analysed of {lg['lines']} lines "
           f"({lg['other_paths']} not completions, {lg['unreadable']} unreadable; {lg['errors']} errored, "
           f"{lg['truncated']} cut off at the output limit; {lg['streamed']} streamed, {lg['whole']} whole)"]
    if not lg["analysed"]:
        out.append("  no completion calls in the log: nothing to analyse")
        return "\n".join(out)
    if r["shared_missing"]:
        out.append(f"  model-shared.jsonl lacks {len(r['shared_missing'])} shared part(s); those count as empty")
    out.append(f"\n## Conversations ({len(r['seats'])}; told apart by tag, endpoint, schema and how each call continues one)")
    for s in r["seats"][:limit]:
        out.append(f"  {s['id']:<20} {s['calls']:>4} calls  seq {s['first_seq']}-{s['last_seq']}  last {_k(s['last_chars'])} chars"
                   f"  first message: {_first(s['first_message_starts'], 60)}")
    if len(r["seats"]) > limit:
        out.append(f"  ... and {len(r['seats']) - limit} more")
    c = r["context"]
    p = c["peak"]
    if p:
        est = p["est_tokens"]
        out.append(f"\n## Where the context goes (characters, exact; tokens are an estimate from the reported prompt tokens)")
        out.append(f"  peak: seq {p['seq']} ({p['seat']}), {_k(p['total_chars'])} chars"
                   + (f", ~{_k(sum(est.values()))} tokens" if est else ", no prompt tokens reported"))
        for k in CATS:
            if p["chars"][k]:
                share = p["chars"][k] / p["total_chars"]
                out.append(f"    {CAT_WORDS[k]:<20} {_k(p['chars'][k]):>10} chars {share:>5.0%}" + (f"  ~{_k(est[k])} tokens (est.)" if est else ""))
    for sid, g in list(c["growth"].items())[:limit]:
        out.append(f"  growth {sid}: {g['mean_chars_per_call']:+,.0f} chars per call over {g['calls']} calls")
    if c["largest_tool_result"]:
        x = c["largest_tool_result"]
        out.append(f"  largest tool result: {_k(x['chars'])} chars at seq {x['seq']} ({x['seat']}): {_first(x['start'], 80)}")
    if c["compactions"]:
        out.append(f"  context shrank {len(c['compactions'])} time(s):")
        for x in c["compactions"][:limit]:
            out.append(f"    seq {x['seq']} ({x['seat']}): {_k(x['from_chars'])} -> {_k(x['to_chars'])} chars ({x['share']:.0%} less)")
    else:
        out.append("  the context never shrank within a conversation")
    pr = r["prefix"]
    cc = pr["cache_checks"]
    out.append(f"\n## Prefix breaks: {len(pr['breaks'])}  (conversation switches: {pr['seat_switches']}; reported cache vs "
               f"shared prefix: {cc['agrees']} agree, {cc['less']} less, {cc['more']} more)")
    for b in pr["breaks"][:limit]:
        out.append(f"  seq {b['seq']} ({b['seat']}, after seq {b['after_seq']}): {b['what']}")
        out.append(f"    not reusable: {_k(b['not_reusable_chars'])} of {_k(b['previous_chars'])} chars of the previous prompt"
                   + (f" ({b['not_reusable_share']:.0%})" if b["not_reusable_share"] is not None else ""))
        out.append(f"    before: {json.dumps(b['before'], ensure_ascii=False)}")
        out.append(f"    after:  {json.dumps(b['after'], ensure_ascii=False) if b['after'] is not None else '(gone)'}")
        if b.get("cache"):
            x = b["cache"]
            out.append(f"    server reported {_k(x['reported'])} cached tokens; the shared prefix is ~{_k(x['shared_prefix_est_tokens'])}"
                       f" (est.): {'agrees' if x['verdict'] == 'agrees' else 'it reused ' + x['verdict'] + ' than that'}")
    if len(pr["breaks"]) > limit:
        out.append(f"  ... and {len(pr['breaks']) - limit} more (--json has them all)")
    tc = r["tool_calls"]
    out.append(f"\n## Tool calls: {tc['calls']}  ok {tc['ok']} · model malformed {tc['model_malformed']} · harness rejected "
               f"{tc['harness_rejected']} · command failed {tc['command_failed']} · not attributable {tc['not_attributable']}"
               f" · no result in the log {tc['unanswered']}")
    for name, row in sorted(tc["by_tool"].items(), key=lambda kv: -kv[1]["calls"])[:limit]:
        bad = {k: v for k, v in row.items() if k not in ("calls", "ok") and v}
        out.append(f"  {name or '(none)':<12} {row['calls']:>5}  " + (", ".join(f"{k.replace('_', ' ')} {v}" for k, v in bad.items()) or "all ok"))
    shown = [f for f in tc["failures"] if f["class"] != "unanswered"]
    for f in shown[:limit]:
        out.append(f"  seq {f['seq']} {f['tool'] or '-'}: {f['class'].replace('_', ' ')}{' (by wording)' if f.get('by_wording') else ''}: {f['why']}")
    if len(shown) > limit:
        out.append(f"  ... and {len(shown) - limit} more (--json has them all)")
    if show_calls and r.get("calls"):
        out.append("\n## Calls")
        for x in r["calls"]:
            out.append(f"  seq {x['seq']:>5} {x['seat']:<18} {_k(x['total_chars']):>9} chars  prompt {_k(x['tokens']['prompt'])}"
                       f" cached {_k(x['tokens']['cached'])}  {x['prefix']['kind']}" + (" (switched)" if x["switched"] else ""))
    return "\n".join(out)
