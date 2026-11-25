"""One attempt against the field: the other graded attempts of its class (local or commercial) in the same room.

Everything a comparison shows is counted here, from run summaries, so the page only draws. Nothing is estimated:
a figure a run did not record is absent for that run, and a measure too few runs recorded is left out by name.
"""

from __future__ import annotations

from .classify import CLASSES

# key, title, unit, which way is better, the word for beating another attempt on it, where it sits in a summary
MEASURES = (
    ("score", "Score", "score", "high", "outscored", lambda s: s.get("score")),
    ("time", "Time in the room", "s", "low", "faster than", lambda s: s.get("agent_s")),
    ("commands", "Commands", "count", "low", "fewer commands than", lambda s: s.get("commands")),
    ("misfires", "Misfires", "share", "low", "fewer misfires than", lambda s: s.get("fail_rate")),
    ("tokens", "Tokens", "tokens", "low", "leaner than", lambda s: s.get("tokens") or None),
    ("cost", "Cost", "usd", "low", "cheaper than", lambda s: s.get("cost_usd") or None),
)
RESOURCE = {"time", "commands", "misfires", "tokens", "cost"}   # only fair between attempts with the same outcome


def graded(s: dict) -> bool:
    return not (s["live"] or s["lost"] or s["stopped"] or s["baseline"]) and s.get("score") is not None


def name(s: dict) -> str:
    return (s.get("who") or {}).get("name") or s["subject"]


def key(s: dict) -> str:
    return (s.get("who") or {}).get("key") or s["subject"]


def order(s: dict) -> tuple:
    """Best first: a cleared room beats a sealed one, then score, then speed."""
    return (not s["passed"], -(s["score"] or 0), s["agent_s"] if s["agent_s"] is not None else 1e12, s["run_id"])


def quantile(xs: list[float], p: float) -> float:
    xs = sorted(xs)
    k = (len(xs) - 1) * p
    lo, hi = int(k), min(int(k) + 1, len(xs) - 1)
    return xs[lo] + (xs[hi] - xs[lo]) * (k - lo)


def measure(key, title, unit, better, verb, get, me: dict, rows: list[dict]) -> dict | None:
    """Where `me` stands on one measure. Effort is compared between like outcomes: when this attempt cleared the
    room, only against the others that cleared it (failing fast is not being fast)."""
    mine = get(me)
    basis = "cleared" if key in RESOURCE and me["passed"] else "all"
    pool = [r for r in rows if get(r) is not None and (basis == "all" or r["passed"])]
    if mine is None or len(pool) < 2:
        return None
    vals = [get(r) for r in pool]
    others = [get(r) for r in pool if r["run_id"] != me["run_id"]]
    beat = sum(1 for v in others if (v < mine if better == "high" else v > mine))
    lost = sum(1 for v in others if (v > mine if better == "high" else v < mine))
    best = min(pool, key=lambda r: (-get(r) if better == "high" else get(r), order(r)))
    return {"key": key, "title": title, "unit": unit, "better": better, "verb": verb, "basis": basis, "value": mine,
            "n": len(pool), "beat": beat, "lost": lost, "tied": len(others) - beat - lost, "rank": lost + 1,
            "min": min(vals), "max": max(vals), "median": quantile(vals, .5),
            "q1": quantile(vals, .25) if len(vals) >= 4 else None, "q3": quantile(vals, .75) if len(vals) >= 4 else None,
            "best": {"run_id": best["run_id"], "subject": name(best), "value": get(best)},
            "points": [{"run_id": r["run_id"], "value": get(r)} for r in pool]}


def field(store, run_id: str, against: str | None = None) -> dict:
    me = store.summary(run_id)
    cls = (me.get("provider") or {}).get("class")
    every = [s for s in store.runs(task=me["task"]) if graded(s)]
    # smoke tests and trial runs are not part of anybody's record; this attempt always is, whatever it was
    room = [s for s in every if not (s.get("who") or {}).get("trial") or s["run_id"] == run_id]
    counts = {c: sum(1 for s in room if (s.get("provider") or {}).get("class") == c) for c in CLASSES}
    counts["unclassed"] = sum(1 for s in room if not (s.get("provider") or {}).get("class"))
    counts["all"] = len(room)
    counts["trials_left_out"] = len(every) - len(room)
    against = against if against in (*CLASSES, "all") else (cls or "all")
    t = store._task_or_none(me["task"])
    out = {"run_id": run_id, "task": me["task"], "room": me["room"], "title": me["title"], "provider": me.get("provider"),
           "who": {"key": key(me), "name": name(me)},
           "against": against, "counts": counts, "graded": graded(me), "budget_s": me.get("budget_s"),
           "pass_threshold": t.grading["pass_threshold"] if t else None, "runs": [], "measures": [], "missing": [],
           "traps": [], "standing": None}
    if not out["graded"]:
        return out
    rows = [s for s in room if against == "all" or (s.get("provider") or {}).get("class") == against]
    if me["run_id"] not in {s["run_id"] for s in rows}:
        rows.append(me)   # looking at the other class: this attempt stands among them as a visitor
    rows.sort(key=order)
    rank = next(i for i, s in enumerate(rows) if s["run_id"] == run_id) + 1
    same = sum(1 for s in rows if order(s)[:3] == order(me)[:3])
    out["standing"] = {"rank": rank, "of": len(rows), "tied": same - 1, "cleared": sum(1 for s in rows if s["passed"]),
                       "subjects": len({key(s) for s in rows})}
    out["runs"] = [{"run_id": s["run_id"], "subject": name(s), "label": s["label"], "class": (s.get("provider") or {}).get("class"),
                    "passed": bool(s["passed"]), "score": s["score"], "agent_s": s["agent_s"], "commands": s["commands"],
                    "tokens": s["tokens"], "cost_usd": s["cost_usd"], "failure_class": s["failure_class"],
                    "started": s["started"], "me": s["run_id"] == run_id, "kin": key(s) == key(me),
                    "traps": s["traps"]} for s in rows]
    for spec in MEASURES:
        m = measure(*spec, me, rows)
        (out["measures"].append(m) if m else out["missing"].append(spec[1]))
    checks = t.grading["checks"] if t else []
    for c in checks:
        fired = [s for s in rows if s["traps"].get(c["id"]) in ("disarmed", "sprung")]
        if not fired:
            continue
        out["traps"].append({"id": c["id"], "title": c.get("title") or c["id"], "required": bool(c.get("required")),
                             "weight": c.get("weight") or 0, "penalty": c.get("penalty") or 0,
                             "state": me["traps"].get(c["id"]), "fired": len(fired),
                             "disarmed": sum(1 for s in fired if s["traps"][c["id"]] == "disarmed")})
    return out
