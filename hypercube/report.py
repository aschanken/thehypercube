"""Roll runs up into a results table, and replay a single run's trace."""

from __future__ import annotations

import csv
import re
import io
import json
import math
import statistics
from collections import Counter, defaultdict
from pathlib import Path

from . import metrics as metricsmod
from . import modellog
from .trace import read_events


def agent_key(m: dict) -> str:
    a = m.get("agent", {})
    return a.get("model") or a.get("command") or a.get("adapter", "?")


def short_agent(met: dict) -> str:
    a = met.get("agent") or {}
    if a.get("model"):
        return a["model"]
    cmd = a.get("command")
    if cmd:
        words = [w for w in re.split(r"\s+|&&", cmd) if w and w != "cd" and "{" not in w]
        model = re.search(r"--model[ =](\S+)", cmd)
        return (words[0] if words else "command") + (f" {model.group(1)}" if model else "")
    return a.get("adapter", "?")


def who(met: dict) -> str:
    """What a run is grouped under: its label if it has one, else the agent. Baselines keep their adapter."""
    adapter = (met.get("agent") or {}).get("adapter")
    if adapter in ("noop", "reference", "decoy"):
        return f"{met['label']}/{adapter}" if met.get("label") else adapter
    return met.get("label") or short_agent(met)


def all_metrics(runs_dir: Path, recompute: bool = False, label: str | None = None,
                include_baselines: bool = False) -> list[dict]:
    out = []
    for mf in sorted(runs_dir.glob("*/manifest.json")):
        try:
            if json.loads(mf.read_text()).get("stopped"):
                continue  # a run someone stopped says nothing about the agent
        except (OSError, ValueError):
            continue
        met = metricsmod.load(mf.parent, recompute)
        if not met:
            continue
        if label and met.get("label") != label:
            continue
        if not include_baselines and not label and ((met.get("agent") or {}).get("adapter") in ("noop", "reference", "decoy")
                                                    or met.get("label") == "preset-check"):   # a preset's smoke check
            continue
        met["_dir"] = str(mf.parent)
        out.append(met)
    return out


def _med(xs):
    xs = [x for x in xs if isinstance(x, (int, float))]
    return statistics.median(xs) if xs else None


def _fmt(x, nd=0):
    if x is None:
        return "-"
    if isinstance(x, float):
        return f"{x:.{nd}f}"
    return str(x)


def spread(xs) -> dict | None:
    """median, min, max and sample sd of the numbers in xs (None when there are none)."""
    xs = [x for x in xs if isinstance(x, (int, float)) and not isinstance(x, bool)]
    if not xs:
        return None
    return {"median": round(statistics.median(xs), 3), "min": round(min(xs), 3), "max": round(max(xs), 3),
            "sd": round(statistics.stdev(xs), 3) if len(xs) > 1 else None, "n": len(xs)}


def model_calls(m: dict):
    md = m.get("model") or {}
    return md.get("calls") if md.get("calls") is not None else (md.get("requests") or None)


def check_rates(ms: list[dict]) -> dict:
    """Per check: runs where it was graded, and the share of them where it passed."""
    out: dict[str, dict] = {}
    for m in ms:
        for cid, score in (m["outcome"].get("checks") or {}).items():
            row = out.setdefault(cid, {"n": 0, "passed": 0})
            if score is not None:
                row["n"] += 1
                row["passed"] += 1 if score >= 0.999 else 0
    return {k: {**v, "rate": round(v["passed"] / v["n"], 3) if v["n"] else None} for k, v in out.items()}


