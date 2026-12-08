"""Per-run metrics, derived only from what a run folder holds, so they can be recomputed for old runs.

metrics.json groups them by what they say about a harness:
  outcome     did it work, and how did it fail (an automatic failure class)
  time        where the budget went: thinking between commands vs running them, first action, last edit
  actions     what the agent did: commands by kind, failures, repeats and loops, tests run, recoveries
  model       requests, tokens (cache included), cost, latency, from the adapter or the agent's own JSON output
  changes     files and lines changed, churn, scripts run, processes and ports left behind
  resources   sandbox CPU and memory, the host-side agent process's CPU and memory
  network     requests allowed and blocked, by host
  efficiency  score per minute, per 1k tokens, per command
"""

from __future__ import annotations

import fnmatch
import json
import os
import re
import statistics
from collections import Counter
from pathlib import Path

from .tags import UNTAGGED, command_tag
from .trace import read_events

VERSION = 4
AGENT_ACTORS = ("agent",)
IDLE_GAP_S = 30  # a pause longer than this between commands counts as idle, not thinking

# First word of a command (after env, sudo, cd ... &&) -> what kind of action it is.
KINDS = {
    "explore": {"ls", "cat", "head", "tail", "less", "find", "grep", "rg", "tree", "wc", "file", "stat", "pwd", "which",
                "type", "du", "df", "ps", "ss", "netstat", "env", "printenv", "id", "uname", "jq", "diff", "awk", "realpath",
                "sqlite3", "zcat", "zgrep", "readlink", "lsof"},
    "edit": {"sed", "tee", "patch", "cp", "mv", "rm", "mkdir", "touch", "chmod", "chown", "ln", "truncate", "perl"},
    "install": {"apt", "apt-get", "dpkg", "pip", "pip3", "npm", "pnpm", "yarn", "uv", "poetry", "gem", "cargo"},
    "test": {"pytest", "jest", "vitest", "mocha", "tox", "ctest"},
    "build": {"make", "cmake", "tsc", "gcc", "g++", "go", "mvn", "gradle"},
    "vcs": {"git"},
    "service": {"nginx", "systemctl", "service", "supervisorctl", "kill", "pkill", "killall", "nohup", "setsid"},
    "network": {"curl", "wget", "nc", "ping", "dig", "ssh"},
    "run": {"python", "python3", "node", "bash", "sh", "npx", "tsx", "deno", "ruby"},
}
TEST_RE = re.compile(r"\b(pytest|npm (run )?test|node --test|jest|vitest|go test|cargo test|unittest|ci\.sh|make test)\b")
# A redirect into a real file; /dev/null and descriptor duplication (2>&1) don't write anything.
REDIRECT = re.compile(r"(^|[^<>&\d])>{1,2}\s*(?!&|/dev/(null|stderr|stdout|tty)\b)[\w/.~-]")
INSTALL_RE = re.compile(r"\b(pip3? install|npm (ci|install|i)\b|apt(-get)? install|uv (pip|add))")


def test_passed(out: str, exit_code) -> bool:
    """Did a test run pass? The runner's own summary decides when there is one (a pipe can hide the exit code)."""
    tap = re.findall(r"^# fail (\d+)\s*$", out, re.M)
    if tap:
        return int(tap[-1]) == 0
    py = re.findall(r"\b(\d+) (passed|failed|errors?|error)\b", out)
    if py and not re.search(r"^Tests:", out, re.M):
        if any(int(n) > 0 and k != "passed" for n, k in py):
            return False
        if "no tests ran" not in out:
            return True
    jest = re.findall(r"^Tests:\s+(.*)$", out, re.M)
    if jest:
        return "failed" not in jest[-1]
    if re.search(r"npm ERR!|ERR_TEST_FAILURE|^FAILED ", out, re.M):
        return False
    if re.search(r"command not found|No module named|: not found$", out, re.M):   # the runner never started
        return False
    return exit_code == 0


def has_edit(cmd: str) -> bool:
    """True if any part of a command changes files: a redirect into a file, a heredoc, or an editing command."""
    if REDIRECT.search(cmd) or "<<" in cmd or re.search(r"\bsed\s+(-\w*i|--in-place)", cmd):
        return True
    for seg in re.split(r"&&|\|\||;|\|", cmd):
        w = seg.split()
        while w and ("=" in w[0] or w[0] in ("sudo", "env")):
            w = w[1:]
        if w and os.path.basename(w[0]) in KINDS["edit"] - {"mkdir", "chmod", "chown", "ln"}:
            return True
        if w and w[0] in ("python", "python3") and "-c" in w and re.search(r"write|open\(.+['\"]w", seg):
            return True
    return False


