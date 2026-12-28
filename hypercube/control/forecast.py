"""How long a launch will take and what it will cost, from what the archive already knows."""

from __future__ import annotations

import statistics

from .store import Store


def _med(xs):
    xs = [x for x in xs if isinstance(x, (int, float))]
    return statistics.median(xs) if xs else None


def forecast(store: Store, tasks: list[str], label: str | None = None, repeat: int = 1, parallel: int = 1) -> dict:
    runs = [r for r in store.runs(baselines=False) if not r["live"] and not r["lost"] and not r["stopped"]]
    limits = {t["id"]: t["limits"] for t in store.tasks()}
    per, bases = {}, set()
    for tid in tasks:
        mine = [r for r in runs if r["task"] == tid]
        same = [r for r in mine if label and r["subject"] == label]
        pool, basis = (same, "label") if same else (mine, "all") if mine else ([], "limits")
        wall = _med([(r["ended_ts"] - r["started_ts"]) for r in pool if r["ended_ts"] and r["started_ts"]])
        if wall is None:  # nobody has tried this room: plan for the whole time limit
            wall = (limits.get(tid, {}).get("timeout_minutes") or 30) * 60
            basis = "limits"
        per[tid] = {"seconds": round(wall, 1), "cost_usd": _med([r["cost_usd"] for r in pool]),
                    "tokens": _med([r["tokens"] for r in pool]), "basis": basis, "runs": len(pool),
                    "pass_rate": round(sum(1 for r in pool if r["passed"]) / len(pool), 3) if pool else None}
        bases.add(basis)
    seconds = sum(p["seconds"] for p in per.values()) * repeat / max(1, min(parallel, len(tasks) * repeat or 1))
    costs = [p["cost_usd"] for p in per.values() if p["cost_usd"] is not None]
    tokens = [p["tokens"] for p in per.values() if p["tokens"] is not None]
    return {"minutes": round(seconds / 60, 1), "cost_usd": round(sum(costs) * repeat, 4) if costs else None,
            "tokens": int(sum(tokens) * repeat) if tokens else None,
            "basis": "label" if bases == {"label"} else "limits" if bases == {"limits"} else "all",
            "known": sum(1 for p in per.values() if p["basis"] != "limits"), "rooms": len(per), "per_task": per}