def aggregate(mets: list[dict], by: str = "task") -> list[dict]:
    """One row per (who, task) or per who. pass@k: any of k runs passed; pass^k: all of them did."""
    groups: dict[tuple, list[dict]] = defaultdict(list)
    for m in mets:
        key = (who(m), m["task"]) if by == "task" else (who(m),)
        groups[key].append(m)
    rows = []
    for key, ms in sorted(groups.items()):
        n = len(ms)
        scores = [m["outcome"]["score"] or 0 for m in ms]
        passes = [m["outcome"]["passed"] for m in ms]
        costs = [m["model"]["cost_usd"] for m in ms if m["model"]["cost_usd"] is not None]
        fcls = Counter(m["outcome"]["failure_class"] for m in ms if not m["outcome"]["passed"])
        tasks = {m["task"] for m in ms}
        rows.append({
            "who": key[0], **({"task": key[1]} if by == "task" else {"tasks": len(tasks)}),
            "runs": n, "pass_rate": round(sum(passes) / n, 3),
            "pass_at_k": (any(passes) if by == "task" else round(
                sum(any(m["outcome"]["passed"] for m in ms if m["task"] == t) for t in tasks) / len(tasks), 3)),
            "pass_all_k": (all(passes) if by == "task" else round(
                sum(all(m["outcome"]["passed"] for m in ms if m["task"] == t) for t in tasks) / len(tasks), 3)),
            "score_mean": round(statistics.fmean(scores), 3),
            "score_sd": round(statistics.stdev(scores), 3) if n > 1 else 0.0,
            "agent_min_median": round((_med([m["time"]["agent_s"] for m in ms]) or 0) / 60, 2),
            "actions_median": _med([m["actions"]["total"] for m in ms]),
            "fail_rate_median": _med([m["actions"]["fail_rate"] for m in ms]),
            "test_runs_median": _med([m["actions"]["test_runs"] for m in ms]),
            "think_share_median": _med([(m["time"]["between_commands_s"] / m["time"]["agent_s"]) if m["time"]["agent_s"] else None
                                        for m in ms]),
            "tokens_median": _med([m["model"]["total_tokens"] for m in ms]),
            "fresh_tokens_median": _med([m["model"]["fresh_tokens"] for m in ms]),
            "output_tokens_median": _med([m["model"]["output"] for m in ms]),
            "cache_hit_median": _med([m["model"]["cache_hit_rate"] for m in ms]),
            "cost_total_usd": round(sum(costs), 4) if costs else None,
            "loops": sum(1 for m in ms if m["actions"]["longest_repeat_run"] >= 5),
            "failures": dict(fcls.most_common()),
            "not_comparable": sum(1 for m in ms if not m["outcome"].get("comparable", True)),
            "checks": check_rates(ms) if by == "task" else None,
            "spread": {"minutes": spread([(m["time"]["agent_s"] or 0) / 60 for m in ms]),
                       "model_calls": spread([model_calls(m) for m in ms]),
                       "commands": spread([m["actions"]["total"] for m in ms])},
        })
    return rows


COLUMNS = [("who", "who", 0), ("task", "task", 0), ("tasks", "tasks", 0), ("runs", "runs", 0), ("pass_rate", "pass", 2),
           ("pass_at_k", "pass@k", 2), ("pass_all_k", "pass^k", 2), ("score_mean", "score", 2), ("score_sd", "±", 2),
           ("agent_min_median", "min", 1), ("actions_median", "actions", 0), ("fail_rate_median", "cmd fail", 2),
           ("test_runs_median", "tests", 0), ("think_share_median", "think", 2), ("fresh_tokens_median", "fresh tok", 0), ("tokens_median", "all tok", 0),
           ("cost_total_usd", "cost $", 3), ("failures", "failures", 0)]


