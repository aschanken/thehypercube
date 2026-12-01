"""Two arms of series, side by side: what `GET /api/compare` answers.

An arm is one or more series (campaigns), pooled. The headline is taken over the rooms both arms finished an
attempt in, so the arms are measured on the same rooms; an arm's own totals cover everything it ran.

Every headline difference is weighed, never guessed at:

- a figure each attempt has (pass, score, time, commands, misfires, tokens, cost) by the spread rule of
  `hypercube compare` (report.noise): the difference is noise when it is no bigger than the larger of the two arms'
  run-to-run spreads, the sample sd of attempts within a room pooled over the shared rooms. An arm with no room it
  tried twice has no spread, and gets no verdict.
- a count of rooms (`clean`, `any`) has one value per room and no run-to-run spread, so it is weighed by an exact
  McNemar test on the shared rooms the arms disagree on.

Only attempts that finished, were neither stopped nor lost, and are comparable are counted; what was left out, and
anything that makes the arms unlike, is said in `warnings`. A figure no attempt recorded is None.
"""

from __future__ import annotations

import statistics
from collections import Counter
from fractions import Fraction
from math import comb

from .. import report as reportmod
from . import subjects as subjectsmod

ALPHA = 0.05   # the McNemar test's significance level: the conventional one, stated in every verdict it gives
METRICS = ("pass_rate", "mean_score", "clean", "any", "median_agent_s", "mean_commands", "fail_rate", "tokens", "cost_usd")
# what one attempt contributes to a figure, how an arm's values are summed up, and what the figure is called
PER_ATTEMPT = {
    "pass_rate": (lambda r: 1.0 if r["passed"] else 0.0, statistics.fmean, "pass rate"),
    "mean_score": (lambda r: r["score"], statistics.fmean, "score"),
    "median_agent_s": (lambda r: r["agent_s"] if r["passed"] else None, statistics.median, "time in the room of attempts that passed"),
    "mean_commands": (lambda r: r["commands"], statistics.fmean, "commands"),
    "fail_rate": (lambda r: r["fail_rate"], statistics.fmean, "share of failed commands"),
    "tokens": (lambda r: r["tokens"] or None, statistics.fmean, "tokens per attempt"),      # 0 means not recorded, as in field.py
    "cost_usd": (lambda r: r["cost_usd"] or None, statistics.fmean, "cost per attempt"),
}
ROOM_LEVEL = {"clean": (all, "clean (every attempt passed)"), "any": (any, "passed at least once")}


class UnknownSeries(KeyError):
    def __init__(self, ids: list[str]):
        super().__init__(", ".join(ids))
        self.ids = ids


def _num(x) -> bool:
    return isinstance(x, (int, float)) and not isinstance(x, bool)


def _r(x, nd: int = 4):
    return None if x is None else round(x, nd)


def _say(x: float, sign: bool = False) -> str:
    t = f"{x:.3g}" if abs(x) < 1 else f"{x:,.1f}".rstrip("0").rstrip(".")
    return ("+" if sign and x > 0 else "") + t


def _list(xs) -> str:
    xs = [str(x) for x in xs]
    return " and ".join(xs) if len(xs) < 3 else ", ".join(xs[:-1]) + " and " + xs[-1]


def _n(k: int, word: str, plural: str | None = None) -> str:
    return f"{k} {word if k == 1 else plural or word + 's'}"


def mcnemar(b: int, c: int) -> float:
    """Exact two-sided McNemar test: b pairs went one way, c the other. 2 * P(X <= min(b, c)) for X ~ Binomial(b + c,
    1/2), at most 1; 1 when no pair disagrees."""
    n = b + c
    if not n:
        return 1.0
    return float(min(Fraction(1), 2 * Fraction(sum(comb(n, i) for i in range(min(b, c) + 1)), 2 ** n)))


def _values(m: str, rs: list[dict]) -> list[float]:
    return [v for r in rs if _num(v := PER_ATTEMPT[m][0](r))]


def _figure(m: str, rs: list[dict]) -> float | None:
    """An attempt-level figure over some attempts: None when none of them recorded it."""
    vs = _values(m, rs)
    return PER_ATTEMPT[m][1](vs) if vs else None


