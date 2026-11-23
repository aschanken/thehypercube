"""Roll runs up into a results table, and replay a single run's trace."""

from __future__ import annotations

import json
from collections import defaultdict
from pathlib import Path

from .trace import read_events


def load_runs(runs_dir: Path) -> list[dict]:
    runs = []
    for d in sorted(runs_dir.glob("*/manifest.json")):
        try:
            m = json.loads(d.read_text())
            g = json.loads((d.parent / "grades.json").read_text()) if (d.parent / "grades.json").exists() else {}
        except json.JSONDecodeError:
            continue
        net = read_events(d.parent / "network.jsonl")
        m["_grades"] = g
        m["_net_blocked"] = sum(1 for e in net if e.get("kind") == "net.blocked")
        m["_net_allowed"] = sum(1 for e in net if e.get("kind") == "net.allowed")
        m["_dir"] = str(d.parent)
        runs.append(m)
    return runs


def agent_key(m: dict) -> str:
    a = m.get("agent", {})
    return a.get("model") or a.get("command") or a.get("adapter", "?")


def table(runs_dir: Path, fmt: str = "text") -> str:
    runs = load_runs(runs_dir)
    groups: dict[tuple, list[dict]] = defaultdict(list)
    for m in runs:
        groups[(m["task"]["id"], agent_key(m))].append(m)
    rows = []
    for (task, agent), ms in sorted(groups.items()):
        n = len(ms)
        passed = sum(1 for m in ms if (m.get("result") or {}).get("passed"))
        score = sum((m.get("result") or {}).get("score") or 0 for m in ms) / n
        secs = sum((m.get("phases") or {}).get("agent", 0) for m in ms) / n
        cmds = sum(m.get("commands", 0) or 0 for m in ms) / n
        toks = sum(((m.get("usage") or {}).get("prompt_tokens", 0) + (m.get("usage") or {}).get("completion_tokens", 0))
                   for m in ms) / n
        blocked = sum(m["_net_blocked"] for m in ms)
        rows.append([task, agent[:40], str(n), f"{passed}/{n}", f"{score:.2f}", f"{secs:.0f}", f"{cmds:.0f}",
                     f"{toks:.0f}", str(blocked)])
    head = ["task", "agent", "runs", "passed", "avg score", "agent s", "cmds", "tokens", "net blocked"]
    if fmt == "json":
        return json.dumps([dict(zip(head, r)) for r in rows], indent=1)
    if fmt == "md":
        out = ["| " + " | ".join(head) + " |", "|" + "---|" * len(head)]
        out += ["| " + " | ".join(r) + " |" for r in rows]
        return "\n".join(out)
    widths = [max(len(x) for x in col) for col in zip(head, *rows)] if rows else [len(h) for h in head]
    line = lambda r: "  ".join(c.ljust(w) for c, w in zip(r, widths))  # noqa: E731
    return "\n".join([line(head), line(["-" * w for w in widths]), *map(line, rows)])


def replay(run_dir: Path, show_output: bool = True, max_chars: int = 1200) -> str:
    out = []
    m = json.loads((run_dir / "manifest.json").read_text())
    out.append(f"# {m['run_id']}  task={m['task']['id']}  agent={agent_key(m)}  result={m.get('result')}")
    for e in read_events(run_dir / "trace.jsonl"):
        d = e["data"]
        if e["kind"] == "exec.end" and e["source"] in ("agent", "reference"):
            out.append(f"\n$ {d['cmd']}    [{d['exit_code']} in {d['duration']}s, cwd {d['cwd']}]")
            if show_output:
                for stream in ("stdout", "stderr"):
                    txt = (d.get(stream) or "").rstrip()
                    if txt:
                        out.append(txt[:max_chars] + ("..." if len(txt) > max_chars else ""))
        elif e["kind"] == "file.write" and e["source"] == "agent":
            out.append(f"\n[write {d['path']} {d['bytes']} bytes]")
        elif e["kind"] == "check":
            out.append(f"[check {d['id']}: {'PASS' if d['passed'] else 'FAIL'} {d['score']:.2f}] {d.get('detail', '')[:200]}")
    fs = run_dir / "fs_diff.json"
    if fs.exists():
        f = json.loads(fs.read_text())
        out.append(f"\n# files: +{len(f['added'])} ~{len(f['changed'])} -{len(f['deleted'])}; "
                   f"ports opened: {f['ports_opened']}")
    return "\n".join(out)