def render(rows: list[dict], fmt: str = "text") -> str:
    if fmt == "json":
        return json.dumps(rows, indent=1, default=str)
    cols = [c for c in COLUMNS if rows and c[0] in rows[0]]
    head = [c[1] for c in cols]
    body = []
    for r in rows:
        line = []
        for k, _, nd in cols:
            v = r.get(k)
            if isinstance(v, bool):
                v = "yes" if v else "no"
            elif isinstance(v, dict):
                v = ", ".join(f"{a} {b}" for a, b in v.items()) or "-"
            line.append(_fmt(v, nd))
        body.append(line)
    if fmt == "csv":
        buf = io.StringIO()
        w = csv.writer(buf)
        w.writerow([c[0] for c in cols])
        w.writerows([[r.get(k) if not isinstance(r.get(k), dict) else json.dumps(r.get(k)) for k, _, _ in cols] for r in rows])
        return buf.getvalue()
    if fmt == "md":
        out = ["| " + " | ".join(head) + " |", "|" + "---|" * len(head)]
        out += ["| " + " | ".join(r) + " |" for r in body]
        return "\n".join(out)
    widths = [max(len(x) for x in col) for col in zip(head, *body)] if body else [len(h) for h in head]
    line = lambda r: "  ".join(c.ljust(w) for c, w in zip(r, widths))  # noqa: E731
    return "\n".join([line(head), line(["-" * w for w in widths]), *map(line, body)])


def table(runs_dir: Path, fmt: str = "text", by: str = "task", label: str | None = None,
          recompute: bool = False, baselines: bool = False) -> str:
    return render(aggregate(all_metrics(runs_dir, recompute, label, baselines), by), fmt)


def spread_within(groups) -> tuple[float | None, int]:
    """Run-to-run spread of repeated attempts, and its degrees of freedom: the sample standard deviation within each
    group (one room's attempts), pooled over the groups. For one group it is that group's sample sd; a group of one
    attempt says nothing about spread and adds nothing. (None, 0) when no group has two attempts."""
    gs = [[x for x in g if isinstance(x, (int, float)) and not isinstance(x, bool)] for g in groups]
    gs = [g for g in gs if len(g) > 1]
    dof = sum(len(g) - 1 for g in gs)
    if not dof:
        return None, 0
    if len(gs) == 1:
        return statistics.stdev(gs[0]), dof
    return math.sqrt(math.fsum(statistics.variance(g) * (len(g) - 1) for g in gs) / dof), dof


def noise(pa, pb, groups_a, groups_b) -> dict:
    """Is the difference between A and B (pb - pa) smaller than the run-to-run spread? The spread is the larger of the
    two sides' `spread_within` over their attempts, grouped by room. `verdict` is "noise" when the difference is no
    bigger than it, "signal" when it is, None when a side has no value (`why` "missing") or no room it tried twice
    (`why` "one run")."""
    out = {"delta": None, "verdict": None, "why": "missing", "spread": None, "spread_a": None, "spread_b": None, "dof_a": 0, "dof_b": 0}
    if pa is None or pb is None:
        return out
    (sa, na), (sb, nb) = spread_within(groups_a), spread_within(groups_b)
    out.update(delta=round(pb - pa, 3), spread_a=sa, spread_b=sb, dof_a=na, dof_b=nb, why="one run")
    if sa is None or sb is None:
        return out
    sd = max(sa, sb)
    out.update(spread=sd, why=None, verdict="noise" if abs(out["delta"]) <= sd + 1e-9 else "signal")
    return out


def _noise(pa, pb, na: int, nb: int, values_a: list, values_b: list) -> tuple[float | None, str]:
    """`noise` for one task, as `hypercube compare` words it."""
    n = noise(pa, pb, [values_a], [values_b])
    if n["why"] == "missing":
        return None, "missing"
    if n["why"] == "one run":
        return n["delta"], "one run: can't tell"
    if n["verdict"] == "noise":
        return n["delta"], f"within noise (spread {n['spread']:.2f})"
    return n["delta"], f"beyond spread ({n['spread']:.2f})"


def compare_data(runs_dir: Path, a: str, b: str, include_not_comparable: bool = False) -> dict:
    """Per task and per check, A against B, with run counts and a noise flag on every difference."""
    return compare_mets(all_metrics(runs_dir, include_baselines=True), a, b, include_not_comparable)


