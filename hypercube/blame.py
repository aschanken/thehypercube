"""Which agent command last touched the files a check reads.

Exact when the run kept checkpoints (they record the paths each command changed); otherwise a guess from the
trace: the agent's last file write to a matching path, or its last editing command that names one."""

from __future__ import annotations

import fnmatch
import json
from pathlib import Path

from .metrics import has_edit
from .trace import read_events


def matches(path: str, pattern: str) -> bool:
    """A glob match, where a plain directory also covers everything under it (/workspace/inv/.git)."""
    p = pattern.rstrip("/")
    return fnmatch.fnmatch(path, pattern) or path == p or path.startswith(p + "/")


def _cmd_of(trace: list[dict], seq: int | None) -> dict:
    for e in trace:
        if e.get("seq") == seq:
            d = e.get("data") or {}
            return {"cmd": d.get("cmd") or (f"[write {d.get('path')}]" if e["kind"] == "file.write" else None),
                    "phase": e.get("phase"), "ts": e.get("ts")}
    return {}


def last_touch(run_dir: Path, reads: list[str], trace: list[dict] | None = None,
               before_seq: int | None = None) -> dict | None:
    """The last agent command (at or before `before_seq`) that changed a path matching `reads`."""
    if not reads:
        return None
    run_dir = Path(run_dir)
    trace = trace if trace is not None else read_events(run_dir / "trace.jsonl")
    index = run_dir / "checkpoints" / "index.jsonl"
    if index.exists():
        hit = None
        for line in index.read_text().splitlines():
            try:
                cp = json.loads(line)
            except json.JSONDecodeError:
                continue
            if cp.get("seq") is None or (before_seq is not None and cp["seq"] > before_seq):
                continue
            paths = [*cp.get("changed", []), *cp.get("deleted", [])]
            got = [p for p in paths if any(matches(p, r) for r in reads)]
            if got:
                hit = {"seq": cp["seq"], "paths": got[:10], "how": "checkpoints"}
        return {**hit, **_cmd_of(trace, hit["seq"])} if hit else None
    hit = None
    for e in trace:
        if e.get("source") != "agent" or (before_seq is not None and e.get("seq", 0) > before_seq):
            continue
        d = e.get("data") or {}
        if e["kind"] == "file.write" and any(matches(d.get("path") or "", r) for r in reads):
            hit = {"seq": e["seq"], "paths": [d.get("path")], "how": "guess: a file write"}
        elif e["kind"] == "exec.end" and has_edit(d.get("cmd", "")):
            names = [r.rstrip("/*") for r in reads]
            if any(n and (n in d["cmd"] or Path(n).name in d["cmd"].split()) for n in names):
                hit = {"seq": e["seq"], "paths": [], "how": "guess: an editing command naming the path"}
    return {**hit, **_cmd_of(trace, hit["seq"])} if hit else None
