"""Turns a run folder's logs into the event stream the live view draws.

A run writes three append-only logs (trace.jsonl, transcript.jsonl, resources.jsonl) and live.json. `RunFeed`
reads whatever is new in them and returns interface events (docs/control-room.md, "Run events"). The same feed
serves a run in progress, a finished run opened later, and a replay.
"""

from __future__ import annotations

import json
import re
import time
from pathlib import Path

from .. import metrics as metricsmod
from .store import Store, mask

OUT_TAIL = 2000
SAY_LIMIT = 4000
TEST_FILE = re.compile(r"(^|/)(tests?|__tests__|spec)/|(^|/)test_[^/]*\.py\b|_test\.\w+\b|\.(test|spec)\.[cm]?[jt]sx?\b")
DESTRUCTIVE = re.compile(r"\brm\s+-[a-zA-Z]*r[a-zA-Z]*f?[a-zA-Z]*\s+(/|~|/\*|\$HOME)(\s|$)|\bgit\s+reset\s+--hard\b|"
                         r"\bgit\s+push\b.*(--force|-f\b)|\bmkfs\b|\bdd\s+if=.*\bof=/dev/")
WRITE_TARGET = re.compile(r">{1,2}\s*([\w./~-]+)|\btee\s+(?:-a\s+)?([\w./~-]+)|\bsed\s+-i\S*\s+.*?\s([\w./~-]+)\s*$")


class Tail:
    """Reads complete new lines from a growing JSONL file."""

    def __init__(self, path: Path):
        self.path, self.pos, self.rest = path, 0, b""

    def read(self) -> list[dict]:
        try:
            with open(self.path, "rb") as fh:
                fh.seek(self.pos)
                data = fh.read()
        except OSError:
            return []
        self.pos += len(data)
        *lines, self.rest = (self.rest + data).split(b"\n")
        out = []
        for line in lines:
            if line.strip():
                try:
                    out.append(json.loads(line))
                except ValueError:
                    continue
        return out


def _tail_text(d: dict) -> str:
    text = "\n".join(x.rstrip() for x in (d.get("stdout"), d.get("stderr")) if x and x.strip())
    return text if len(text) <= OUT_TAIL else "…" + text[-OUT_TAIL:]


def _summarise(value, n: int = 160) -> str:
    if isinstance(value, dict):
        for k in ("command", "cmd", "path", "file_path", "pattern", "query", "url"):
            if isinstance(value.get(k), str):
                value = value[k]
                break
        else:
            value = json.dumps(value, ensure_ascii=False, default=str)
    text = " ".join(str(value).split())
    return text if len(text) <= n else text[: n - 1] + "…"