def compare_mets(mets: list[dict], a: str, b: str, include_not_comparable: bool = False) -> dict:
    """compare_data for metrics already loaded (the HTML report has them in hand)."""
    skipped = [m["run_id"] for m in mets if who(m) in (a, b) and not m["outcome"].get("comparable", True)]
    if not include_not_comparable:
        mets = [m for m in mets if m["outcome"].get("comparable", True)]
    groups: dict[tuple, list[dict]] = defaultdict(list)
    for m in mets:
        if who(m) in (a, b):
            groups[(who(m), m["task"])].append(m)
    tasks = sorted({t for _, t in groups})
    rows = []
    for t in tasks:
        ma, mb = groups.get((a, t), []), groups.get((b, t), [])
        pa = [1.0 if m["outcome"]["passed"] else 0.0 for m in ma]
        pb = [1.0 if m["outcome"]["passed"] else 0.0 for m in mb]
        rate = lambda xs: round(sum(xs) / len(xs), 3) if xs else None  # noqa: E731
        d, flag = _noise(rate(pa), rate(pb), len(ma), len(mb), pa, pb)
        sa = [m["outcome"]["score"] or 0 for m in ma]
        sb = [m["outcome"]["score"] or 0 for m in mb]
        sd, sflag = _noise(round(statistics.fmean(sa), 3) if sa else None, round(statistics.fmean(sb), 3) if sb else None,
                           len(ma), len(mb), sa, sb)
        checks = []
        for cid in sorted({c for m in ma + mb for c in (m["outcome"].get("checks") or {})}):
            va = [1.0 if (m["outcome"]["checks"].get(cid) or 0) >= 0.999 else 0.0 for m in ma
                  if m["outcome"]["checks"].get(cid) is not None]
            vb = [1.0 if (m["outcome"]["checks"].get(cid) or 0) >= 0.999 else 0.0 for m in mb
                  if m["outcome"]["checks"].get(cid) is not None]
            cd, cflag = _noise(rate(va), rate(vb), len(va), len(vb), va, vb)
            checks.append({"check": cid, "n_a": len(va), "n_b": len(vb), "pass_a": rate(va), "pass_b": rate(vb),
                           "delta": cd, "flag": cflag})
        med = lambda ms, f: _med([f(m) for m in ms])  # noqa: E731
        rows.append({"task": t, "n_a": len(ma), "n_b": len(mb), "pass_a": rate(pa), "pass_b": rate(pb),
                     "pass_delta": d, "pass_flag": flag,
                     "score_a": round(statistics.fmean(sa), 3) if sa else None,
                     "score_b": round(statistics.fmean(sb), 3) if sb else None, "score_delta": sd, "score_flag": sflag,
                     "min_a": med(ma, lambda m: round((m["time"]["agent_s"] or 0) / 60, 2)),
                     "min_b": med(mb, lambda m: round((m["time"]["agent_s"] or 0) / 60, 2)),
                     "tokens_a": med(ma, lambda m: m["model"]["total_tokens"]),
                     "tokens_b": med(mb, lambda m: m["model"]["total_tokens"]),
                     "actions_a": med(ma, lambda m: m["actions"]["total"]),
                     "actions_b": med(mb, lambda m: m["actions"]["total"]),
                     "checks": checks})
    return {"a": a, "b": b, "tasks": rows, "left_out_not_comparable": [] if include_not_comparable else skipped}