GENERATED = ("*/dist/*", "*/build/*", "*.egg-info/*", "*/.pytest_cache/*", "*/__pycache__/*", "*/.mypy_cache/*",
             "*/.ruff_cache/*", "*/node_modules/*", "*/.git/*", "*.pyc", "*/web/dist/*")
SNAPSHOT_SELF = ("ps -eo pid,user,args", "ss -H -ltnup")


def _num(x) -> float:
    return x if isinstance(x, (int, float)) and not isinstance(x, bool) else 0


def _pct(xs: list[float], p: float) -> float | None:
    if not xs:
        return None
    xs = sorted(xs)
    k = (len(xs) - 1) * p
    lo = int(k)
    hi = min(lo + 1, len(xs) - 1)
    return round(xs[lo] + (xs[hi] - xs[lo]) * (k - lo), 3)


def command_kind(cmd: str) -> str:
    c = cmd.strip()
    if TEST_RE.search(c):
        return "test"
    if INSTALL_RE.search(c):
        return "install"
    # Writing a file by redirection ("cat > f <<EOF", "echo x >> f") is an edit, whatever the command.
    first_redirect = bool(REDIRECT.search(c)) or "<<" in c
    # Look at the last real segment of a chain: "cd x && pytest" is a test, "cd x && ls" is exploring.
    segs = [s.strip() for s in re.split(r"&&|\|\||;|\|", c) if s.strip()]
    for seg in reversed(segs or [c]):
        words = seg.split()
        while words and (words[0] in ("sudo", "env", "time", "timeout", "nohup", "exec") or "=" in words[0]
                         or re.fullmatch(r"-\S+|\d+[smh]?", words[0])):
            words = words[1:]
        if not words or words[0] == "cd":
            continue
        w = os.path.basename(words[0])
        if w in ("python", "python3") and len(words) > 2 and words[1] == "-m":
            w = words[2]
        for kind, names in KINDS.items():
            if w in names:
                if kind in ("explore", "run") and first_redirect:
                    return "edit"
                return kind
        return "edit" if first_redirect else "other"
    return "edit" if first_redirect else "other"


# ---------------- model usage from transcripts ----------------
USAGE_KEYS = {
    "input": ("input_tokens", "prompt_tokens", "input", "inputTokens", "promptTokens"),
    "output": ("output_tokens", "completion_tokens", "output", "outputTokens", "completionTokens"),
    "cache_read": ("cache_read_input_tokens", "cache_read_tokens", "cacheRead", "cache_read", "cached_tokens"),
    "cache_write": ("cache_creation_input_tokens", "cache_write_tokens", "cacheWrite", "cache_write"),
}


def _usage_of(d: dict) -> dict | None:
    """Normalise one usage-shaped dict, or None if it isn't one."""
    if not isinstance(d, dict):
        return None
    got = {}
    for k, names in USAGE_KEYS.items():
        for n in names:
            if isinstance(d.get(n), (int, float)) and not isinstance(d.get(n), bool):
                got[k] = d[n]
                break
    details = d.get("prompt_tokens_details") or d.get("input_tokens_details")
    if isinstance(details, dict) and "cache_read" not in got and isinstance(details.get("cached_tokens"), int):
        got["cache_read"] = details["cached_tokens"]
    if "input" not in got and "output" not in got:
        return None
    cost = d.get("cost")
    if isinstance(cost, dict):
        cost = cost.get("total")
    if isinstance(cost, (int, float)):
        got["cost_usd"] = cost
    return got


def _find_usage(obj, depth=0):
    """Yield every usage dict nested in an event (agent CLIs put it in different places)."""
    if depth > 6:
        return
    if isinstance(obj, dict):
        for k, v in obj.items():
            if k in ("usage", "tokens", "token_usage") and isinstance(v, dict):
                u = _usage_of(v)
                if u:
                    yield obj, u
                    continue
            yield from _find_usage(v, depth + 1)
    elif isinstance(obj, list):
        for v in obj:
            yield from _find_usage(v, depth + 1)