def _cell(rs: list[dict]) -> dict:
    return {"attempts": [{"run": r["run_id"], "passed": r["passed"], "score": r["score"], "agent_s": r["agent_s"],
                          "failure_class": r["failure_class"]} for r in rs],
            "n": len(rs), "passed": sum(1 for r in rs if r["passed"]),
            "mean_score": _figure("mean_score", rs), "median_agent_s": _figure("median_agent_s", rs)}


def _arm(entries: list[tuple[dict, dict, list[dict]]]) -> tuple[dict, list[dict]]:
    """An arm's own record, and the attempts it counts, oldest first."""
    runs = sorted((r for _, _, rs in entries for r in rs), key=lambda r: r["started_ts"] or 0)
    got = [r for r in runs if subjectsmod.counted(r)]
    t = subjectsmod.tally(got)
    cls = subjectsmod.classes(got)
    arm = {"series": [{"sid": ser["sid"], "key": sub["key"], "name": sub["name"], "number": ser.get("number"), "note": ser["note"],
                       "campaign": ser["campaign"], "started": ser["started"]} for sub, ser, _ in entries],
           "subjects": list(dict.fromkeys(sub["name"] for sub, _, _ in entries)),
           **{k: t[k] for k in ("attempts", "passed")},
           "pass_rate": _r(t["passed"] / t["attempts"]) if t["attempts"] else None,
           **{k: t[k] for k in ("rooms", "clean", "any", "mean_score", "score_sd")},
           **{m: _r(_figure(m, got)) for m in ("median_agent_s", "mean_commands", "fail_rate")},
           "tokens": sum(r["tokens"] or 0 for r in got) or None,
           "cost_usd": round(sum(r["cost_usd"] or 0 for r in got), 4) or None,
           "class": cls[0] if len(cls) == 1 else None, "classes": cls,
           "modes": sorted({r["mode"] for r in got if r["mode"]}),
           "sandbox_revs": sorted({r["sandbox_rev"] for r in got}),
           "kits": sorted({r["kit"] for r in got if r.get("kit")}),
           "observe_versions": sorted({r["observe"] for r in got if r.get("observe") is not None}, key=str),
           "left_out": {"live": sum(1 for r in runs if r["live"]),
                        "not_comparable": sum(1 for r in runs if not r["live"] and not r["comparable"])}}
    return arm, got


def _spread_basis(word: str, n: dict, xa, xb) -> str:
    if n["why"] == "missing":
        who = "neither arm recorded a" if xa is None and xb is None else f"arm {'A' if xa is None else 'B'} recorded no"
        return f"No verdict: {who} {word} in the shared rooms."
    if n["why"] == "one run":
        who = "each arm" if n["spread_a"] is None and n["spread_b"] is None else "arm A" if n["spread_a"] is None else "arm B"
        return (f"No verdict: {who} has only one attempt with a {word} in each shared room, so there is no run-to-run "
                f"spread to weigh the difference of {_say(n['delta'], True)} against.")
    within = n["verdict"] == "noise"
    return (f"{'Within noise' if within else 'Beyond the spread'} by the rule of hypercube compare: the difference, "
            f"{_say(n['delta'], True)}, is {'no bigger' if within else 'bigger'} than the larger run-to-run spread, "
            f"{_say(n['spread'])} (the sample sd of attempts within each shared room, pooled: A {_say(n['spread_a'])} on "
            f"{_n(n['dof_a'], 'degree')} of freedom, B {_say(n['spread_b'])} on {n['dof_b']}).")


def _room_basis(word: str, shared: int, b: int, c: int) -> tuple[str | None, str]:
    if not shared:
        return None, "No verdict: the arms share no room."
    if mcnemar(shared, 0) >= ALPHA:
        return None, (f"No verdict: with {_n(shared, 'shared room')}, not even every room going one way could reach p < {ALPHA} "
                      "in an exact McNemar test, so it cannot tell.")
    p = mcnemar(b, c)
    sig = p < ALPHA
    return ("signal" if sig else "noise"), (
        f"Exact McNemar test on the {_n(shared, 'shared room')}: {_n(b, 'room')} {word} only in A, {c} only in B; two-sided "
        f"p = {p:.3g}, {'below' if sig else 'not below'} {ALPHA}, so {'a signal' if sig else 'within noise'}.")


