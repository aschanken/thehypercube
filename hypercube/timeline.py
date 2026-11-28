"""`hypercube timeline <run_dir>`: grade a run at every N-th checkpoint, then narrow each change down to the exact
checkpoint (by bisection), and say per check when it first passed, when it last changed and which command broke
it. Writes runs/<id>/timeline.json; each point graded is also kept under runs/<id>/regrade/."""

from __future__ import annotations

import json
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from .regrade import checkpoint_points, regrade
from .trace import read_events


def _events(run_dir: Path) -> dict[int, dict]:
    return {e["seq"]: e for e in read_events(Path(run_dir) / "trace.jsonl") if "seq" in e}


def build(run_dir: Path, every: int = 1, refine: bool = True, parallel: int = 1, say=print) -> dict:
    run_dir = Path(run_dir)
    points = [p for p in checkpoint_points(run_dir)]
    if not points:
        raise FileNotFoundError(f"{run_dir} has no checkpoints (run it with --checkpoints)")
    last_ok = next((p["n"] for p in points if p.get("full")), points[-1]["n"])
    points = [p for p in points if p["n"] <= last_ok]
    by_n = {p["n"]: p for p in points}
    ns = sorted(by_n)
    graded: dict[int, dict] = {}

    def grade(n: int) -> None:
        if n in graded:
            return
        r = regrade(run_dir, n=n, out_dir=run_dir / "regrade" / f"at-{by_n[n]['seq']}")
        graded[n] = r["info"]
        say(f"  checkpoint {n:>4} (seq {by_n[n]['seq']}): score {r['info']['score']}"
            + ("" if r["info"]["passed"] is None else (" PASS" if r["info"]["passed"] else " fail")))

    sample = sorted(set(ns[::max(1, every)]) | {ns[-1]})
    say(f"grading {len(sample)} of {len(ns)} checkpoints" + (" (then narrowing each change down)" if refine else ""))
    if parallel > 1:
        with ThreadPoolExecutor(max_workers=parallel) as pool:
            list(pool.map(grade, sample))
    else:
        for n in sample:
            grade(n)
    if refine:
        # Narrow every change between two sampled points to the first checkpoint where it shows.
        changed = True
        while changed:
            changed = False
            done = sorted(graded)
            for a, b in zip(done, done[1:]):
                i, j = ns.index(a), ns.index(b)
                if j - i > 1 and graded[a]["checks"] != graded[b]["checks"]:
                    grade(ns[(i + j) // 2])
                    changed = True
    return summarize(run_dir, graded, by_n, every, refine)


def _status(c: dict | None) -> str:
    if not c:
        return "-"
    return "skip" if c.get("skipped") else ("pass" if c.get("passed") else "fail")


def summarize(run_dir: Path, graded: dict[int, dict], by_n: dict[int, dict], every: int, refine: bool) -> dict:
    ev = _events(run_dir)
    ns = sorted(graded)
    ids = list(graded[ns[0]]["checks"]) if ns else []

    def cmd(seq):
        e = ev.get(seq) or {}
        d = e.get("data") or {}
        return {"seq": seq, "cmd": d.get("cmd") or (f"[write {d.get('path')}]" if e.get("kind") == "file.write" else None),
                "phase": e.get("phase")}

    checks = {}
    for cid in ids:
        series = [(n, _status(graded[n]["checks"].get(cid))) for n in ns]
        first_pass = next((n for n, s in series if s == "pass"), None)
        changes = [(prev[0], cur[0], prev[1], cur[1]) for prev, cur in zip(series, series[1:]) if prev[1] != cur[1]]
        breaks = [c for c in changes if c[2] == "pass" and c[3] == "fail"]
        exact = lambda a, b: refine and sorted(by_n).index(b) - sorted(by_n).index(a) == 1  # noqa: E731
        row = {"final": series[-1][1] if series else None,
               "first_pass": None if first_pass is None else {**cmd(by_n[first_pass]["seq"]), "n": first_pass},
               "last_change": None if not changes else {**cmd(by_n[changes[-1][1]]["seq"]), "n": changes[-1][1],
                                                         "to": changes[-1][3], "exact": exact(changes[-1][0], changes[-1][1])},
               "broke": [{**cmd(by_n[b]["seq"]), "n": b, "exact": exact(a, b)} for a, b, _, _ in breaks],
               "series": series}
        checks[cid] = row
    data = {"run": str(run_dir.name), "every": every, "refined": refine, "graded": len(ns),
            "checkpoints": len(by_n), "points": [{"n": n, "seq": by_n[n]["seq"], "phase": graded[n].get("phase"),
                                                   "torn": graded[n].get("torn") or [],
                                                   "later_actions": graded[n].get("later_actions") or [],
                                                   "score": graded[n]["score"], "passed": graded[n]["passed"],
                                                   "checks": {k: _status(v) for k, v in graded[n]["checks"].items()}}
                                                  for n in ns],
            "checks": checks}
    (run_dir / "timeline.json").write_text(json.dumps(data, indent=1))
    return data


def _short(s, n=70) -> str:
    s = " ".join(str(s or "").split())
    return s if len(s) <= n else s[: n - 1] + "…"


def render_summary(data: dict) -> str:
    out = [f"  graded {data['graded']} of {data['checkpoints']} checkpoints (every {data['every']}"
           + (", changes narrowed to the exact checkpoint)" if data["refined"] else ")")]
    for cid, c in data["checks"].items():
        fp = c["first_pass"]
        line = f"  {cid:<18} now {c['final']:<4}  first passed " + (f"at seq {fp['seq']}" if fp else "never")
        if c["last_change"]:
            lc = c["last_change"]
            line += f"; last changed at seq {lc['seq']}" + ("" if lc["exact"] else " (or just before)")
        out.append(line)
        for b in c["broke"]:
            out.append(f"      broken at seq {b['seq']}" + ("" if b["exact"] else " (or just before)")
                       + (f" in \"{_short(b['phase'], 40)}\"" if b.get("phase") else "") + f": {_short(b['cmd'])}")
    return "\n".join(out)


def render(data: dict) -> str:
    ids = list(data["checks"])
    head = f"{'seq':>6}  {'score':>5}  " + "  ".join(f"{c[:10]:<10}" for c in ids) + "  phase"
    rows = [head, "-" * len(head)]
    for p in data["points"]:
        mark = ("*" if p.get("torn") else "") + ("+" if p.get("later_actions") else "")
        rows.append(f"{p['seq']:>6}{mark:<2}{p['score'] if p['score'] is not None else '-':>5}  "
                    + "  ".join(f"{p['checks'].get(c, '-'):<10}" for c in ids) + f"  {_short(p.get('phase'), 40)}")
    foot = ("\n  * files changed while this checkpoint was copied; they may be half-written"
            if any(p.get("torn") for p in data["points"]) else "") \
        + ("\n  + taken while the agent worked on: later actions may be in it (regrade.json names them)"
           if any(p.get("later_actions") for p in data["points"]) else "")
    return "\n".join(rows) + foot + "\n\n" + render_summary(data)