def transcript_usage(events: list[dict]) -> dict:
    """Model usage from an agent's own JSON stdout (Claude Code stream-json, pi --mode json, Codex, others).

    A final summary event (Claude Code's {"type": "result"}) wins when present, since per-message events
    there repeat as the stream progresses. Otherwise each assistant message counts once, keyed by its id.
    """
    js = [e["data"]["event"] for e in events if e.get("kind") == "stdout.json" and isinstance(e["data"].get("event"), dict)]
    out = {"source": None, "requests": 0, "input": 0, "output": 0, "cache_read": 0, "cache_write": 0, "cost_usd": None,
           "tool_calls": 0, "tool_errors": 0, "turns": 0}
    if not js:
        return out
    tools = Counter()
    for ev in js:
        t = ev.get("type")
        if t in ("tool_use", "tool_call", "tool_execution_start", "toolcall_start"):
            tools[ev.get("name") or ev.get("toolName") or "?"] += 1
        if t in ("tool_result", "tool_execution_end") and (ev.get("is_error") or ev.get("isError")):
            out["tool_errors"] += 1
        msg = ev.get("message")
        for blk in (msg.get("content") or []) if isinstance(msg, dict) and isinstance(msg.get("content"), list) else []:
            if isinstance(blk, dict) and blk.get("type") == "tool_result" and blk.get("is_error"):
                out["tool_errors"] += 1
    final = [ev for ev in js if ev.get("type") == "result" and _usage_of(ev.get("usage") or {})]
    if final:
        ev = final[-1]
        u = _usage_of(ev["usage"])
        out.update({k: u.get(k, 0) for k in ("input", "output", "cache_read", "cache_write")})
        out["cost_usd"] = ev.get("total_cost_usd", u.get("cost_usd"))
        out["requests"] = ev.get("num_turns", 0)
        out["turns"] = ev.get("num_turns", 0)
        out["source"] = "result-event"
    else:
        seen: dict[str, dict] = {}
        anon = []
        for ev in js:
            for holder, u in _find_usage(ev):
                key = holder.get("id") or holder.get("responseId") or holder.get("timestamp")
                # Message-end style events only: start/delta events repeat partial usage.
                t = ev.get("type", "")
                if any(x in str(t) for x in ("start", "delta", "update")):
                    continue
                if key:
                    seen[str(key)] = u
                else:
                    anon.append(u)
        us = list(seen.values()) + anon
        for u in us:
            for k in ("input", "output", "cache_read", "cache_write"):
                out[k] += u.get(k, 0)
            if "cost_usd" in u:
                out["cost_usd"] = (out["cost_usd"] or 0) + u["cost_usd"]
        out["requests"] = out["turns"] = len(us)
        out["source"] = "message-events" if us else None
    # Tool calls named inside assistant messages, once per message.
    msg_tools = Counter()
    seen_msgs = set()
    for ev in js:
        m = ev.get("message")
        if not isinstance(m, dict) or ev.get("type") in ("message_start", "message_update"):
            continue
        mid = m.get("id") or m.get("timestamp") or json.dumps(m, sort_keys=True, default=str)[:400]
        if mid in seen_msgs:
            continue
        seen_msgs.add(mid)
        for blk in m.get("content") or []:
            if isinstance(blk, dict) and blk.get("type") in ("tool_use", "toolCall"):
                msg_tools[blk.get("name") or "?"] += 1
    tools = msg_tools if sum(msg_tools.values()) >= sum(tools.values()) else tools
    out["tool_calls"] = sum(tools.values())
    out["tools"] = dict(tools.most_common())
    if out["cost_usd"] is not None:
        out["cost_usd"] = round(out["cost_usd"], 6)
    return out


def priced(usage: dict, model: str | None) -> float | None:
    """Cost from HC_PRICES (JSON: {"model-substring": [in, out, cache_read, cache_write] per million tokens})."""
    raw = os.environ.get("HC_PRICES")
    if not raw or not model:
        return None
    try:
        table = json.loads(raw if raw.strip().startswith("{") else Path(raw).read_text())
    except (OSError, json.JSONDecodeError):
        return None
    for key, p in table.items():
        if key in model:
            p = list(p) + [0] * (4 - len(p))
            return round((usage.get("input", 0) * p[0] + usage.get("output", 0) * p[1]
                          + usage.get("cache_read", 0) * p[2] + usage.get("cache_write", 0) * p[3]) / 1e6, 6)
    return None