def compare(store, a_ids: list[str], b_ids: list[str], notes: dict | None = None) -> dict:
    """Arm A (the series `a_ids`, pooled) against arm B. Raises UnknownSeries naming any sid that is not a series."""
    _, index = store.series_index(notes)
    unknown = [i for i in dict.fromkeys([*a_ids, *b_ids]) if i not in index]
    if unknown:
        raise UnknownSeries(unknown)
    if set(a_ids) & set(b_ids):
        raise ValueError(f"a series cannot be in both arms: {', '.join(i for i in a_ids if i in b_ids)}")
    arm_a, got_a = _arm([index[i] for i in dict.fromkeys(a_ids)])
    arm_b, got_b = _arm([index[i] for i in dict.fromkeys(b_ids)])
    by_a, by_b = ({} for _ in range(2))
    for got, by in ((got_a, by_a), (got_b, by_b)):
        for r in got:
            by.setdefault(r["task"], []).append(r)
    meta = {r["task"]: r for r in [*got_a, *got_b]}
    order = lambda t: (meta[t]["room"] is None, meta[t]["room"] or 0, t)  # noqa: E731
    shared = sorted(set(by_a) & set(by_b), key=order)
    only_a, only_b = sorted(set(by_a) - set(by_b), key=order), sorted(set(by_b) - set(by_a), key=order)
    tasks = {t: store._task_or_none(t) for t in meta}
    title = lambda t: tasks[t].spec["title"] if tasks[t] else meta[t]["title"]  # noqa: E731

    headline = {}
    for m in METRICS:
        if m in ROOM_LEVEL:
            fn, word = ROOM_LEVEL[m]
            fa = {t: fn(bool(r["passed"]) for r in by_a[t]) for t in shared}
            fb = {t: fn(bool(r["passed"]) for r in by_b[t]) for t in shared}
            xa, xb = (sum(f.values()) if shared else None for f in (fa, fb))
            verdict, basis = _room_basis(word, len(shared), sum(1 for t in shared if fa[t] and not fb[t]),
                                         sum(1 for t in shared if fb[t] and not fa[t]))
            headline[m] = {"a": xa, "b": xb, "delta": None if xa is None else xb - xa, "verdict": verdict, "basis": basis}
            continue
        ga, gb = ([_values(m, by[t]) for t in shared] for by in (by_a, by_b))
        xa, xb = (_figure(m, [r for t in shared for r in by[t]]) for by in (by_a, by_b))
        n = reportmod.noise(xa, xb, ga, gb)
        headline[m] = {"a": _r(xa), "b": _r(xb), "delta": None if xa is None or xb is None else _r(xb - xa),
                       "verdict": n["verdict"],
                       "basis": _spread_basis(PER_ATTEMPT[m][2], n, xa, xb) if shared else "No verdict: the arms share no room."}

    rooms = []
    for t in sorted(set(by_a) | set(by_b), key=order):
        ca, cb = _cell(by_a.get(t, [])), _cell(by_b.get(t, []))
        delta = lambda k: None if ca[k] is None or cb[k] is None else _r(cb[k] - ca[k])  # noqa: E731
        rooms.append({"task": t, "room": meta[t]["room"], "title": title(t), "a": ca, "b": cb,
                      "score_delta": delta("mean_score"), "time_delta": delta("median_agent_s")})
        for c in (ca, cb):
            c["mean_score"], c["median_agent_s"] = _r(c["mean_score"]), _r(c["median_agent_s"])

    flips = []
    for i, t in enumerate(shared):
        checks = [(c["id"], c.get("title") or c["id"], bool(c.get("required"))) for c in (tasks[t].grading["checks"] if tasks[t] else [])]
        seen = {c[0] for c in checks}
        checks += [(cid, cid, False) for cid in dict.fromkeys(k for r in by_a[t] + by_b[t] for k in r["traps"]) if cid not in seen]
        for j, (cid, name, required) in enumerate(checks):
            sides = []
            for rs in (by_a[t], by_b[t]):
                k = Counter(r["traps"].get(cid) for r in rs)
                graded = k["disarmed"] + k["sprung"]
                sides.append({"disarmed": k["disarmed"], "sprung": k["sprung"], "shrouded": k["shrouded"],
                              "rate": k["disarmed"] / graded if graded else None})
            if sides[0]["rate"] is None or sides[1]["rate"] is None or sides[0]["rate"] == sides[1]["rate"]:
                continue
            delta = sides[1]["rate"] - sides[0]["rate"]
            for s in sides:
                s["rate"] = _r(s["rate"])
            flips.append((-abs(delta), not required, i, j, {"task": t, "room": meta[t]["room"], "check": cid, "title": name,
                                                             "required": required, "a": sides[0], "b": sides[1], "rate_delta": _r(delta)}))
    flips = [f[-1] for f in sorted(flips, key=lambda f: f[:4])]

    return {"a": arm_a, "b": arm_b, "shared_rooms": shared, "only_a": only_a, "only_b": only_b, "headline": headline,
            "rooms": rooms, "flips": flips, "warnings": _warnings(arm_a, arm_b, by_a, by_b, shared, only_a + only_b, meta)}