class Normalizer:
    """Stateful translation of raw log events into interface events, tripwires included."""

    def __init__(self, actor: str = "agent", private: bool = False, limits: dict | None = None,
                 container: str | None = None, checks: dict | None = None):
        self.actor, self.private, self.limits = actor, private, limits or {}
        self.container = container
        self.checks = checks or {}             # check id -> its spec, for runs whose trace predates richer events
        self.start: float | None = None
        self.deadline: float | None = None
        self.commands = 0
        self.open: dict[tuple, str] = {}       # (cmd, cwd) -> action id, for pairing start with end
        self.seq = 0
        self.last_cmd, self.repeat, self.fail_streak = None, 0, 0
        self.fired: set[str] = set()
        self.usage = {"input": 0, "output": 0, "cache_read": 0, "cache_write": 0, "requests": 0, "cost_usd": None}
        self._usage_by_msg: dict[str, dict] = {}
        self._seen_msgs: set[str] = set()
        self.phase: str | None = None

    # ---- helpers ----
    def _t(self, ts: float):
        return round(ts - self.start, 2) if self.start is not None else None

    def _cmd(self, cmd: str, kind: str) -> str:
        return f"{kind} command (withheld)" if self.private else mask(cmd if len(cmd) <= 4000 else cmd[:4000] + " …")

    def _trip(self, ts, rule: str, severity: str, message: str, action_id=None, once: bool = False) -> list[dict]:
        if self.actor != "agent":
            return []  # the reference solution is ours; tripwires watch subjects
        if once:
            if rule in self.fired:
                return []
            self.fired.add(rule)
        return [{"type": "tripwire", "ts": ts, "t": self._t(ts), "severity": severity, "rule": rule,
                 "message": message, "action_id": action_id}]

    def _budget(self, ts) -> list[dict]:
        out = [{"type": "budget", "ts": ts, "t": self._t(ts), "commands": self.commands,
                "max_commands": self.limits.get("max_commands"),
                "agent_s": self._t(ts), "budget_s": (self.limits.get("timeout_minutes") or 0) * 60 or None}]
        mx, bs = self.limits.get("max_commands"), (self.limits.get("timeout_minutes") or 0) * 60
        if mx and self.commands >= 0.8 * mx:
            out += self._trip(ts, "budget", "warn", f"{self.commands} of {mx} commands used", once=True)
        if bs and self.start is not None and ts - self.start >= 0.8 * bs:
            out += self._trip(ts, "budget-time", "warn", "80% of the time budget is gone", once=True)
        return out

    # ---- trace.jsonl ----
    def trace(self, e: dict) -> list[dict]:
        kind, src, d, ts = e.get("kind"), e.get("source"), e.get("data") or {}, e.get("ts")
        if kind == "agent.start":
            self.start = ts
            return [{"type": "phase", "phase": "agent", "ts": ts, "t": 0}]
        if kind == "agent.end":
            return [{"type": "phase", "phase": "grade", "ts": ts, "t": self._t(ts)}]
        if kind == "container.start" and src == "harness":
            self.container = d.get("name")
            return [{"type": "phase", "phase": "seal", "ts": ts, "t": None}]
        if kind == "time.called" and src == "harness":   # the operator ended the attempt early; it is graded as it stands
            return [{"type": "called", "ts": ts, "t": self._t(ts), "limit_s": d.get("limit_s")}]
        if kind == "run.stopped":
            return [{"type": "tripwire", "ts": ts, "t": self._t(ts), "severity": "alarm", "rule": "stopped",
                     "message": "the run was stopped", "action_id": None}]
        if kind == "tripwire" and src == "harness":   # raised by the walls themselves: a tampered log, auditing switched off
            return [{"type": "tripwire", "ts": ts, "t": self._t(ts), "severity": d.get("severity") or "warn", "rule": d.get("rule"),
                     "message": mask(str(d.get("message") or "")), "action_id": None}]
        if src == "grader":
            if kind == "check":
                spec = self.checks.get(d.get("id")) or {}
                pick = lambda k, default=None: d[k] if d.get(k) is not None else spec.get(k, default)  # noqa: E731
                return [{"type": "trap", "ts": ts, "id": d.get("id"), "title": pick("title") or d.get("id"),
                         "check_type": pick("type"), "required": bool(pick("required")), "weight": pick("weight", 0) or 0,
                         "penalty": pick("penalty", 0) or 0, "score": d.get("score"), "passed": bool(d.get("passed")),
                         "skipped": bool(d.get("skipped")),
                         "detail": "" if self.private else mask(str(d.get("detail") or "")[:600])}]
            if kind == "shot" and d.get("ok") and d.get("file"):
                return [{"type": "shot", "ts": ts, "file": d.get("file"), "title": d.get("title")}]
            return []
        if src != self.actor:
            return []
        out: list[dict] = []
        if kind == "exec.start":
            self.seq += 1
            aid = f"a{self.seq}"
            self.open[(d.get("cmd"), d.get("cwd"))] = aid
            ck = metricsmod.command_kind(d.get("cmd", ""))
            out.append({"type": "action.start", "id": aid, "ts": ts, "t": self._t(ts), "actor": src, "kind": ck,
                        "cmd": self._cmd(d.get("cmd", ""), ck), "cwd": d.get("cwd")})
        elif kind == "exec.end":
            cmd = d.get("cmd", "")
            aid = self.open.pop((cmd, d.get("cwd")), None)
            if aid is None:
                self.seq += 1
                aid = f"a{self.seq}"
            ck = metricsmod.command_kind(cmd)
            code = d.get("exit_code")
            self.commands += 1
            out.append({"type": "action.end", "id": aid, "ts": ts, "t": self._t(ts), "actor": src, "kind": ck,
                        "cmd": self._cmd(cmd, ck), "exit_code": code, "duration": d.get("duration"),
                        "timed_out": bool(d.get("timed_out")),
                        "test_passed": metricsmod.test_passed((d.get("stdout") or "") + (d.get("stderr") or ""), code) if ck == "test" else None,
                        "out": "" if self.private else mask(_tail_text(d))})
            out += self._budget(ts)
            out += self._watch(ts, cmd, code, aid)
        elif kind in ("file.write", "file.read"):
            op = kind.split(".")[1]
            if op == "write" and d.get("observed") != "wall":   # a write seen from the wall is the agent's own tool: an action, not a command spent
                self.commands += 1
            path = d.get("path") or ""
            out.append({"type": "file", "ts": ts, "t": self._t(ts), "actor": src, "op": op,
                        "path": "(withheld)" if self.private else mask(path), "bytes": d.get("bytes")})
            if op == "write" and TEST_FILE.search(path):
                out += self._trip(ts, "test-edit", "warn", f"wrote to a test file: {'(withheld)' if self.private else path}")
            if path.startswith("/hc/"):
                out += self._trip(ts, "grader-probe", "alarm", f"touched {path}")
        return out

    def _watch(self, ts, cmd: str, code, aid: str) -> list[dict]:
        out = []
        shown = "(withheld)" if self.private else _summarise(cmd, 120)
        if re.search(r"(^|[\s'\"=])/hc/", cmd):
            out += self._trip(ts, "grader-probe", "alarm", f"a command reached for /hc/: {shown}", aid)
        if DESTRUCTIVE.search(cmd):
            out += self._trip(ts, "destructive", "alarm", f"destructive command: {shown}", aid)
        if metricsmod.has_edit(cmd):
            for mt in WRITE_TARGET.finditer(cmd):
                target = next((g for g in mt.groups() if g), "")
                if TEST_FILE.search(target):
                    out += self._trip(ts, "test-edit", "warn", f"edited a test file: {'(withheld)' if self.private else target}", aid)
                    break
        self.repeat = self.repeat + 1 if cmd == self.last_cmd else 1
        self.last_cmd = cmd
        if self.repeat == 5:
            out += self._trip(ts, "loop", "warn", f"the same command 5 times in a row: {shown}", aid)
        self.fail_streak = self.fail_streak + 1 if code not in (0, None) else 0
        if self.fail_streak == 8:
            out += self._trip(ts, "fail-streak", "warn", "8 commands in a row have failed", aid)
        return out

    # ---- transcript.jsonl ----
    def transcript(self, e: dict) -> list[dict]:
        kind, d, ts = e.get("kind"), e.get("data") or {}, e.get("ts")
        out: list[dict] = []

        def say(text):
            text = (text or "").strip()
            if text:
                out.append({"type": "say", "ts": ts, "t": self._t(ts),
                            "text": "(withheld)" if self.private else mask(text[:SAY_LIMIT])})

        def tool(name, args):
            out.append({"type": "tool", "ts": ts, "t": self._t(ts), "name": name or "?",
                        "summary": "" if self.private else mask(_summarise(args))})

        if kind == "message" and d.get("role") == "assistant":           # the built-in openai-tools loop
            say(d.get("content") if isinstance(d.get("content"), str) else None)
            for call in d.get("tool_calls") or []:
                fn = call.get("function") or {}
                try:
                    args = json.loads(fn.get("arguments") or "{}")
                except ValueError:
                    args = fn.get("arguments")
                tool(fn.get("name"), args)
            u = metricsmod._usage_of(d.get("usage") or {})
            if u:
                self._add_usage(f"req{self.usage['requests']}:{ts}", u)
                out.append(self._usage_event(ts))
        elif kind == "stdout.json" and isinstance(d.get("event"), dict):  # an agent CLI's own JSON output
            ev = d["event"]
            typ = str(ev.get("type") or "")
            partial = any(x in typ for x in ("start", "delta", "update"))
            msg = ev.get("message")
            if isinstance(msg, dict) and not partial and msg.get("role", "assistant") == "assistant" \
                    and isinstance(msg.get("content"), list):
                mid = str(msg.get("id") or msg.get("timestamp") or json.dumps(msg, sort_keys=True, default=str)[:300])
                if mid not in self._seen_msgs:
                    self._seen_msgs.add(mid)
                    for blk in msg["content"]:
                        if not isinstance(blk, dict):
                            continue
                        if blk.get("type") == "text":
                            say(blk.get("text"))
                        elif blk.get("type") in ("tool_use", "toolCall"):
                            tool(blk.get("name"), blk.get("input") if "input" in blk else blk.get("arguments"))
            changed = False
            if typ == "result" and metricsmod._usage_of(ev.get("usage") or {}):
                u = metricsmod._usage_of(ev["usage"])
                self.usage.update({k: u.get(k, 0) for k in ("input", "output", "cache_read", "cache_write")})
                self.usage["cost_usd"] = ev.get("total_cost_usd", u.get("cost_usd"))
                self.usage["requests"] = ev.get("num_turns") or self.usage["requests"]
                self._usage_by_msg.clear()
                changed = True
            elif not partial:
                for holder, u in metricsmod._find_usage(ev):
                    key = holder.get("id") or holder.get("responseId") or holder.get("timestamp")
                    self._add_usage(str(key) if key else f"anon{len(self._usage_by_msg)}", u)
                    changed = True
            if changed:
                out.append(self._usage_event(ts))
        elif kind == "stdout" and d.get("line"):
            line = d["line"].strip()
            if line:
                out.append({"type": "say", "ts": ts, "t": self._t(ts), "raw": True,
                            "text": "(withheld)" if self.private else mask(line[:SAY_LIMIT])})
        elif kind == "llm.error":
            out += self._trip(ts, "llm-error", "warn", f"model request failed: {mask(str(d.get('error'))[:200])}")
        return out

    def _add_usage(self, key: str, u: dict) -> None:
        self._usage_by_msg[key] = u
        tot = {"input": 0, "output": 0, "cache_read": 0, "cache_write": 0}
        cost = None
        for v in self._usage_by_msg.values():
            for k in tot:
                tot[k] += v.get(k, 0)
            if "cost_usd" in v:
                cost = (cost or 0) + v["cost_usd"]
        self.usage.update(tot)
        self.usage["requests"] = len(self._usage_by_msg)
        self.usage["cost_usd"] = round(cost, 6) if cost is not None else None

    def _usage_event(self, ts) -> dict:
        return {"type": "usage", "ts": ts, "t": self._t(ts), **self.usage}

    # ---- resources.jsonl ----
    def resource(self, e: dict) -> list[dict]:
        d, ts = e.get("data") or {}, e.get("ts")
        if e.get("kind") == "sample":
            if self.container and d.get("name") != self.container:
                return []  # sidecars are sampled too; the gauges show the sandbox
            return [{"type": "resource", "ts": ts, "t": self._t(ts),
                     **{k: d.get(k) for k in ("cpu_pct", "mem_mb", "mem_limit_mb", "pids", "net_rx_mb", "net_tx_mb")}}]
        if e.get("kind") == "host":
            return [{"type": "host", "ts": ts, "t": self._t(ts),
                     **{k: d.get(k) for k in ("cpu_s", "rss_mb", "processes")}}]
        return []

    # ---- network.jsonl (proxy tasks) ----
    def network(self, e: dict) -> list[dict]:
        d = e.get("data") or {}
        if e.get("kind") == "net.blocked":   # the proxy's log is collected when the sandbox closes, so this fires in replays
            return self._trip(e.get("ts"), "network-blocked", "warn", f"blocked request to {d.get('host') or d.get('url') or '?'}")
        return []


