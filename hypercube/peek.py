"""`hypercube peek <run_dir>`: one run as a harness developer reads it. Where the command budget went (by tag),
what was repeated, model calls and their time against command time, phases, and for every failed check what
the grader asserted, expected and saw, the task rule it enforces and the last command that touched its files."""

from __future__ import annotations

import json
from pathlib import Path

from . import metrics as metricsmod
from .blame import last_touch
from .grading import check_reads
from .trace import read_events


def _short(s, n=110) -> str:
    s = " ".join(str(s if s is not None else "").split())
    return s if len(s) <= n else s[: n - 1] + "…"


def _val(v, n=600) -> str:
    if v is None:
        return "-"
    if not isinstance(v, str):
        v = json.dumps(v, default=str)
    return v if len(v) <= n else v[:n] + f"… [{len(v) - n} more characters]"


def _task_checks(task_id: str | None) -> dict:
    try:
        from . import task as taskmod
        return {c["id"]: c for c in taskmod.load(task_id).grading["checks"]} if task_id else {}
    except Exception:  # the task may have changed or gone since the run
        return {}


def check_forensics(run_dir: Path, check: dict, spec: dict, trace: list[dict]) -> dict:
    """What the grader's detail and the task say about one check: `failure` (the grader's own record, `{}` when it
    kept none), the task `rule` it enforces and the `touch` (the last agent command that changed what it reads;
    the grader's own when it recorded one, else worked out by blame). Shared by `peek` and the control room."""
    f = check.get("failure") or {}
    touch = f.get("last_touch") if f else last_touch(run_dir, check_reads(spec) if spec else [], trace)
    return {"failure": f, "rule": f.get("rule") or spec.get("rule"), "touch": touch}


