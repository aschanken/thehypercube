"""An eval report as one HTML page: results per task, agents side by side, and a drill-down for every run.

    hypercube report --html report.html --label pi-haiku --baselines

This module only shapes metrics into a report spec; the page itself is hypercube/reportkit (see
docs/report-template.md), which other kinds of report can use too.
"""

from __future__ import annotations

import json
import os
import re
import statistics
from collections import Counter, defaultdict
from datetime import datetime, timezone
from pathlib import Path

from . import metrics as metricsmod
from . import modellog
from . import reportkit
from . import report as reportmod
from .report import short_agent, who
from .tags import UNTAGGED, command_tag
from .trace import read_events

KIND_ORDER = ["explore", "edit", "edit_in_mixed", "run", "test", "install", "build", "vcs", "service", "network", "other"]
KIND_NAMES = {"edit_in_mixed": "edit (inside a mixed command)"}
TOKEN_PARTS = ["output", "input", "cache write", "cache read"]
FAILURE_WORDS = {
    "timeout": "ran out of time", "called": "time was called by the operator", "agent_error": "the agent crashed", "command_budget": "used up its command budget",
    "no_action": "did nothing", "loop": "got stuck repeating a command", "required_check": "failed a required check",
    "gave_up_early": "stopped early", "partial": "scored below the pass mark", "infra": "the harness had a problem",
    "oom": "ran out of memory",
}
BASELINES = ("reference", "noop", "decoy")
MAX_SHOT_BYTES = 600_000  # a screenshot bigger than this is left out rather than bloating the page


def _g(d: dict, *path, default=None):
    for p in path:
        d = (d or {}).get(p) if isinstance(d, dict) else None
    return default if d is None else d


def _med(xs):
    xs = [x for x in xs if isinstance(x, (int, float))]
    return statistics.median(xs) if xs else None


def _fresh(m: dict) -> int | None:
    md = m.get("model") or {}
    if not md.get("requests"):
        return None
    return md.get("fresh_tokens", (md.get("input") or 0) + (md.get("output") or 0) + (md.get("cache_write") or 0))