def compare(runs_dir: Path, a: str, b: str, fmt: str = "text", include_not_comparable: bool = False) -> str:
    """Per task and per check, side by side: two labels (or agents), with run counts and noise flags."""
    data = compare_data(runs_dir, a, b, include_not_comparable)
    if fmt == "json":
        return json.dumps(data["tasks"], indent=1)
    def f(x):
        if x is None:
            return "-"
        if isinstance(x, float) and x > 1 and x.is_integer():
            return str(int(x))  # a median count
        return f"{x:.2f}" if isinstance(x, float) else str(x)
    sign = lambda x: "-" if x is None else f"{x:+.2f}"  # noqa: E731
    out = [f"A = {a}\nB = {b}", "pass rates are A → B (runs); a difference no bigger than the run-to-run spread is "
                                 "flagged \"within noise\""]
    for r in data["tasks"]:
        out.append(f"\n{r['task']}  pass {f(r['pass_a'])} → {f(r['pass_b'])} ({r['n_a']} vs {r['n_b']} runs) "
                   f"{sign(r['pass_delta'])}  {r['pass_flag']}")
        out.append(f"  score {f(r['score_a'])} → {f(r['score_b'])} {sign(r['score_delta'])}  {r['score_flag']} · "
                   f"minutes {f(r['min_a'])} → {f(r['min_b'])} · commands {f(r['actions_a'])} → {f(r['actions_b'])}")
        for c in r["checks"]:
            if c["pass_a"] == c["pass_b"] and c["flag"] != "missing":
                continue  # the same on both sides: nothing to say
            out.append(f"    {c['check']:<20} {f(c['pass_a'])} → {f(c['pass_b'])} ({c['n_a']} vs {c['n_b']}) "
                       f"{sign(c['delta'])}  {c['flag']}")
    if data["left_out_not_comparable"]:
        out.append(f"\nleft out {len(data['left_out_not_comparable'])} runs marked not comparable "
                   "(--budget-exempt-tag); --include-not-comparable keeps them")
    return "\n".join(out)


def spread_report(runs_dir: Path, label: str | None = None, fmt: str = "text", baselines: bool = False) -> str:
    """Per task: how sure a result is. Pass rate, per-check pass rate, and the spread of minutes, model calls and
    commands over repeated runs (`hypercube run --repeat N`)."""
    rows = aggregate(all_metrics(runs_dir, label=label, include_baselines=baselines), "task")
    if fmt == "json":
        return json.dumps(rows, indent=1, default=str)
    sp = lambda d: "-" if not d else (f"{d['median']:g} [{d['min']:g}–{d['max']:g}]"  # noqa: E731
                                      + (f" sd {d['sd']:g}" if d.get("sd") is not None else ""))
    out = []
    for r in rows:
        out.append(f"{r['who']}  {r['task']}  {r['runs']} run(s)  pass {r['pass_rate']:.2f}"
                   + (f"  ({r['not_comparable']} not comparable)" if r.get("not_comparable") else ""))
        out.append(f"  minutes {sp(r['spread']['minutes'])} · model calls {sp(r['spread']['model_calls'])} · "
                   f"commands {sp(r['spread']['commands'])}")
        for cid, c in (r.get("checks") or {}).items():
            rate = "-" if c["rate"] is None else f"{c['rate']:.2f}"
            out.append(f"    {cid:<20} {rate}  ({c['passed']}/{c['n']})")
    return "\n".join(out) if out else "no runs"


def export(runs_dir: Path, path: Path, recompute: bool = False) -> int:
    """Every run, every metric, one row each (CSV or JSONL by extension) for pandas, DuckDB or a spreadsheet."""
    mets = all_metrics(runs_dir, recompute, include_baselines=True)
    rows = [metricsmod.flat({k: v for k, v in m.items() if k != "_dir"}) for m in mets]
    if str(path).endswith(".jsonl"):
        path.write_text("".join(json.dumps(r, default=str) + "\n" for r in rows))
    else:
        keys = sorted({k for r in rows for k in r})
        with open(path, "w", newline="") as fh:
            w = csv.DictWriter(fh, fieldnames=keys)
            w.writeheader()
            w.writerows(rows)
    return len(rows)


def _dashes(v):
    """Every missing value shown as "-", without touching strings that merely contain "null" (`>/dev/null`)."""
    if isinstance(v, dict):
        return {k: _dashes(x) for k, x in v.items()}
    if isinstance(v, list):
        return [_dashes(x) for x in v]
    return "-" if v is None else v