def render(run_dir: Path, show_output: bool = False) -> str:
    run_dir = Path(run_dir)
    m = metricsmod.load(run_dir, recompute=True)
    if not m:
        return f"{run_dir}: no metrics (is it a run folder?)"
    man = json.loads((run_dir / "manifest.json").read_text())
    grades = json.loads((run_dir / "grades.json").read_text()) if (run_dir / "grades.json").exists() else {}
    trace = read_events(run_dir / "trace.jsonl")
    o, a, t, md = m["outcome"], m["actions"], m["time"], m["model"]
    limit = (man.get("limits") or {}).get("max_commands")
    out = [f"# {m['run_id']}",
           f"task {m['task']} · {'PASS' if o['passed'] else 'FAIL'} score {o['score']} · {o['failure_class']}"
           + ("" if o.get("comparable", True) else " · NOT COMPARABLE (budget-exempt tags: "
              + ", ".join((man.get("diagnostics") or {}).get("budget_exempt_tags", [])) + ")")]
    if man.get("diagnostics"):
        out.append("diagnostics " + ", ".join(f"{k}={v}" for k, v in man["diagnostics"].items()))

    # ---- budget
    # a console agent's own file writes are actions, never commands: "counted" leaves them out
    counted = a.get("counted", a["total"] - (a.get("exempt") or 0))
    out.append(f"\n## Commands  {counted}" + (f" of {limit}" if limit else "") + " counted"
               + (f", {a['exempt']} exempt" if a.get("exempt") else ""))
    for tag, row in (a.get("by_tag") or {}).items():
        share = row["commands"] / a["total"] if a["total"] else 0
        out.append(f"  {tag:<16} {row['commands']:>5}  {share:>4.0%}  failed {row['failed']:<4} {row['seconds']:>8.1f}s"
                   + ("   (untagged: the agent's own work)" if tag == "agent" else ""))
    sy = a.get("driver_syncs")
    if sy:
        out.append(f"  {'driver syncs':<16} {sy['count']:>5}  free  failed {sy.get('failed', 0):<4} {sy.get('seconds', 0):>8.1f}s"
                   f"   (hc-sync snapshots, {sy.get('mb', 0):g} MB; not counted)")
    ex = a.get("budget_exhausted")
    if ex:
        out.append(f"  BUDGET SPENT after trace seq {ex['seq']} ({ex.get('at_s')}s in); "
                   f"{ex.get('refused', '?')} later command(s) refused with \"command budget spent\"")
    if a.get("top_repeats"):
        out.append("\n## Most repeated identical commands")
        for r in a["top_repeats"]:
            out.append(f"  {r['count']:>4}×  [{r['tag']}] {_short(r['cmd'])}")

    # ---- time and model
    out.append("\n## Time")
    out.append(f"  agent {t['agent_s']}s · in commands {t['in_commands_s']}s · between commands {t['between_commands_s']}s")
    if t.get("in_model_s") is not None:
        out.append(f"  in model calls {t['in_model_s']}s"
                   + (f" ({md.get('calls')} calls, {md.get('errors', 0)} errors)" if md.get("calls") is not None else ""))
    else:
        out.append("  in model calls: not measured (run with --model-log to record it); the time between commands "
                   "is its upper bound")
    if md.get("by_model_tag"):
        out.append("\n## Model calls by tag")
        for tag, row in md["by_model_tag"].items():
            out.append(f"  {tag:<16} {row['calls']:>5} calls  in {row['tokens_in']:>8}  out {row['tokens_out']:>7}  "
                       f"{row['seconds']:>8.1f}s" + (f"  errors {row['errors']}" if row.get("errors") else ""))

    if a.get("by_phase"):
        out.append("\n## Phases (the agent's status lines)")
        for ph, row in a["by_phase"].items():
            out.append(f"  {row['commands']:>5} cmds {row['seconds']:>8.1f}s  {_short(ph, 80)}")

    # ---- checkpoints and timeline
    idx = run_dir / "checkpoints" / "index.jsonl"
    if idx.exists():
        n = sum(1 for _ in idx.open())
        size = sum(p.stat().st_size for p in (run_dir / "checkpoints").rglob("*") if p.is_file())
        out.append(f"\n## Checkpoints  {n} kept, {size / 1e6:.1f} MB · hypercube regrade {run_dir} --at <seq>")
    tl = run_dir / "timeline.json"
    if tl.exists():
        from .timeline import render_summary
        out.append("\n## Timeline\n" + render_summary(json.loads(tl.read_text())))

    # ---- failed checks
    task_checks = _task_checks(m["task"])
    failed = [c for c in grades.get("checks", []) if not c.get("passed") and not c.get("skipped")]
    if failed:
        out.append("\n## Failed checks")
    for c in failed:
        spec = task_checks.get(c["id"], {})
        forensics = check_forensics(run_dir, c, spec, trace)
        f = forensics["failure"]
        tag = "required" if c.get("required") else (f"weight {c.get('weight')}" if c.get("weight") else
                                                    f"penalty {c.get('penalty')}")
        out.append(f"\n  ✗ {c['id']} ({tag}, score {c.get('score')}): {c.get('title') or ''}")
        rule = forensics["rule"]
        if rule:
            out.append(f"    rule      \"{rule}\"")
        if f:
            out.append(f"    expected  {_val(f.get('expected'))}")
            out.append(f"    actual    {_val(f.get('actual'))}")
            for x in (f.get("failures") or [])[:5]:
                out.append(f"    test      {x['test']}: {_short(x.get('message'), 200)}")
        else:
            out.append(f"    detail    {_val(c.get('detail'))}")
            out.append("    (run with --grader-detail for the grader's full assertion, expected and actual)")
        touch = forensics["touch"]
        if touch:
            out.append(f"    touched   last by seq {touch['seq']} [{touch['how']}]"
                       + (f" in phase \"{_short(touch['phase'], 60)}\"" if touch.get("phase") else "")
                       + f": {_short(touch.get('cmd'), 90)}")
        if show_output:
            for k in ("stdout", "stderr"):
                if f.get(k):
                    out.append(f"    --- {k} ---\n" + "\n".join("    " + x for x in f[k].rstrip().splitlines()[-60:]))

    rules = [(cid, s["rule"]) for cid, s in task_checks.items() if s.get("rule")]
    if rules:
        out.append("\n## Rules in the prompt that checks enforce")
        for cid, rule in rules:
            res = next((c for c in grades.get("checks", []) if c["id"] == cid), {})
            mark = "-" if not res else ("✓" if res.get("passed") else ("·" if res.get("skipped") else "✗"))
            out.append(f"  {mark} {cid:<18} \"{rule}\"")
    return "\n".join(out)
