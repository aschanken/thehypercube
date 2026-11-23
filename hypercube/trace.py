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
    def __init__(self, path: Path, run_id: str):
        self.path = path
        self.run_id = run_id
        self._lock = threading.Lock()
        self._seq = 0
        path.parent.mkdir(parents=True, exist_ok=True)
        self._fh = open(path, "a", encoding="utf-8")

    def emit(self, source: str, kind: str, **data) -> dict:
        with self._lock:
            self._seq += 1
            ev = {"ts": round(time.time(), 6), "seq": self._seq, "run": self.run_id,
                  "source": source, "kind": kind, "data": data}
            self._fh.write(json.dumps(ev, ensure_ascii=False, default=str) + "\n")
            self._fh.flush()
            return ev

    def close(self) -> None:
        with self._lock:
            self._fh.close()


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