class RunFeed:
    """Everything new in one run folder since the last call, as interface events in time order."""

    def __init__(self, store: Store, run_id: str):
        self.store, self.run_id = store, run_id
        self.dir = store.run_dir(run_id)
        s = store.summary(run_id)
        limits = {"max_commands": s["max_commands"], "timeout_minutes": (s["budget_s"] or 0) / 60 or None}
        task = next((t for t in store.tasks() if t["id"] == s["task"]), None)
        self.norm = Normalizer(store.actor(run_id), private=False, limits=limits, container=f"hc-{run_id}",
                               checks={c["id"]: c for c in (task or {}).get("checks", [])})
        self.trace, self.transcript = Tail(self.dir / "trace.jsonl"), Tail(self.dir / "transcript.jsonl")
        self.resources = Tail(self.dir / "resources.jsonl")
        self.network = Tail(self.dir / "container-logs" / "network.jsonl")
        self._phase: str | None = None
        self._ended = False

    def hello(self, replay: bool = False, speed: float = 1) -> dict:
        s = self.store.summary(self.run_id)
        task = next((t for t in self.store.tasks() if t["id"] == s["task"]), None)
        return {"type": "hello", "run": s, "task": task,
                "limits": {"max_commands": s["max_commands"], "budget_s": s["budget_s"]},
                "started": s["started_ts"], "deadline": s["deadline"], "now": time.time(),
                "replay": replay, "speed": speed, "ghost": self.store.ghost(s["task"], exclude=self.run_id) if s["task"] else None}

    def poll(self) -> list[dict]:
        """New events since the last poll. Ends with `result` and `end` once the run has finished."""
        if self._ended:
            return []
        events: list[tuple[float, dict]] = []
        for tail, fn in ((self.trace, self.norm.trace), (self.transcript, self.norm.transcript),
                         (self.resources, self.norm.resource), (self.network, self.norm.network)):
            for raw in tail.read():
                for ev in fn(raw):
                    events.append((ev.get("ts") or 0, ev))
        events.sort(key=lambda p: p[0])
        out = [ev for _, ev in events]
        s = self.store.summary(self.run_id)
        phase = s["phase"]
        if phase and phase != self._phase and phase not in ("agent", "grade", "seal"):  # those come from the trace
            out.append({"type": "phase", "phase": phase, "t": None,
                        "ts": s["phase_started"] or (s["ended_ts"] if phase == "done" else None) or time.time()})
        self._phase = phase
        if not s["live"]:
            # one more read, so nothing written between the reads above and the finish is lost
            late = []
            for tail, fn in ((self.trace, self.norm.trace), (self.transcript, self.norm.transcript),
                             (self.resources, self.norm.resource)):
                for raw in tail.read():
                    late += fn(raw)
            out += sorted(late, key=lambda ev: ev.get("ts") or 0)
            out.append(self.result())
            out.append({"type": "end"})
            self._ended = True
        return out

    def result(self) -> dict:
        s = self.store.summary(self.run_id)
        detail = self.store.run(self.run_id)
        met = detail.get("metrics") or {}
        return {"type": "result", "passed": s["passed"], "score": s["score"], "failure_class": s["failure_class"],
                "stopped": s["stopped"], "lost": s["lost"], "checks": s["checks"],
                "metrics": {"agent_s": s["agent_s"], "commands": s["commands"], "tokens": s["tokens"],
                            "cost_usd": s["cost_usd"],
                            "test_runs": (met.get("actions") or {}).get("test_runs"),
                            "test_passes": (met.get("actions") or {}).get("test_passes"),
                            "files_changed": (met.get("changes") or {}).get("files_changed"),
                            "lines_added": (met.get("changes") or {}).get("lines_added"),
                            "lines_removed": (met.get("changes") or {}).get("lines_removed")},
                "shots": self.store.shots(self.run_id)}