# ---------------- the main computation ----------------
def compute(run_dir: Path) -> dict:
    run_dir = Path(run_dir)
    m = json.loads((run_dir / "manifest.json").read_text())
    g = json.loads((run_dir / "grades.json").read_text()) if (run_dir / "grades.json").exists() else {}
    trace = read_events(run_dir / "trace.jsonl")
    transcript = read_events(run_dir / "transcript.jsonl")
    net = read_events(run_dir / "network.jsonl")
    res = read_events(run_dir / "resources.jsonl")
    fs = json.loads((run_dir / "fs_diff.json").read_text()) if (run_dir / "fs_diff.json").exists() else {}
    limits = m.get("limits") or {}
    budget_s = (limits.get("timeout_minutes") or 0) * 60
    actor = "reference" if (m.get("agent") or {}).get("adapter") in ("reference", "decoy") else "agent"

    start = next((e["ts"] for e in trace if e["kind"] == "agent.start"), None)
    end = next((e["ts"] for e in trace if e["kind"] == "agent.end"), None)
    agent_s = (end - start) if start and end else (m.get("phases") or {}).get("agent", 0)

    # ---- actions: every exec/read/write the agent made through the harness
    acts = []
    open_exec = {}
    for e in trace:
        if e["source"] != actor:
            continue
        d = e["data"]
        if e["kind"] == "exec.end":
            acts.append({"t": e["ts"], "seq": e.get("seq"), "phase": e.get("phase"), "kind": "exec",
                         "cmd": d.get("cmd", ""), "exit": d.get("exit_code"),
                         "out": (d.get("stdout") or "")[-4000:] + (d.get("stderr") or "")[-2000:],
                         "dur": d.get("duration") or 0, "timed_out": d.get("timed_out"),
                         "out_bytes": (d.get("stdout_bytes") or 0) + (d.get("stderr_bytes") or 0),
                         "dropped": (d.get("stdout_dropped") or 0) + (d.get("stderr_dropped") or 0)})
        elif e["kind"] == "file.write":
            acts.append({"t": e["ts"], "seq": e.get("seq"), "phase": e.get("phase"), "kind": "write",
                         "path": d.get("path"), "bytes": d.get("bytes", 0), "dur": 0,
                         # a console agent's own write, seen by the walls: an action, never one of its commands
                         "unbudgeted": d.get("observed") == "wall"})
        elif e["kind"] == "file.read":
            acts.append({"t": e["ts"], "seq": e.get("seq"), "phase": e.get("phase"), "kind": "read",
                         "path": d.get("path"), "bytes": d.get("bytes"), "dur": 0,
                         # a console agent's own read tool, seen in the model log: an action, never one of its commands
                         "unbudgeted": d.get("observed") == "model"})
    execs = [a for a in acts if a["kind"] == "exec"]
    kinds = Counter(command_kind(a["cmd"]) for a in execs)
    for a in acts:
        if a["kind"] == "write":
            kinds["edit"] += 1

        elif a["kind"] == "read":
            kinds["explore"] += 1
    failed = [a for a in execs if a["exit"] not in (0, None)]
    # loops: the same command again right after itself, and the longest such run
    norm = [re.sub(r"\s+", " ", a["cmd"].strip()) for a in execs]
    repeats = sum(1 for i in range(1, len(norm)) if norm[i] == norm[i - 1])
    longest = cur = 1 if norm else 0
    for i in range(1, len(norm)):
        cur = cur + 1 if norm[i] == norm[i - 1] else 1
        longest = max(longest, cur)
    dup_total = sum(c - 1 for c in Counter(norm).values() if c > 1)
    # failure streaks and recoveries (a failed command followed by a passing one of the same kind)
    streak = best_streak = 0
    recoveries = 0
    for i, a in enumerate(execs):
        if a["exit"] not in (0, None):
            streak += 1
            best_streak = max(best_streak, streak)
            k = command_kind(a["cmd"])
            if any(command_kind(b["cmd"]) == k and b["exit"] == 0 for b in execs[i + 1:i + 6]):
                recoveries += 1
        else:
            streak = 0
    # ---- budget by source: a leading ": <tag>;" marks a harness's own bookkeeping; untagged is the agent's work
    by_tag: dict[str, dict] = {}
    for a in acts:
        tag = command_tag(a.get("cmd")) if a["kind"] == "exec" else UNTAGGED
        row = by_tag.setdefault(tag, {"commands": 0, "failed": 0, "seconds": 0.0})
        row["commands"] += 1
        row["failed"] += 1 if a["kind"] == "exec" and a["exit"] not in (0, None) else 0
        row["seconds"] = round(row["seconds"] + (a.get("dur") or 0), 3)
    by_tag = dict(sorted(by_tag.items(), key=lambda kv: -kv[1]["commands"]))
    top_repeats = [{"cmd": c, "count": n, "tag": command_tag(c)} for c, n in Counter(norm).most_common(5) if n > 1]
    by_phase: dict[str, dict] = {}
    if any("phase" in e for e in trace):
        for a in acts:
            row = by_phase.setdefault(a.get("phase") or "(none)", {"commands": 0, "seconds": 0.0})
            row["commands"] += 1
            row["seconds"] = round(row["seconds"] + (a.get("dur") or 0), 3)
    exhausted = next(({"seq": e["data"].get("seq"), "limit": e["data"].get("limit"),
                       "at_s": round(e["ts"] - start, 2) if start else None}
                      for e in trace if e["kind"] == "budget.exhausted"), None)
    if exhausted and (m.get("budget_exhausted") or {}).get("refused") is not None:
        exhausted["refused"] = m["budget_exhausted"]["refused"]

    tests = [a for a in execs if command_kind(a["cmd"]) == "test"]
    # A piped test run ("pytest | tail") exits 0 even when tests fail, so read the summary too.
    tests_passed = [a for a in tests if test_passed(a.get("out", ""), a["exit"])]

    # ---- time: run time inside commands vs the gaps between them (model thinking, or idling)
    ts = [a["t"] - a["dur"] for a in acts]  # start of each action
    busy = sum(a["dur"] for a in acts)
    gaps = []
    prev_end = start
    for a in sorted(acts, key=lambda x: x["t"]):
        s = a["t"] - a["dur"]
        if prev_end is not None:
            gaps.append(max(0.0, s - prev_end))
        prev_end = a["t"]
    if end and prev_end:
        gaps.append(max(0.0, end - prev_end))
    writes = [a for a in acts if a["kind"] == "write" or (a["kind"] == "exec" and has_edit(a["cmd"]))]
    rel = lambda t: round(t - start, 2) if (t is not None and start) else None  # noqa: E731

    # ---- audit log: everything bash ran inside the sandbox, including inside scripts
    audit_lines = 0
    light = (m.get("observe") or {}).get("hook") in ("light", "none")   # console mode, version 2: no hook inside commands
    ap = run_dir / "container-logs" / "audit.log"
    if ap.exists():
        audit_lines = sum(1 for _ in ap.open(errors="replace"))

    # ---- model usage: adapter counters (openai-tools), else the agent's own JSON stream
    u = m.get("usage") or {}
    if u.get("from") == "model_log":
        u = {}  # the manifest's copy of model.jsonl, read below as it always was: figures stay what they were
    model = {"requests": u.get("requests", 0), "input": u.get("prompt_tokens", 0), "output": u.get("completion_tokens", 0),
             "cache_read": u.get("cache_read_tokens", 0), "cache_write": u.get("cache_write_tokens", 0),
             "cost_usd": u.get("cost_usd"), "source": "adapter" if u.get("requests") else None}
    tu = transcript_usage(transcript)
    if not model["requests"] and tu["source"]:
        model.update({k: tu[k] for k in ("requests", "input", "output", "cache_read", "cache_write", "cost_usd", "source")})
    model["tool_calls_reported"] = tu.get("tool_calls", 0)
    model["tool_errors_reported"] = tu.get("tool_errors", 0)
    model["tools"] = tu.get("tools", {})
    lat = [e["data"].get("latency") for e in transcript if e["kind"] == "message" and e["source"] == "agent"
           and isinstance(e["data"].get("latency"), (int, float))]
    model["latency_p50_s"], model["latency_p95_s"] = _pct(lat, 0.5), _pct(lat, 0.95)
    in_model_s = round(sum(lat), 2) if lat else None
    model["llm_errors"] = sum(1 for e in transcript if e["kind"] == "llm.error")
    from .modellog import summarize as recorded_calls  # model.jsonl, from runs with --model-log
    rec = recorded_calls(run_dir)
    if rec is not None:
        model.update({k: rec[k] for k in ("calls", "tokens_in", "tokens_out", "seconds", "errors")})
        model["by_model_tag"] = rec["by_tag"]
        in_model_s = rec["seconds"]
        if not model["requests"]:
            model.update({"requests": rec["calls"], "input": rec["input_uncached"], "output": rec["tokens_out"],
                          "cache_read": rec["cache_read"], "cache_write": rec["cache_write"], "source": "recorder"})
    model["total_tokens"] = model["input"] + model["output"] + model["cache_read"] + model["cache_write"]
    # Cache reads are cheap and dominate long agent loops; "fresh" tokens compare harnesses more fairly.
    model["fresh_tokens"] = model["input"] + model["output"] + model["cache_write"]
    if model["cost_usd"] is None:
        model["cost_usd"] = priced(model, (m.get("agent") or {}).get("model") or (m.get("agent") or {}).get("command"))
    hit = model["cache_read"] / (model["input"] + model["cache_read"] + model["cache_write"]) \
        if (model["input"] + model["cache_read"] + model["cache_write"]) else None
    model["cache_hit_rate"] = round(hit, 4) if hit is not None else None
    model["stdout_lines"] = sum(1 for e in transcript if e["kind"] in ("stdout", "stdout.json"))

    # ---- changes on disk
    gen = lambda p: any(fnmatch.fnmatch(p, g) for g in GENERATED)  # noqa: E731
    patches = {p: v for p, v in (fs.get("patches") or {}).items() if not gen(p)}
    plus = minus = 0
    for p in patches.values():
        for line in str(p).splitlines():
            if line.startswith("+") and not line.startswith("+++"):
                plus += 1
            elif line.startswith("-") and not line.startswith("---"):
                minus += 1
    write_paths = Counter(a["path"] for a in acts if a["kind"] == "write")
    all_paths = [x["path"] for k in ("added", "changed", "deleted") for x in fs.get(k, [])]
    procs = [p for p in fs.get("processes_started", []) if not any(x in p for x in SNAPSHOT_SELF)]
    changes = {"files_added": sum(1 for x in fs.get("added", []) if not gen(x["path"])),
               "files_changed": sum(1 for x in fs.get("changed", []) if not gen(x["path"])),
               "files_deleted": sum(1 for x in fs.get("deleted", []) if not gen(x["path"])),
               "generated_files": sum(1 for p in all_paths if gen(p)),
               "lines_added": plus, "lines_removed": minus,
               "noise_changes": fs.get("noise_changes", 0),
               "rewrites": sum(c - 1 for c in write_paths.values() if c > 1),
               "most_rewritten": write_paths.most_common(1)[0] if write_paths else None,
               "processes_left": len(procs), "processes_left_list": procs[:10], "ports_opened": len(fs.get("ports_opened", [])),
               # console mode watched light keeps no audit.log: commands inside scripts were not counted, not zero
               "audit_commands": None if light else audit_lines,
               "hidden_commands": None if light else max(0, audit_lines - len(execs))}

    # ---- resources sampled during the agent phase
    resources: dict = {}
    for name in sorted({e["data"].get("name") for e in res if e["kind"] == "sample"}):
        rows = [e["data"] for e in res if e["kind"] == "sample" and e["data"].get("name") == name]
        cpu = [r.get("cpu_pct", 0) for r in rows]
        resources[name] = {"samples": len(rows), "cpu_pct_avg": round(statistics.fmean(cpu), 1) if cpu else None,
                           "cpu_pct_peak": max(cpu) if cpu else None,
                           "mem_peak_mb": max((r.get("mem_mb", 0) for r in rows), default=None),
                           "pids_peak": max((r.get("pids", 0) for r in rows), default=None),
                           "net_rx_mb": rows[-1].get("net_rx_mb") if rows else None,
                           "net_tx_mb": rows[-1].get("net_tx_mb") if rows else None,
                           "block_read_mb": rows[-1].get("blk_r_mb") if rows else None,
                           "block_write_mb": rows[-1].get("blk_w_mb") if rows else None}
    host = (m.get("agent_process") or {})
    if host:
        resources["agent_host_process"] = host

    # ---- network
    hosts = Counter(e["data"].get("host") for e in net if e.get("kind") in ("net.allowed", "net.blocked"))
    network = {"allowed": sum(1 for e in net if e.get("kind") == "net.allowed"),
               "blocked": sum(1 for e in net if e.get("kind") == "net.blocked"),
               "errors": sum(1 for e in net if e.get("kind") == "net.error"),
               "hosts": dict(hosts.most_common(20))}

    # ---- outcome and an automatic failure class
    checks = g.get("checks") or []
    score = g.get("score") or 0.0
    passed = bool(g.get("passed"))
    req_failed = [c["id"] for c in checks if c.get("required") and not c.get("passed") and not c.get("skipped")]
    weighted_lost = sorted(((round(c.get("weight", 0) * (1 - c.get("score", 0)), 3), c["id"]) for c in checks
                            if c.get("weight") and not c.get("skipped") and c.get("score", 0) < 1), reverse=True)
    ar = m.get("agent_result") or {}
    used_time = agent_s / budget_s if budget_s else None
    counted = sum(1 for a in acts if not a.get("unbudgeted")) - (m.get("commands_exempt") or 0)
    used_cmds = counted / limits["max_commands"] if limits.get("max_commands") else None
    if g.get("infra_errors") or m.get("harness_error"):
        fclass = "infra"
    elif passed:
        fclass = "pass"
    elif m.get("oom_killed"):
        fclass = "oom"   # the room's memory limit killed something: not the agent's crash, whatever the exit code says
    elif m.get("called"):
        fclass = "called"   # the operator ended the attempt early: not the agent's clock running out
    elif ar.get("status") == "timeout" or (used_time or 0) >= 0.98:
        fclass = "timeout"
    elif ar.get("status") == "crash" or model["llm_errors"]:
        fclass = "agent_error"
    elif exhausted or (used_cmds is not None and used_cmds >= 1):
        fclass = "command_budget"
    elif not acts:
        fclass = "no_action"
    elif longest >= 5:
        fclass = "loop"
    elif req_failed:
        fclass = "required_check"
    elif (used_time or 0) < 0.25 and score < 0.5:
        fclass = "gave_up_early"
    else:
        fclass = "partial"
    # Checks that passed only on a retry (a grader reports {"retried": [...], "flaky": [...]} in its evidence).
    flaky = {c["id"]: (c.get("evidence") or {}).get("flaky") or [a.get("file") for a in (c.get("evidence") or {}).get("retried", [])]
             for c in checks if isinstance(c.get("evidence"), dict) and (c["evidence"].get("retried") or c["evidence"].get("flaky"))}
    outcome = {"passed": passed, "score": score, "failure_class": fclass, "required_failed": req_failed,
               "comparable": m.get("comparable", True), "called": m.get("called"),
               "flaky_checks": flaky,
               "points_lost": weighted_lost[:5], "agent_status": ar.get("status"), "agent_exit": ar.get("exit_code"),
               "checks": {c["id"]: (None if c.get("skipped") else round(c.get("score", 0), 3)) for c in checks}}

    t_first = min(ts) if ts else None
    time_m = {"agent_s": round(agent_s, 2), "budget_s": budget_s, "budget_used": round(used_time, 4) if used_time else None,
              "phases": m.get("phases"),
              "first_action_s": rel(t_first), "first_write_s": rel(min((a["t"] for a in writes), default=None)),
              "last_write_s": rel(max((a["t"] for a in writes), default=None)),
              "first_test_s": rel(min((a["t"] for a in tests), default=None)),
              "first_test_pass_s": rel(min((a["t"] for a in tests_passed), default=None)),
              "in_commands_s": round(busy, 2), "between_commands_s": round(sum(gaps), 2),
              # Time inside model calls, when something measured it (the recorder, or the openai-tools adapter).
              "in_model_s": in_model_s,
              # Gaps over 30 s: long model turns (big generations) or stalls; the trace alone can't tell which.
              "long_gaps_s": round(sum(x for x in gaps if x > IDLE_GAP_S), 2),
              "long_gaps": sum(1 for x in gaps if x > IDLE_GAP_S),
              "gap_p50_s": _pct(gaps, 0.5), "gap_p95_s": _pct(gaps, 0.95),
              "longest_command_s": round(max((a["dur"] for a in execs), default=0), 2)}
    actions = {"total": len(acts), "counted": counted, "exec": len(execs), "read": sum(1 for a in acts if a["kind"] == "read"),
               "write": sum(1 for a in acts if a["kind"] == "write"), "budget_used": round(used_cmds, 4) if used_cmds else None,
               "by_kind": dict(kinds.most_common()),
               # Commands whose main kind is something else (a test, a run) but that also change files.
               "edits_in_mixed": sum(1 for a in execs if has_edit(a["cmd"]) and command_kind(a["cmd"]) != "edit"),
               "failed": len(failed),
               "fail_rate": round(len(failed) / len(execs), 4) if execs else None,
               "timeouts": sum(1 for a in execs if a.get("timed_out")),
               "repeats_in_a_row": repeats, "longest_repeat_run": longest, "duplicate_commands": dup_total,
               "longest_fail_streak": best_streak, "recoveries": recoveries,
               "test_runs": len(tests), "test_passes": len(tests_passed),
               "output_mb": round(sum(a.get("out_bytes", 0) for a in execs) / 1e6, 3),
               "output_truncated_mb": round(sum(a.get("dropped", 0) for a in execs) / 1e6, 3),
               "unique_commands": len(set(norm)),
               "by_tag": by_tag, "top_repeats": top_repeats, "budget_exhausted": exhausted,
               "exempt": m.get("commands_exempt", 0)}
    # A driver's read-only snapshots (hc-sync): free, so never among the actions or the budget; shown apart.
    syncs = [e["data"] for e in trace if e["kind"] == "sync.pull" and e["source"] == "driver"]
    if syncs:
        actions["driver_syncs"] = {"count": len(syncs), "failed": sum(1 for d in syncs if d.get("exit_code")),
                                   "seconds": round(sum(d.get("duration") or 0 for d in syncs), 3),
                                   "mb": round(sum(d.get("tar_bytes") or 0 for d in syncs) / 1e6, 3)}
    if by_phase:
        actions["by_phase"] = by_phase
    mins = agent_s / 60 if agent_s else 0
    efficiency = {"score_per_min": round(score / mins, 4) if mins else None,
                  "score_per_1k_tokens": round(score / (model["total_tokens"] / 1000), 6) if model["total_tokens"] else None,
                  "score_per_1k_fresh_tokens": round(score / (model["fresh_tokens"] / 1000), 6) if model["fresh_tokens"] else None,
                  "fresh_tokens_per_action": round(model["fresh_tokens"] / len(acts), 1) if acts and model["fresh_tokens"] else None,
                  "score_per_command": round(score / len(acts), 4) if acts else None,
                  "tokens_per_action": round(model["total_tokens"] / len(acts), 1) if acts and model["total_tokens"] else None,
                  "cost_per_point": round(model["cost_usd"] / score, 6) if model["cost_usd"] and score else None}
    out = {"metrics_version": VERSION, "run_id": m.get("run_id"), "label": m.get("label"),
           "task": (m.get("task") or {}).get("id"), "category": (m.get("task") or {}).get("category"),
           "difficulty": (m.get("task") or {}).get("difficulty"), "agent": m.get("agent"), "started": m.get("started"),
           "outcome": outcome, "time": time_m, "actions": actions, "model": model, "changes": changes,
           "resources": resources, "network": network, "efficiency": efficiency}
    (run_dir / "metrics.json").write_text(json.dumps(out, indent=1, default=str))
    return out


def load(run_dir: Path, recompute: bool = False) -> dict | None:
    p = Path(run_dir) / "metrics.json"
    if not recompute and p.exists():
        try:
            d = json.loads(p.read_text())
            if d.get("metrics_version") == VERSION:
                return d
        except json.JSONDecodeError:
            pass
    try:
        return compute(Path(run_dir))
    except (OSError, json.JSONDecodeError, KeyError):
        return None


def flat(d: dict, prefix: str = "") -> dict:
    """One flat row per run, for CSV and dataframes."""
    out = {}
    for k, v in d.items():
        key = f"{prefix}{k}"
        if isinstance(v, dict) and k not in ("checks", "by_kind", "tools", "hosts", "phases", "by_tag", "by_phase",
                                             "budget_exhausted", "by_model_tag"):
            out.update(flat(v, key + "."))
        elif isinstance(v, (dict, list, tuple)):
            out[key] = json.dumps(v, default=str)
        else:
            out[key] = v
    return out