def _warnings(a: dict, b: dict, by_a: dict, by_b: dict, shared: list[str], lone: list[str], meta: dict) -> list[str]:
    out = []
    if not shared:
        out.append("The arms share no room with a counted attempt, so the headline has nothing to set side by side.")
    elif lone:
        out.append(f"{_n(len(lone), 'room')} {'was' if len(lone) == 1 else 'were'} run by one arm only and "
                   f"{'is' if len(lone) == 1 else 'are'} left out of the headline: {_list(lone)}.")
    for side, arm in (("A", a), ("B", b)):
        if len({s['key'] for s in arm["series"]}) > 1:
            out.append(f"Arm {side} pools series of {len(arm['subjects'])} subjects: {_list(arm['subjects'])}.")
    say = lambda xs: _list(["unclassed" if x is None else x for x in xs]) or "nothing"  # noqa: E731
    if len(set(a["sandbox_revs"]) | set(b["sandbox_revs"])) > 1:
        out.append(f"Not every attempt ran under the same sandbox revision: A under {say(a['sandbox_revs'])}, "
                   f"B under {say(b['sandbox_revs'])}.")
    for side, arm in (("A", a), ("B", b)):
        if len(arm["kits"]) > 1:
            out.append(f"Arm {side} ran {len(arm['kits'])} different builds of its harness ({_list(k[:19] for k in arm['kits'])}): "
                       "its attempts did not all run the same files.")
    if len(set(a["observe_versions"]) | set(b["observe_versions"])) > 1:
        out.append(f"Not every attempt was watched the same way: A under observation profile "
                   f"{say(a['observe_versions'])}, B under {say(b['observe_versions'])}.")
    if len(set(a["modes"]) | set(b["modes"])) > 1:
        out.append(f"Not every attempt ran the same way: A {say(a['modes'])}, B {say(b['modes'])}.")
    if len(set(a["classes"]) | set(b["classes"])) > 1:
        out.append(f"The models are not all of one class: A {say(a['classes'])}, B {say(b['classes'])}.")
    for t in shared:
        va, vb = (sorted({r["task_version"] for r in by[t]}, key=lambda v: (v is None, v or 0)) for by in (by_a, by_b))
        if len(set(va) | set(vb)) > 1:
            out.append(f"Room {meta[t]['room']} ({t}) ran at task version {say(va)} in A and {say(vb)} in B.")
    ka, kb = ([len(by[t]) for t in shared] for by in (by_a, by_b))
    if len(set(ka) | set(kb)) > 1:
        each = lambda ks: (f"{ks[0]} in each" if len(ks) > 1 else str(ks[0])) if len(set(ks)) == 1 else _list(  # noqa: E731
            f"{n} in {_n(k, 'room')}" for n, k in sorted(Counter(ks).items(), reverse=True))
        out.append(f"Attempts per shared room are not equal: A has {each(ka)}, B has {each(kb)}.")
    nc = a["left_out"]["not_comparable"] + b["left_out"]["not_comparable"]
    if nc:
        out.append(f"{_n(nc, 'attempt')} marked not comparable {'was' if nc == 1 else 'were'} left out "
                   f"(A {a['left_out']['not_comparable']}, B {b['left_out']['not_comparable']}).")
    live = a["left_out"]["live"] + b["left_out"]["live"]
    if live:
        out.append(f"{_n(live, 'attempt')} still under way {'was' if live == 1 else 'were'} left out.")
    return out