def _clip(s: str, n: int) -> str:
    s = s or ""
    return s if len(s) <= n else s[: n // 2].rstrip() + f"\n… {len(s) - n} characters cut …\n" + s[-n // 2:].lstrip()


def _key(run_id: str) -> str:
    return "".join(c if c.isalnum() or c == "-" else "-" for c in run_id)


def _is_baseline(m: dict) -> bool:
    return _g(m, "agent", "adapter") in BASELINES


WITHHELD = "(withheld: this task's sandbox holds private source; see the run folder)"


def _private(m: dict) -> bool:
    """A task can mark its sandbox as private (`report: {private_output: true}` in task.yaml), for sandboxes
    that hold someone's own code. The report then keeps each action's kind, timing and exit code, and drops the
    command (an edit can carry quoted source), what it printed, and the grader's details.
    The policy saved with the run wins; without one the task is looked up, and if that fails the run is treated
    as private, so a missing checkout never publishes what it should not."""
    mf = Path(m.get("_dir") or ".") / "manifest.json"
    try:
        saved = json.loads(mf.read_text()).get("report")
        if isinstance(saved, dict):
            return bool(saved.get("private_output"))
    except (OSError, ValueError):
        pass
    try:
        from .task import load
        return bool((load(m["task"]).spec.get("report") or {}).get("private_output"))
    except Exception:
        return True


def _steps(run_dir: Path, actor: str, private: bool = False) -> list[dict]:
    """The agent's actions in order, from the trace: what ran, when, how it ended."""
    events = read_events(run_dir / "trace.jsonl")
    start = next((e["ts"] for e in events if e["kind"] == "agent.start"), None)
    told = modellog.command_outputs(run_dir, events, actor)   # what a console agent's shell tool got back
    out = []
    for e in events:
        if e.get("source") != actor:
            continue
        d, t = e.get("data") or {}, (round(e["ts"] - start, 2) if start else None)
        if e["kind"] == "exec.end":
            cmd = d.get("cmd", "")
            text = "\n".join(x.rstrip() for x in (d.get("stdout"), d.get("stderr")) if x and x.strip()) or \
                (told.get(e["seq"]) or "").rstrip()
            out.append({"t": max(0, round(t - (d.get("duration") or 0), 2)) if t is not None else None,
                        "kind": metricsmod.command_kind(cmd), "cmd": f"{metricsmod.command_kind(cmd)} command (withheld)" if private else _clip(cmd, 1400),
                        "exit": d.get("exit_code"), "dur": d.get("duration"), "out": WITHHELD if private and text else _clip(text, 1600)})
            if command_tag(cmd) != UNTAGGED:
                out[-1]["tag"] = command_tag(cmd)   # the harness's own bookkeeping, marked `: tag;`
        elif e["kind"] == "file.write":
            out.append({"t": t, "kind": "edit", "cmd": "write (withheld)" if private else f"write {d.get('path')}", "exit": 0, "dur": None,
                        "out": f"{d.get('bytes', 0):,} bytes written"})
        elif e["kind"] == "file.read":
            out.append({"t": t, "kind": "explore", "cmd": "read (withheld)" if private else f"read {d.get('path')}", "exit": 0, "dur": None, "out": ""})
        else:
            continue
        if e.get("phase"):   # only runs made with --phases carry it
            out[-1]["phase"] = e["phase"]
    return sorted(out, key=lambda s: (s["t"] is None, s["t"] or 0))


def _phase_bands(run_dir: Path) -> list[dict]:
    """The stretches of the run each phase label covered, from the `phase` key on trace events (--phases)."""
    events = read_events(run_dir / "trace.jsonl")
    start = next((e["ts"] for e in events if e["kind"] == "agent.start"), None)
    if start is None:
        return []
    stop = next((e["ts"] for e in events if e["kind"] == "agent.end"), None)
    bands, cur = [], None
    for e in events:
        if e["ts"] < start or (stop is not None and e["ts"] > stop):
            continue
        ph = e.get("phase") or None
        if ph != (cur or {}).get("label"):
            if cur:
                cur["t1"] = round(e["ts"] - start, 2)
            cur = {"t0": round(e["ts"] - start, 2), "label": ph} if ph else None
            if cur:
                bands.append(cur)
        last = e["ts"]
    if cur:
        cur["t1"] = round((stop if stop is not None else last) - start, 2)
    return bands


def _val(v, n: int = 700) -> str:
    """What a grader expected or saw, as text."""
    if not isinstance(v, str):
        v = json.dumps(v, default=str)
    return _clip(v, n)


def _line(s, n: int = 300) -> str:
    s = " ".join(str(s if s is not None else "").split())
    return s if len(s) <= n else s[: n - 1] + "…"


def _task_rules(task_id: str | None) -> dict:
    try:
        from .task import load
        return {c["id"]: c["rule"] for c in load(task_id).grading["checks"] if c.get("rule")} if task_id else {}
    except Exception:  # the task may have changed or gone since the run
        return {}


def _forensics(ch: dict, rules: dict, private: bool) -> dict:
    """For a failed check graded with --grader-detail: the rule it enforces, what the grader expected and saw,
    and the last command that touched its files. Nothing when the grader kept no detail."""
    f = ch.get("failure")
    if not isinstance(f, dict) or ch.get("passed") or ch.get("skipped"):
        return {}
    out = {}
    rule = f.get("rule") or rules.get(ch["id"])
    if rule:
        out["rule"], out["ruleLabel"] = rule, "Rule in the prompt that it enforces"
    for k in ("expected", "actual"):
        if f.get(k) is not None:
            out[k] = WITHHELD if private else _val(f[k])
    tests = [{"test": str(x.get("test")), "message": "" if private else _line(x.get("message"), 200)} for x in (f.get("failures") or [])[:5] if isinstance(x, dict)]
    if tests:
        out["tests"] = tests
    lt = f.get("last_touch")
    if isinstance(lt, dict) and lt.get("seq") is not None:
        how = str(lt.get("how") or "")
        out["touch"] = {"seq": lt["seq"], "phase": lt.get("phase"), "cmd": "(command withheld)" if private else _clip(str(lt.get("cmd") or ""), 600),
                        "how": "exact, from the checkpoints" if how == "checkpoints" else how}
    return out


def _ledger(m: dict, man: dict, steps: list[dict]) -> dict | None:
    """The command budget, split by tag: untagged commands are the agent's own work, tagged ones the harness's bookkeeping."""
    a, o = m.get("actions") or {}, m.get("outcome") or {}
    by_tag = a.get("by_tag") or {}
    if not by_tag:
        return None
    total, exempt = a.get("total") or 0, a.get("exempt") or 0
    used = a.get("counted", total - exempt)
    limit = _g(man, "limits", "max_commands")
    exempt_tags = list(_g(man, "diagnostics", "budget_exempt_tags", default=[]) or [])
    parts = []
    for tag, row in by_tag.items():
        harness = tag != UNTAGGED
        facts = [["commands", f"{row.get('commands', 0):,}"]]
        if total:
            facts.append(["of all commands", f"{row.get('commands', 0) / total:.0%}"])
        facts += [["failed", str(row.get("failed", 0))], ["in commands", f"{row.get('seconds', 0):.1f}s"]]
        parts.append({"name": tag, "hatch": harness, "value": row.get("commands", 0), "facts": facts,
                      "sub": ("harness bookkeeping" + (", exempt from the budget" if tag in exempt_tags else "")) if harness else "untagged: the agent's own work"})
    # One cell per counted command, in the order they ran. Left out when the trace and the count disagree.
    cells = [s.get("tag", UNTAGGED) for s in steps if s.get("tag") not in exempt_tags]
    if len(cells) != used or any(c not in by_tag for c in cells):
        cells = None
    stamps = []
    ex = a.get("budget_exhausted")
    if ex:
        refused = ex.get("refused")
        stamps.append({"tone": "bad", "label": "Budget spent",
                       "text": f"after trace seq {ex.get('seq')}" + (f", {ex['at_s']:g}s in" if isinstance(ex.get("at_s"), (int, float)) else "")
                               + (f"; {refused} later command{'s' if refused != 1 else ''} refused" if refused is not None else "; later commands were refused") + "."})
    sy = a.get("driver_syncs")
    if sy:
        stamps.append({"tone": "info", "label": "Driver syncs",
                       "text": f"{sy['count']:,} read-only snapshot{'s' if sy['count'] != 1 else ''} of the room through hc-sync "
                               f"({sy.get('seconds', 0):.1f}s) did not count against the budget; they cannot change the room."})
    if not o.get("comparable", True):
        stamps.append({"tone": "warn", "label": "Not comparable",
                       "text": ("Commands tagged " + ", ".join(exempt_tags) + " did not count against the budget" if exempt_tags else "Some commands did not count against the budget")
                               + ", so this run is left out of comparisons."})
    harness_n = sum(p["value"] for p in parts if p["hatch"])
    return {"type": "ledger", "title": "Command budget", "used": used, "limit": limit, "unit": "commands", "exempt": exempt or None,
            "refused": (ex or {}).get("refused") or None, "cells": cells, "parts": parts, "stamps": stamps,
            "caption": ("One cell per command the room allows, filled in the order they ran. " if cells and limit else "")
                       + (f"Solid is the agent's own work; hatched is the harness's bookkeeping ({harness_n} of {total})." if harness_n else "Every command was the agent's own work; none was tagged as harness bookkeeping.")}


def _trap_record(run_dir: Path, titles: dict, private: bool) -> dict | None:
    """timeline.json (from `hypercube timeline`) as a strip: each check at each graded checkpoint, and what broke it."""
    try:
        tl = json.loads((run_dir / "timeline.json").read_text())
        points, checks = tl["points"], tl["checks"]
    except (OSError, ValueError, KeyError, TypeError):
        return None
    if not points or not checks:
        return None
    col = {p["n"]: i for i, p in enumerate(points)}
    cols = [{"tick": p.get("seq"), "label": f"checkpoint {p.get('n')}, trace seq {p.get('seq')}", "phase": p.get("phase"),
             "facts": [["score here", f"{p['score']:g}"]] if isinstance(p.get("score"), (int, float)) else []} for p in points]
    rows, events = [], []
    for cid, c in checks.items():
        rows.append({"label": cid, "title": titles.get(cid) or cid, "final": c.get("final") if c.get("final") in ("pass", "fail") else "skip",
                     "cells": [p.get("checks", {}).get(cid, "skip") for p in points],
                     "broke": [col[b["n"]] for b in c.get("broke") or [] if b.get("n") in col]})
        for b in c.get("broke") or []:
            events.append({"tone": "bad", "cmd": "(command withheld)" if private else (_clip(str(b["cmd"]), 600) if b.get("cmd") else None),
                           "text": f"`{cid}` broke at trace seq {b.get('seq')}" + ("" if b.get("exact") else " (or just before)")
                                   + (f", during **{b['phase']}**" if b.get("phase") else "") + "."})
    return {"type": "strip", "title": "Trap record", "cols": cols, "rows": rows, "events": events, "colLabel": "trace seq",
            "failKey": "armed: the check fails here", "passKey": "disarmed: it passes", "brokeKey": "the checkpoint where it broke",
            "caption": "Every check, regraded at checkpoints along the run. Read across to see when a trap was disarmed, and whether it stayed that way.",
            "note": f"Graded {tl.get('graded')} of {tl.get('checkpoints')} checkpoints (every {tl.get('every')}"
                    + (", then each change narrowed to the exact checkpoint)." if tl.get("refined") else ").") + " From timeline.json."}


def _shots(run_dir: Path, label: str | None = None) -> list[dict]:
    """Screenshots saved beside a run: runs/<id>/shots/*.png|webp|jpg, with an optional shots.json of
    [{"file", "title", "caption"}] to order and describe them. Embedded, because the page can load nothing from outside."""
    d = Path(run_dir) / "shots"
    if not d.is_dir():
        return []
    meta = []
    if (d / "shots.json").exists():
        try:
            meta = json.loads((d / "shots.json").read_text())
        except json.JSONDecodeError:
            meta = []
    listed = {x.get("file") for x in meta}
    meta += [{"file": p.name, "title": p.stem.replace("-", " ").replace("_", " ")} for p in sorted(d.iterdir())
             if p.suffix.lower() in reportkit.IMAGE_TYPES and p.name not in listed]
    out = []
    for x in meta:
        p = d / str(x.get("file"))
        if p.is_file() and p.suffix.lower() in reportkit.IMAGE_TYPES and p.stat().st_size <= MAX_SHOT_BYTES:
            out.append({k: v for k, v in {"src": reportkit.image_uri(p), "title": x.get("title"), "caption": x.get("caption"), "label": label,
                                          "width": x.get("width"), "height": x.get("height")}.items() if v})
    return out


def _run_detail(m: dict, group: str) -> dict:
    run_dir = Path(m.get("_dir") or ".")
    o, t, a, md, c = (m.get(k) or {} for k in ("outcome", "time", "actions", "model", "changes"))
    grades = {}
    if (run_dir / "grades.json").exists():
        grades = json.loads((run_dir / "grades.json").read_text())
    actor = "reference" if _g(m, "agent", "adapter") in ("reference", "decoy") else "agent"
    private = _private(m)
    steps = _steps(run_dir, actor, private)
    flaky = o.get("flaky_checks") or {}
    rules = None
    total_w = sum(ch.get("weight") or 0 for ch in grades.get("checks") or [])
    checks = []
    for ch in grades.get("checks") or []:
        state = "skip" if ch.get("skipped") else "flaky" if ch["id"] in flaky and ch.get("passed") else "pass" if ch.get("passed") else "fail"
        w = ch.get("weight") or 0
        right = f"{ch.get('score', 0) * w:g} of {w:g} pts" if w else ("gate" if ch.get("required") else "")
        checks.append({"label": ch.get("title") or ch["id"], "state": state, "required": bool(ch.get("required")),
                       "right": right, "text": WITHHELD if private and ch.get("detail") else _clip(str(ch.get("detail") or ""), 420)})
        if isinstance(ch.get("failure"), dict):
            rules = rules if rules is not None else _task_rules(m.get("task"))
            checks[-1].update(_forensics(ch, rules, private))
            if checks[-1].get("actual") == checks[-1]["text"]:
                checks[-1]["text"] = ""   # the grader's one-line detail is the same sentence
    man = {}
    try:
        man = json.loads((run_dir / "manifest.json").read_text())
    except (OSError, ValueError):
        pass
    # The harness diagnostics (budget by tag, model calls, phases) are shown only for runs that recorded some:
    # a run with nothing but untagged commands and no model log reads as it always did.
    tagged = any(tag != UNTAGGED for tag in a.get("by_tag") or {})
    comparable = o.get("comparable", True)
    rich = bool(tagged or a.get("by_phase") or a.get("budget_exhausted") or a.get("exempt") or not comparable
                or md.get("by_model_tag") or t.get("in_model_s") is not None)
    blocks: list[dict] = []
    if not o.get("passed") and not _is_baseline(m):
        why = FAILURE_WORDS.get(o.get("failure_class"), o.get("failure_class") or "failed")
        req = o.get("required_failed") or []
        lost = ", ".join(f"`{cid}` ({pts:g})" for pts, cid in (o.get("points_lost") or []))
        blocks.append({"type": "callout", "tone": "bad", "heading": f"Why it failed: {why}",
                       "text": (f"Required check{'s' if len(req) > 1 else ''} not met: " + ", ".join(f"`{r}`" for r in req) + ". " if req else "")
                       + (f"Points lost on {lost}." if lost else "")})
    if not comparable:
        blocks.append({"type": "callout", "tone": "warn", "heading": "Not comparable with other runs",
                       "text": "Some of its commands were exempt from the command budget, so it had more room than a run held to the full budget."})
    budget = t.get("budget_s")
    blocks.append({"type": "kv", "items": [
        {"k": "Score", "v": o.get("score"), "format": "score", "sub": f"pass mark {grades['pass_threshold']:g}" if grades.get("pass_threshold") else None},
        {"k": "Agent time", "v": t.get("agent_s"), "format": "dur", "sub": f"of {budget / 60:g} min" if budget else None},
        {"k": "Actions", "v": a.get("total"), "format": "int", "sub": f"{a.get('failed', 0)} failed" if a.get("failed") else None},
        {"k": "Test runs", "v": f"{a.get('test_passes', 0)} of {a.get('test_runs', 0)} passed" if a.get("test_runs") else "none"},
        {"k": "Fresh tokens", "v": _fresh(m), "format": "tokens", "sub": f"{md.get('cache_hit_rate') * 100:.0f}% cache hits" if md.get("cache_hit_rate") is not None else None},
        {"k": "Cost", "v": md.get("cost_usd") if md.get("cost_usd") else None, "format": "money"},
        {"k": "First edit", "v": t.get("first_write_s"), "format": "dur"},
        {"k": "Lines changed", "v": f"+{c.get('lines_added', 0)} / −{c.get('lines_removed', 0)}", "sub": f"in {(c.get('files_added') or 0) + (c.get('files_changed') or 0)} files"},
    ]})
    shots = _shots(run_dir)
    if shots:
        blocks.append({"type": "gallery", "title": "What it built", "caption": "Select a picture to see it full size.", "items": shots, "min": 240, "height": 210})
    if checks:
        blocks.append({"type": "checks", "title": "Grader checks", "items": checks})
    record = _trap_record(run_dir, {ch["id"]: ch.get("title") for ch in grades.get("checks") or []}, private)
    if record:
        blocks.append(record)
    if rich:
        ledger = _ledger(m, man, steps)
        if ledger:
            blocks.append(ledger)
        if a.get("top_repeats"):
            blocks.append({"type": "table", "title": "Most repeated identical commands", "search": False,
                           "caption": "The same command line, run more than once." + (" A tag marks the harness's bookkeeping." if tagged else ""),
                           "columns": [{"key": "count", "label": "Times", "type": "num", "format": "int", "unit": "×"}, {"key": "tag", "label": "Tag", "type": "tags"},
                                       {"key": "cmd", "label": "Command", "mono": True}],
                           "rows": [{"count": r.get("count"), "tag": [r["tag"]] if r.get("tag") and r["tag"] != UNTAGGED else [],
                                     "cmd": f"{metricsmod.command_kind(r.get('cmd') or '')} command (withheld)" if private else _line(r.get("cmd"), 300)}
                                    for r in a["top_repeats"]]})
    if steps:
        bands = _phase_bands(run_dir) if any(s.get("phase") for s in steps) else []
        ticks = [{"t": s["t"], "dur": s["dur"], "kind": s["kind"], "label": s["cmd"][:160], **({"phase": s["phase"]} if s.get("phase") else {})}
                 for s in steps if s["t"] is not None]
        flags = [{"t": t.get(k), "kind": name} for k, name in (("first_write_s", "first edit"), ("first_test_pass_s", "first passing test"))]
        lanes = [{"label": "actions", "end": t.get("agent_s"), "ticks": ticks, "flags": flags}]
        if bands:
            lanes.insert(0, {"label": "phase", "bands": bands, "value": ""})
        blocks.append({"type": "tape", "title": "The run on a clock", "lanes": lanes,
                       "caption": "Each tick is one action, coloured by kind." + (" The phases above are the agent's own status lines." if bands else "")})
        if a.get("by_phase"):
            blocks.append({"type": "bars", "title": "Commands by phase", "format": "int", "measure": "commands",
                           "items": [{"label": ph, "key": False, "value": row.get("commands"), "note": f"· {row.get('seconds', 0):.1f}s in commands"}
                                     for ph, row in a["by_phase"].items()]})
        blocks.append({"type": "log", "title": f"Replay · {len(steps)} actions", "steps": steps,
                       "caption": "Open a line to read its output." + (" A hatched marker and a tag mean the harness's own bookkeeping." if tagged else "")})
    if md.get("by_model_tag"):
        rows = [{"tag": tag, **{k: row.get(k) for k in ("calls", "tokens_in", "tokens_out", "seconds", "errors")}} for tag, row in md["by_model_tag"].items()]
        blocks.append({"type": "table", "title": "Model calls by tag", "search": False,
                       "caption": f"{md.get('calls')} calls recorded by the model log" + (f", {md['errors']} of them errors." if md.get("errors") else "."),
                       "columns": [{"key": "tag", "label": "Tag", "lead": True}, {"key": "calls", "label": "Calls", "type": "num", "format": "int"},
                                   {"key": "tokens_in", "label": "Tokens in", "type": "num", "format": "tokens"},
                                   {"key": "tokens_out", "label": "Tokens out", "type": "num", "format": "tokens"},
                                   {"key": "seconds", "label": "Time", "type": "num", "format": "dur"}]
                                  + ([{"key": "errors", "label": "Errors", "type": "num", "format": "int"}] if any(r.get("errors") for r in rows) else []),
                       "rows": rows})
    if rich:
        measured = t.get("in_model_s") is not None
        calls = f"{md['calls']} calls" + (f", {md.get('errors')} errors" if md.get("errors") else "") if md.get("calls") is not None else None
        blocks.append({"type": "bars", "title": "Model time against command time", "format": "dur", "measure": "time",
                       "items": [{"label": "In model calls", "key": False, "color": "model thinking", "value": t.get("in_model_s"), "sub": calls if measured else None,
                                  "note": None if measured else "not measured"},
                                 {"label": "In commands", "key": False, "color": "running commands", "value": t.get("in_commands_s")},
                                 {"label": "Between commands", "key": False, "color": "between commands", "value": t.get("between_commands_s")}],
                       "note": None if measured else "Time in model calls was not measured for this run (record it with --model-log). "
                                                     "The time between commands is its upper bound."})
    res = [(name, r) for name, r in (m.get("resources") or {}).items() if isinstance(r, dict) and name != "agent_host_process" and r.get("samples")]
    host = _g(m, "resources", "agent_host_process") or {}
    extra = [{"k": "Thinking between commands", "v": t.get("between_commands_s"), "format": "dur"},
             {"k": "Inside commands", "v": t.get("in_commands_s"), "format": "dur"},
             {"k": "Longest command", "v": t.get("longest_command_s"), "format": "dur"},
             {"k": "Model requests", "v": md.get("requests") or None, "format": "int"}]
    if res:
        r = res[0][1]
        extra += [{"k": "Sandbox CPU peak", "v": r.get("cpu_pct_peak"), "sub": "%"}, {"k": "Sandbox memory peak", "v": r.get("mem_peak_mb"), "sub": "MB"}]
    if host:
        extra.append({"k": "Agent process memory", "v": host.get("peak_rss_mb"), "sub": "MB"})
    blocks.append({"type": "kv", "title": "Time and resources", "items": extra})
    blocks.append({"type": "code", "title": "Run folder", "text": f"runs/{m.get('run_id')}\nhypercube replay runs/{m.get('run_id')}"})
    passed = bool(o.get("passed"))
    return {"group": group, "eyebrow": group, "title": m.get("task"),
            "subtitle": f"{m.get('category') or 'task'} · {m.get('difficulty') or ''} · started {str(m.get('started') or '')[:16].replace('T', ' ')} UTC",
            "status": {"tone": "pass" if passed else "fail", "label": "Passed" if passed else FAILURE_WORDS.get(o.get("failure_class"), "Failed").capitalize()},
            "blocks": blocks}


def eval_spec(mets: list[dict], subject: str | None = None, title: str | None = None, summary: str | None = None) -> dict:
    """A report spec from a list of metrics dicts (each with "_dir", as report.all_metrics returns them)."""
    by_who: dict[str, list[dict]] = defaultdict(list)
    for m in mets:
        by_who[who(m)].append(m)
    for w, ms in by_who.items():  # a baseline is a fixed point: its latest run per task stands for it, not its history
        if _is_baseline(ms[0]):
            last = {}
            for m in sorted(ms, key=lambda m: m.get("started") or ""):
                last[m["task"]] = m
            by_who[w] = list(last.values())
    agents = [w for w in by_who if not _is_baseline(by_who[w][0])]
    if not agents:
        raise ValueError("no agent runs to report on (only baselines, or nothing matched)")
    subject = subject or max(agents, key=lambda w: (len({m["task"] for m in by_who[w]}), max(m.get("started") or "" for m in by_who[w])))
    if subject not in by_who:
        raise ValueError(f"no runs for {subject!r}; have: {', '.join(sorted(by_who))}")
    # Columns: the subject, then other agents, then the baselines (reference before noop).
    order = [subject] + sorted(w for w in agents if w != subject) + sorted((w for w in by_who if w not in agents), key=lambda w: "noop" in w)
    runs = by_who[subject]
    tasks = sorted({m["task"] for m in runs})
    per: dict[tuple[str, str], list[dict]] = defaultdict(list)
    for w in order:
        for m in sorted(by_who[w], key=lambda m: m.get("started") or ""):
            per[(w, m["task"])].append(m)
    latest = {k: v[-1] for k, v in per.items()}
    details = {}
    for w in order:
        for t in sorted({m["task"] for m in by_who[w]}):
            for m in per[(w, t)]:
                details[_key(m["run_id"])] = _run_detail(m, w)
    dkey = lambda w, t: _key(latest[(w, t)]["run_id"]) if (w, t) in latest else None  # noqa: E731

    # ---- headline
    # A task counts as passed only when every one of its runs passed; a lucky second try is not a pass.
    n_pass = sum(1 for t in tasks if all(m["outcome"]["passed"] for m in per[(subject, t)]))
    runs_passed = sum(1 for m in runs if m["outcome"]["passed"])
    scores = [m["outcome"].get("score") or 0 for m in runs]
    failed = [t for t in tasks if not all(m["outcome"]["passed"] for m in per[(subject, t)])]
    first_fail = {t: next(m for m in per[(subject, t)] if not m["outcome"]["passed"]) for t in failed}
    total_s = sum(_g(m, "time", "agent_s", default=0) for m in runs)
    fresh = [f for f in map(_fresh, runs) if f is not None]
    cost = sum(_g(m, "model", "cost_usd", default=0) or 0 for m in runs)
    acts = sum(_g(m, "actions", "total", default=0) for m in runs)
    tone = "good" if not failed else "warn" if n_pass >= len(tasks) / 2 else "bad"
    if summary is None:
        bits = []
        if failed:
            f = first_fail[failed[0]]
            bits.append(f"The miss{'es were' if len(failed) > 1 else ' was'} " + ", ".join(f"[{t}](detail:{_key(first_fail[t]['run_id'])})" for t in failed[:4])
                        + (f", which {FAILURE_WORDS.get(f['outcome'].get('failure_class'), 'failed')}." if len(failed) == 1 else "."))
        else:
            bits.append("Every run of every task passed." if len(runs) > len(tasks) else "Every task passed.")
        med = _med([_g(latest[(subject, t)], "time", "agent_s") for t in tasks])
        if med is not None:
            bits.append(f"A typical task took {med:.0f} seconds; the whole set took {total_s / 60:.0f} minute{'s' if round(total_s / 60) != 1 else ''} of agent time.")
        summary = " ".join(bits)
    first = latest[(subject, tasks[0])]
    started = sorted(m.get("started") or "" for m in runs)
    cmd_words = str(_g(first, "agent", "command") or "").split()
    flagged = next((cmd_words[i + 1] for i, x in enumerate(cmd_words[:-1]) if x == "--model"), None) or \
        next((x.split("=", 1)[1] for x in cmd_words if x.startswith("--model=")), None)  # --model only: -m is often python -m
    model = _g(first, "agent", "model") or (flagged.strip("'\"").split("/")[-1] if flagged else None)
    meta = [{"label": "Agent", "value": short_agent(first).split()[0]}] + ([{"label": "Model", "value": model}] if model else []) + [
        {"label": "Label", "value": subject}, {"label": "Runs", "value": len(runs)},
        {"label": "When", "value": started[0][:16].replace("T", " ") + " UTC"}]
    figures = [
        {"label": "Runs passed", "value": f"{runs_passed} / {len(runs)}", "meter": runs_passed / len(runs), "tone": tone,
         "note": f"{n_pass} of {len(tasks)} tasks passed every run" if len(runs) > len(tasks) else f"{runs_passed / len(runs):.0%} pass rate"},
        {"label": "Mean score", "value": statistics.fmean(scores), "format": "score", "note": "across every run"},
        {"label": "Agent time", "value": total_s, "format": "dur", "note": f"{acts} actions in all"},
    ]
    if fresh:
        figures.append({"label": "Fresh tokens", "value": sum(fresh), "format": "tokens", "note": "input, output and cache writes"})
    if cost:
        figures.append({"label": "Cost", "value": cost, "format": "money", "note": f"${cost / max(1, runs_passed):.2f} per passed run"})
    else:
        figures.append({"label": "Command failures", "value": sum(_g(m, "actions", "failed", default=0) for m in runs), "format": "int",
                        "note": f"{sum(_g(m, 'actions', 'recoveries', default=0) for m in runs)} recovered within five commands"})

    # ---- results table
    rows = []
    for t in tasks:
        ms = per[(subject, t)]
        m = first_fail.get(t) or ms[-1]  # show the run that failed, when one did
        o, a = m["outcome"], m["actions"]
        k = len(ms)
        passes = sum(1 for x in ms if x["outcome"]["passed"])
        status = {"tone": "pass", "label": "Pass"} if passes == k else {"tone": "warn", "label": f"{passes} of {k}"} if passes else {"tone": "fail", "label": "Fail"}
        rows.append({"key": t, "detail": _key(m["run_id"]), "task": t, "category": m.get("category"), "difficulty": m.get("difficulty"),
                     "status": {**status, "sort": passes / k},
                     "score": statistics.fmean(x["outcome"].get("score") or 0 for x in ms), "_tone": "good" if passes == k else "warn" if passes else "bad",
                     "time": _med([_g(x, "time", "agent_s") for x in ms]), "actions": _med([_g(x, "actions", "total") for x in ms]),
                     "fail_rate": a.get("fail_rate"), "tests": f"{a.get('test_passes', 0)}/{a.get('test_runs', 0)}" if a.get("test_runs") else None,
                     "fresh": _med([_fresh(x) for x in ms]), "why": "" if passes == k else (o.get("failure_class") or "").replace("_", " "),
                     **({"runs": k} if any(len(per[(subject, x)]) > 1 for x in tasks) else {})})
    cols = [{"key": "task", "label": "Task", "lead": True, "sub": "category"}, {"key": "status", "label": "Result", "type": "status"},
            {"key": "score", "label": "Score", "type": "score"}, {"key": "time", "label": "Time", "type": "bar", "format": "dur"},
            {"key": "actions", "label": "Actions", "type": "num", "format": "int"},
            {"key": "fail_rate", "label": "Cmd fail", "type": "num", "format": "pct", "hint": "Share of commands that exited non-zero"},
            {"key": "tests", "label": "Tests", "hint": "Test runs that passed, of test runs made"},
            {"key": "fresh", "label": "Fresh tokens", "type": "bar", "format": "tokens", "hint": "Input, output and cache writes; cache reads left out"},
            {"key": "why", "label": "Failure"}]
    if rows and "runs" in rows[0]:
        cols.insert(2, {"key": "runs", "label": "Runs", "type": "num", "format": "int"})
    sections = [{"id": "results", "title": "Results by task", "nav": "Results",
                 "lede": "One row per task. Select a row to open the run: its grader checks, a clock of what it did, and a replay of every command.",
                 "blocks": [{"type": "table", "id": "results-table", "columns": cols, "rows": rows, "facets": ["category", "status"], "search": True}]}]

    # ---- what it built: screenshots saved beside the runs, the subject's first, then the same task from the others
    built = []
    for t in tasks:
        mine = _shots(Path(latest[(subject, t)].get("_dir") or "."), subject if len(order) > 1 else None)
        if not mine:
            continue
        others = [x for w in order[1:] if (w, t) in latest for x in _shots(Path(latest[(w, t)].get("_dir") or "."), w)]
        built.append({"type": "gallery", "title": t, "items": mine + others})
    if built:
        sections.append({"id": "built", "title": "What it built", "nav": "Screenshots",
                         "lede": "A score says whether the work passed. These show what it looks like. Select a picture to see it full size.",
                         "blocks": built})

    # ---- agents side by side
    if len(order) > 1:
        mrows = []
        for t in tasks:
            cells = []
            for w in order:
                ms = per.get((w, t))
                if not ms:
                    cells.append(None)
                    continue
                passes, k = sum(1 for x in ms if x["outcome"]["passed"]), len(ms)
                sc = statistics.fmean(x["outcome"].get("score") or 0 for x in ms)
                cells.append({"value": sc, "tone": "pass" if passes == k else "warn" if passes else "fail", "detail": dkey(w, t),
                              "label": f"{passes}/{k}" if k > 1 else None, "tip": f"{k} run{'s' if k > 1 else ''}",
                              "facts": [["score", f"{sc:.2f}"], ["time", f"{_g(ms[-1], 'time', 'agent_s', default=0):.0f}s"], ["actions", str(_g(ms[-1], "actions", "total", default=0))]]})
            mrows.append({"label": t, "key": t, "sub": latest[(subject, t)].get("category"), "cells": cells})
        blocks = [{"type": "matrix", "title": "Score by task and agent", "caption": "Each cell is one task for one agent; the line under it is the score. Select a cell to open that run.",
                   "cols": [{"label": w} for w in order], "rows": mrows}]
        lead = []
        for w in order:
            ws = by_who[w]
            wt = {m["task"] for m in ws}
            lead.append({"who": w, "kind": "baseline" if _is_baseline(ws[0]) else "agent", "tasks": len(wt), "runs": len(ws),
                         "pass": sum(1 for m in ws if m["outcome"]["passed"]) / len(ws),
                         "every": sum(1 for t in wt if all(m["outcome"]["passed"] for m in per[(w, t)])),
                         "score": statistics.fmean(m["outcome"].get("score") or 0 for m in ws),
                         "time": _med([_g(m, "time", "agent_s") for m in ws]), "actions": _med([_g(m, "actions", "total") for m in ws]),
                         "fresh": _med([_fresh(m) for m in ws])})
        blocks.append({"type": "table", "title": "Per agent", "search": False, "columns": [
            {"key": "who", "label": "Agent", "lead": True, "sub": "kind"}, {"key": "tasks", "label": "Tasks", "type": "num"}, {"key": "runs", "label": "Runs", "type": "num"},
            {"key": "pass", "label": "Runs passed", "type": "score", "format": "pct"},
            {"key": "every", "label": "Tasks passed every run", "type": "num", "format": "int"}, {"key": "score", "label": "Mean score", "type": "num", "format": "score"},
            {"key": "time", "label": "Median time", "type": "num", "format": "dur"}, {"key": "actions", "label": "Median actions", "type": "num", "format": "int"},
            {"key": "fresh", "label": "Median fresh tokens", "type": "num", "format": "tokens"}], "rows": lead})
        rival = next((w for w in order[1:] if w in agents), None)
        if rival:
            both = [t for t in tasks if (rival, t) in latest]
            mk = lambda path, fmt, title, cap: {"type": "compare", "title": title, "caption": cap, "a": rival, "b": subject, "format": fmt, "better": "lower",  # noqa: E731
                                                "items": [{"label": t, "key": t, "detail": dkey(subject, t), "a": _g(latest[(rival, t)], *path), "b": _g(latest[(subject, t)], *path)} for t in both]}
            blocks.append({"type": "grid", "cols": 2, "blocks": [
                mk(("time", "agent_s"), "dur", "Time per task", f"{subject} against {rival}; the last column is {subject} as a multiple of {rival}."),
                mk(("actions", "total"), "int", "Actions per task", "How many commands, reads and writes each needed.")]})
        blocks += _noise_blocks(mets, subject, [w for w in order[1:] if w in agents], per)
        sections.append({"id": "agents", "title": "Agents side by side", "nav": "Compare",
                         "lede": "The same tasks for every agent in this report" + (", with the reference solution and the do-nothing agent as the ceiling and the floor." if any(_is_baseline(by_who[w][0]) for w in order) else "."),
                         "blocks": blocks})

    # ---- how sure: repeated runs of the same task
    sure = _spread_blocks(by_who, [w for w in order if w in agents], per, dkey)
    if sure:
        sections.append({"id": "spread", "title": "How sure is it", "nav": "Repeats",
                         "lede": "Where a task was run more than once: how often it passed, which checks held every time, and how far the runs "
                                 "spread. One run is an anecdote; the spread says how much a difference has to be before it means anything.",
                         "blocks": sure})

    # ---- where the time went
    lanes, think = [], []
    for t in tasks:
        m = latest[(subject, t)]
        tm = m["time"]
        steps = _steps(Path(m.get("_dir") or "."), "agent", _private(m))
        lanes.append({"label": t, "key": t, "detail": dkey(subject, t), "end": tm.get("agent_s"),
                      "ticks": [{"t": s["t"], "dur": s["dur"], "kind": s["kind"], "label": s["cmd"][:140]} for s in steps if s["t"] is not None],
                      "flags": [{"t": tm.get("first_write_s"), "kind": "first edit"}, {"t": tm.get("first_test_pass_s"), "kind": "first passing test"}]})
        think.append({"label": t, "key": t, "detail": dkey(subject, t), "values": {"model thinking": tm.get("between_commands_s") or 0, "running commands": tm.get("in_commands_s") or 0}})
    sections.append({"id": "time", "title": "Where the time went", "nav": "Time",
                     "lede": "Every task on one clock. The shaded length is how long the agent worked; each tick is an action.",
                     "blocks": [{"type": "tape", "title": "Each run on a shared clock", "lanes": lanes},
                                {"type": "stack", "title": "Thinking against doing", "caption": "Time between commands is the model working; time inside commands is the sandbox.",
                                 "items": think, "parts": ["model thinking", "running commands"], "format": "dur", "measure": "time"}]})

    # ---- what it did
    kinds = [k for k in KIND_ORDER if any(_g(latest[(subject, t)], "actions", "by_kind", k) for t in tasks)]
    kitems = [{"label": t, "key": t, "detail": dkey(subject, t),
               "values": {KIND_NAMES.get(k, k): _g(latest[(subject, t)], "actions", "by_kind", k, default=0) for k in kinds}} for t in tasks]
    ablocks = [{"type": "stack", "title": "Actions by kind", "caption": "What the agent spent its commands on.", "items": kitems,
                "parts": [KIND_NAMES.get(k, k) for k in kinds], "format": "int", "measure": "actions"}]
    loops = [t for t in tasks if _g(latest[(subject, t)], "actions", "longest_repeat_run", default=0) >= 5]
    if loops:
        ablocks.append({"type": "callout", "tone": "warn", "heading": "Repeated commands",
                        "text": "Ran the same command five or more times in a row on " + ", ".join(f"[{t}](detail:{dkey(subject, t)})" for t in loops) + "."})
    sections.append({"id": "actions", "title": "What it did", "nav": "Actions", "blocks": ablocks})

    # ---- tokens
    if fresh:
        titems, pts = [], []
        for t in tasks:
            m = latest[(subject, t)]
            md = m["model"]
            titems.append({"label": t, "key": t, "detail": dkey(subject, t), "values": {"output": md.get("output") or 0, "input": md.get("input") or 0,
                                                                                      "cache write": md.get("cache_write") or 0, "cache read": md.get("cache_read") or 0}})
            pts.append({"label": t, "key": t, "detail": dkey(subject, t), "x": _g(m, "time", "agent_s"), "y": _fresh(m), "tone": "good" if m["outcome"]["passed"] else "bad"})
        sections.append({"id": "tokens", "title": "Tokens", "nav": "Tokens",
                         "lede": "Cache reads dominate a long agent loop and are cheap, so fresh tokens compare harnesses more fairly.",
                         "blocks": [{"type": "grid", "cols": 2, "blocks": [
                             {"type": "stack", "title": "Tokens by kind", "items": titems, "parts": TOKEN_PARTS, "format": "tokens", "measure": "tokens"},
                             {"type": "scatter", "title": "Fresh tokens against time", "caption": "Green passed, red failed.", "points": pts,
                              "x": {"label": "agent time (s)", "format": "int"}, "y": {"label": "fresh tokens", "format": "tokens"}}]}]})

    # ---- failures
    if failed:
        fblocks = []
        for t in failed:
            m = first_fail[t]
            o = m["outcome"]
            grades = {}
            gp = Path(m.get("_dir") or ".") / "grades.json"
            if gp.exists():
                grades = {ch["id"]: ch for ch in json.loads(gp.read_text()).get("checks") or []}
            req = o.get("required_failed") or []
            private = _private(m)
            why = lambda cid: WITHHELD if private else _clip(str(_g(grades, cid, "detail", default="")), 300)  # noqa: E731
            lines = [f"- `{r}`: {why(r)}" for r in req]
            lines += [f"- `{cid}` lost {pts:g} points: {why(cid)}" for pts, cid in (o.get("points_lost") or []) if cid not in req]
            fblocks.append({"type": "callout", "tone": "bad", "heading": f"{t}: {FAILURE_WORDS.get(o.get('failure_class'), 'failed')}",
                            "text": f"Scored {o.get('score') or 0:.2f} after {_g(m, 'time', 'agent_s', default=0):.0f} seconds and {_g(m, 'actions', 'total', default=0)} actions. "
                                    f"[Open the run](detail:{_key(m['run_id'])})." + ("\n\n" + "\n".join(lines) if lines else "")})
        sections.append({"id": "failures", "title": "What went wrong", "nav": "Failures", "blocks": fblocks})

    # ---- method
    classes = Counter(m["outcome"].get("failure_class") for m in runs if not m["outcome"]["passed"])
    sections.append({"id": "method", "title": "How this was measured", "nav": "Method", "blocks": [
        {"type": "text", "text": "Each task starts from a known broken state in its own sealed Docker sandbox. The agent works through logged shims; when it stops, "
                                 "hidden graders run. Required checks gate the pass, weighted checks make the score, and each task sets its own pass mark.\n\n"
                                 "Every number here is worked out from the run folders alone, so the report can be rebuilt at any time with "
                                 "`hypercube report --html report.html`."},
        {"type": "kv", "items": [{"k": "Subject", "v": subject}, {"k": "Tasks", "v": len(tasks)}, {"k": "Runs counted", "v": sum(len(by_who[w]) for w in order)},
                                 {"k": "Failure classes", "v": ", ".join(f"{k.replace('_', ' ')} {v}" for k, v in classes.items()) or "none"}]},
        {"type": "code", "title": "Agent command", "text": str(_g(first, "agent", "command") or _g(first, "agent", "adapter") or "")}]})

    return {"title": title or subject, "page_title": f"{title or subject} eval report", "kicker": "TheHypercube · eval report",
            "verdict": {"tone": tone, "headline": f"{runs_passed} of {len(runs)} runs passed" if len(runs) > len(tasks) else f"{n_pass} of {len(tasks)} tasks passed", "text": summary},
            "meta": meta, "figures": figures, "sections": sections, "details": details, "emblem": "tesseract",
            "colors": {"model thinking": 7, "running commands": 4, "explore": 1, "edit": 2, "edit (inside a mixed command)": 5, "run": 3, "test": 6, "install": 4,
                       "build": 7, "vcs": 8, "service": 5, "network": 8, "other": "muted", "first edit": 2, "first passing test": "good",
                       "output": 2, "input": 3, "cache write": 7, "cache read": "muted", UNTAGGED: "accent", "between commands": "muted",
                       **{w: ("muted" if "noop" in w else 3) for w in order if _is_baseline(by_who[w][0])},
                       **{w: slot for w, slot in zip([w for w in order if w in agents], (1, 2, 7, 5, 4, 8, 6, 3))}},
            "footer": "TheHypercube · built from the run folders by hypercube report --html",
            "generated": "generated " + datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC")}


def _spread_blocks(by_who: dict, agents: list[str], per: dict, dkey) -> list[dict]:
    """Pass rate, per-check pass rate and the spread of minutes, model calls and commands, for every task an agent
    ran more than once. Empty when nothing was repeated."""
    rows, ranges, matrices = [], {"minutes": [], "model_calls": [], "commands": []}, []
    agg = {(r["who"], r["task"]): r for w in agents for r in reportmod.aggregate(by_who[w])}
    repeated = sorted({t for (w, t), r in agg.items() if r["runs"] > 1})
    values = {"minutes": lambda m: (_g(m, "time", "agent_s") or 0) / 60, "model_calls": reportmod.model_calls, "commands": lambda m: _g(m, "actions", "total")}
    for t in repeated:
        cols = [w for w in agents if (w, t) in agg]
        for w in cols:
            r = agg[(w, t)]
            if r["runs"] < 2:
                continue
            rows.append({"task": t, "who": w, "detail": dkey(w, t), "key": False, "runs": r["runs"], "pass": r["pass_rate"],
                         "_tone": "good" if r["pass_rate"] == 1 else "warn" if r["pass_rate"] else "bad",
                         "passed": f"{round(r['pass_rate'] * r['runs'])} of {r['runs']}", "score": r["score_mean"], "sd": r["score_sd"],
                         "left": r["not_comparable"] or None})
            for name, sp in r["spread"].items():
                if sp:
                    xs = [x for x in (values[name](m) for m in per[(w, t)]) if isinstance(x, (int, float)) and not isinstance(x, bool)]
                    ranges[name].append({"label": t if len(repeated) > 1 else w, "sub": w if len(repeated) > 1 else f"{sp['n']} runs", "series": w,
                                         "detail": dkey(w, t), **sp, "values": [round(x, 3) for x in xs]})
        ids = list(dict.fromkeys(cid for w in cols for cid in agg[(w, t)]["checks"] or {}))
        if ids:
            mrows = []
            for cid in ids:
                cells = []
                for w in cols:
                    c = (agg[(w, t)]["checks"] or {}).get(cid)
                    cells.append(None if not c or not c["n"] else {
                        "value": c["rate"], "label": f"{c['passed']}/{c['n']}", "tone": "pass" if c["passed"] == c["n"] else "warn" if c["passed"] else "fail",
                        "tip": f"passed in {c['passed']} of the {c['n']} run{'s' if c['n'] != 1 else ''} that graded it"})
                mrows.append({"label": cid, "key": False, "cells": cells})
            matrices.append({"type": "matrix", "title": f"Which traps held · {t}", "cols": [{"label": w} for w in cols], "rows": mrows,
                             "caption": "Each grader check, and the runs it passed in, out of the runs that graded it."})
    if not rows:
        return []
    cols = [{"key": "task", "label": "Task", "lead": True, "sub": "who"}, {"key": "runs", "label": "Runs", "type": "num", "format": "int"},
            {"key": "pass", "label": "Pass rate", "type": "score", "format": "pct"}, {"key": "passed", "label": "Passed"},
            {"key": "score", "label": "Mean score", "type": "num", "format": "score"},
            {"key": "sd", "label": "Score sd", "type": "num", "format": "score", "hint": "Sample standard deviation of the score across the runs"}]
    if any(r["left"] for r in rows):
        cols.append({"key": "left", "label": "Not comparable", "type": "num", "format": "int", "hint": "Runs with budget-exempt commands"})
    blocks = [{"type": "table", "title": "Pass rate over repeated runs", "search": False, "columns": cols, "rows": rows}] + matrices
    titles = {"minutes": ("Minutes per run", None), "model_calls": ("Model calls per run", "int"), "commands": ("Commands per run", "int")}
    charts = [{"type": "range", "title": titles[k][0], "format": titles[k][1], "items": v} for k, v in ranges.items() if v]
    if charts:
        charts[0]["caption"] = "The bar runs from the least to the most, a dot is one run, the tick is the median."
        blocks.append({"type": "grid", "cols": len(charts), "blocks": charts})
    if not ranges["model_calls"]:
        blocks.append({"type": "text", "text": "Model calls were not recorded for these runs, so their spread is not shown."})
    return blocks


def _noise_blocks(mets: list[dict], subject: str, rivals: list[str], per: dict) -> list[dict]:
    """The subject against each other agent, per task and per check, with every difference weighed against the
    run-to-run spread. Only where a task was run more than once on either side: with one run each there is no spread."""
    out = []
    pct = lambda x: "–" if x is None else f"{x:.0%}"  # noqa: E731
    runs = lambda n: f"{n} run{'s' if n != 1 else ''}"  # noqa: E731

    def verdict(delta, flag):
        if delta == 0:
            return {"tone": "muted", "label": "no difference", "sort": 0}
        if flag.startswith("within noise"):
            return {"tone": "muted", "label": flag.replace("within noise", "noise"), "sort": 0}
        if flag.startswith("beyond"):
            return {"tone": "good" if (delta or 0) > 0 else "bad", "label": flag, "sort": 2 if (delta or 0) > 0 else -2}
        return {"tone": "muted" if flag == "missing" else "warn", "label": "no runs on one side" if flag == "missing" else flag, "sort": 1}

    for rival in rivals:
        if not any(len(per.get((w, t), [])) > 1 for w in (subject, rival) for t in {m["task"] for m in mets}):
            continue
        data = reportmod.compare_mets(mets, rival, subject)
        rows = []
        for r in data["tasks"]:
            if not (r["n_a"] and r["n_b"]) or max(r["n_a"], r["n_b"]) < 2:
                continue
            delta = lambda d: "–" if d is None else "same" if d == 0 else f"{d * 100:+.0f} pts"  # noqa: E731
            rows.append({"what": r["task"], "kind": "task: did the run pass", "a": pct(r["pass_a"]), "an": runs(r["n_a"]), "b": pct(r["pass_b"]), "bn": runs(r["n_b"]),
                         "delta": delta(r["pass_delta"]), "verdict": verdict(r["pass_delta"], r["pass_flag"])})
            for c in r["checks"]:
                rows.append({"what": c["check"], "kind": f"check in {r['task']}", "a": pct(c["pass_a"]), "an": runs(c["n_a"]), "b": pct(c["pass_b"]), "bn": runs(c["n_b"]),
                             "delta": delta(c["delta"]), "verdict": verdict(c["delta"], c["flag"])})
        if not rows:
            continue
        left = data["left_out_not_comparable"]
        out.append({"type": "table", "title": f"Signal or noise · {subject} against {rival}", "search": False,
                    "caption": "Pass rates over every run of each side. A difference no bigger than the run-to-run spread is noise, whatever its size.",
                    "columns": [{"key": "what", "label": "Task or check", "lead": True, "sub": "kind"},
                                {"key": "verdict", "label": "Reading", "type": "status", "hint": "Spread is the larger of the two sides' standard deviations over their runs"},
                                {"key": "a", "label": rival, "sub": "an"}, {"key": "b", "label": subject, "sub": "bn"},
                                {"key": "delta", "label": "Difference", "hint": f"{subject} minus {rival}, in percentage points"}],
                    "rows": rows,
                    "note": (f"{len(left)} run{'s' if len(left) != 1 else ''} left out as not comparable (budget-exempt commands). " if left else "")
                            + "Spread is the larger of the two sides' sample standard deviations."})
    return out


EMAIL = re.compile(r"[A-Za-z0-9._%+-]+@([A-Za-z0-9-]+\.)+[A-Za-z]{2,}")
# git's "unable to auto-detect email address (got 'user@host.(none)')": not a real address, but it names a
# local account and machine, so it is masked like one.
# The same thing is often quoted cut short: 'user@host.', 'user@host...' or 'user@host…'.
LOCAL_ID = re.compile(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9-]+(\.[A-Za-z0-9-]+)*(\.\(none\)|(\.+|…)(?=['\"`)\]\s,;]|$))")
SAFE_DOMAINS = ("anthropic.com", "hypercube.local", "example.com", "example.org", "example.net", "users.noreply.github.com")


def redact(spec: dict, extra: list[str] | None = None) -> tuple[dict, int]:
    """Mask email addresses (an agent may commit with its operator's real address) and any extra strings
    (HC_REDACT, comma-separated) everywhere in the spec. Returns the new spec and how many masks were made."""
    extra = [x for x in (extra or []) if x]
    count = 0

    def mask(text: str) -> str:
        nonlocal count
        def one(mt):
            nonlocal count
            domain = mt.group(0).rsplit("@", 1)[1].lower()
            if any(domain == d or domain.endswith("." + d) for d in SAFE_DOMAINS):
                return mt.group(0)
            count += 1
            return "[email]"
        text = EMAIL.sub(one, text)
        text, n = LOCAL_ID.subn("[email]", text)
        count += n
        text = re.sub(r"\[email\](\.{2,}|…)", "[email]", text)   # an address that was quoted cut short
        for x in extra:
            n = text.count(x)
            if n:
                count += n
                text = text.replace(x, "[redacted]")
        return text

    def walk(v):
        if isinstance(v, str):
            return v if re.match(r"data:image/[\w.+-]+;base64,[A-Za-z0-9+/=]*$", v) else mask(v)
        if isinstance(v, list):
            return [walk(x) for x in v]
        if isinstance(v, dict):
            return {mask(k) if isinstance(k, str) else k: walk(x) for k, x in v.items()}  # labels can be keys
        return v

    return walk(spec), count


def write(mets: list[dict], out: Path, subject: str | None = None, title: str | None = None, summary: str | None = None,
          redacted: bool = True) -> dict:
    spec = eval_spec(mets, subject, title, summary)
    if redacted:
        spec, n = redact(spec, os.environ.get("HC_REDACT", "").split(","))
    Path(out).write_text(reportkit.build(spec), encoding="utf-8")
    if redacted:
        spec["_redactions"] = n
    return spec