def show(run_dir: Path, recompute: bool = False) -> str:
    """One run's metrics, readable."""
    m = metricsmod.load(run_dir, recompute)
    if not m:
        return f"no metrics for {run_dir}"
    m = _dashes(m)
    o, t, a, md, c = m["outcome"], m["time"], m["actions"], m["model"], m["changes"]
    lines = [f"{m['run_id']}  task={m['task']}  who={who(m)}",
             f"outcome   {'PASS' if o['passed'] else 'FAIL'} score={o['score']} class={o['failure_class']}"
             + (f" required failed={o['required_failed']}" if o['required_failed'] else "")
             + (f" points lost={o['points_lost']}" if o['points_lost'] else ""),
             f"time      agent {t['agent_s']}s of {t['budget_s']}s; first action {t['first_action_s']}s, first write "
             f"{t['first_write_s']}s, last write {t['last_write_s']}s, first test {t['first_test_s']}s, first passing test "
             f"{t['first_test_pass_s']}s; in commands {t['in_commands_s']}s, between {t['between_commands_s']}s, long gaps {t['long_gaps']} ({t['long_gaps_s']}s)",
             f"actions   {a['total']} ({a['exec']} exec, {a['read']} read, {a['write']} write); kinds {a['by_kind']}; failed "
             f"{a['failed']} (rate {a['fail_rate']}), timeouts {a['timeouts']}, repeats {a['repeats_in_a_row']} "
             f"(longest {a['longest_repeat_run']}), fail streak {a['longest_fail_streak']}, recoveries {a['recoveries']}, "
             f"tests {a['test_passes']}/{a['test_runs']} passed",
             f"model     {md['requests']} requests, in {md['input']} out {md['output']} cache r/w {md['cache_read']}/"
             f"{md['cache_write']} (hit {md['cache_hit_rate']}), cost {md['cost_usd']}, latency p50/p95 "
             f"{md['latency_p50_s']}/{md['latency_p95_s']}s, tools {md['tools'] or '-'} [{md['source']}]",
             f"changes   +{c['files_added']} ~{c['files_changed']} -{c['files_deleted']} files, +{c['lines_added']}/-"
             f"{c['lines_removed']} lines, rewrites {c['rewrites']}, left running {c['processes_left']} processes / "
             f"{c['ports_opened']} ports, generated files {c['generated_files']}, commands inside scripts {c['hidden_commands']}",
             f"resources {json.dumps(m['resources'])}",
             f"network   {m['network']}",
             f"efficiency {m['efficiency']}"]
    return "\n".join(lines)


def replay(run_dir: Path, show_output: bool = True, max_chars: int = 1200) -> str:
    out = []
    m = json.loads((run_dir / "manifest.json").read_text())
    out.append(f"# {m['run_id']}  task={m['task']['id']}  agent={agent_key(m)}  result={m.get('result')}")
    events = read_events(run_dir / "trace.jsonl")
    # console mode's walls see a command, not what it printed: the model log has that as the shell tool's result
    told = modellog.command_outputs(run_dir, events) if show_output else {}
    for e in events:
        d = e["data"]
        if e["kind"] == "exec.end" and e["source"] in ("agent", "reference"):
            out.append(f"\n$ {d['cmd']}    [{d['exit_code']} in {d['duration']}s, cwd {d['cwd']}]")
            if show_output:
                for stream in ("stdout", "stderr"):
                    txt = (d.get(stream) or "").rstrip()
                    if txt:
                        out.append(txt[:max_chars] + ("..." if len(txt) > max_chars else ""))
                txt = (told.get(e["seq"]) or "").rstrip()
                if txt:
                    out.append("[from the model log] " + txt[:max_chars] + ("..." if len(txt) > max_chars else ""))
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
