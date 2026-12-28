"""Append-only event log shared by every capture layer.

Every line in trace.jsonl / transcript.jsonl / network.jsonl has the same envelope:
  {"ts": <unix seconds>, "seq": <int>, "run": <run id>, "source": ..., "kind": ..., "data": {...}}
"""

from __future__ import annotations

import json
import threading
import time
from pathlib import Path


class EventLog:
    """`phase`, when given, is a callable returning the agent's current phase label; every event then carries it
    as a top-level "phase" key (see Phases). `listeners` are called with each event after it is written."""

    def __init__(self, path: Path, run_id: str, phase=None):
        self.path = path
        self.run_id = run_id
        self.phase = phase
        self.listeners: list = []
        self._lock = threading.Lock()
        self._seq = 0
        path.parent.mkdir(parents=True, exist_ok=True)
        self._fh = open(path, "a", encoding="utf-8")

    def emit(self, source: str, kind: str, _at: float | None = None, **data) -> dict:
        """`_at` stamps the event with the time it happened when that is known and is not now (a command the
        room's own log reported a moment later). `seq` stays the order events were written in."""
        with self._lock:
            self._seq += 1
            ev = {"ts": round(time.time() if _at is None else _at, 6), "seq": self._seq, "run": self.run_id,
                  "source": source, "kind": kind, "data": data}
            if self.phase is not None:
                ev["phase"] = self.phase()
            self._fh.write(json.dumps(ev, ensure_ascii=False, default=str) + "\n")
            self._fh.flush()
        for fn in self.listeners:
            try:
                fn(ev)
            except Exception:  # a listener must never cost a run its log
                pass
        return ev

    def close(self) -> None:
        with self._lock:
            self._fh.close()


class Phases:
    """The agent's current phase: the text of its most recent status event on stdout (one JSON object per line,
    e.g. {"type": "busy", "text": "chunk 3/4: review"}). Listens to the transcript; the trace asks it."""

    DEFAULT_TYPES = ("busy", "status")

    def __init__(self, types=None):
        self.types = set(types or self.DEFAULT_TYPES)
        self.current: str | None = None

    def __call__(self) -> str | None:
        return self.current

    def listen(self, ev: dict) -> None:
        if ev.get("kind") != "stdout.json":
            return
        e = (ev.get("data") or {}).get("event")
        if isinstance(e, dict) and e.get("type") in self.types:
            text = next((e[k] for k in ("text", "message", "status", "phase", "label") if isinstance(e.get(k), str)), None)
            if text is not None:
                self.current = text[:200]


def read_events(path: Path) -> list[dict]:
    if not path.exists():
        return []
    out = []
    for line in path.read_text(encoding="utf-8", errors="replace").splitlines():
        line = line.strip()
        if line:
            try:
                out.append(json.loads(line))
            except json.JSONDecodeError:
                continue
    return out


def clip(b: bytes, limit: int) -> tuple[str, int]:
    """Decode output for the trace, keeping at most `limit` bytes. Returns (text, bytes_dropped)."""
    if len(b) <= limit:
        return b.decode("utf-8", errors="replace"), 0
    head = b[: limit // 2]
    tail = b[-limit // 2:]
    dropped = len(b) - len(head) - len(tail)
    return (head.decode("utf-8", errors="replace") + f"\n...[{dropped} bytes dropped]...\n"
            + tail.decode("utf-8", errors="replace")), dropped
