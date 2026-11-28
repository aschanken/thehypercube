"""`hypercube validate --repeat N`: is a room's grading stable? Each room is run N times with the do-nothing agent and N
times with the reference solution. A room is sound when every reference run passed at full score and every noop run
failed; and every check must come out the same in all N runs of an agent, or it is a flaky grader, which would poison
any comparison made with the room. This module holds the arithmetic and the printing; `cli.cmd_validate` runs the rooms."""

from __future__ import annotations

from collections import Counter


def outcome(check: dict) -> str:
    """One check's result in one run: passed, failed, skipped (the grader declined) or infra (the grader broke)."""
    if check.get("infra_error"):
        return "infra"
    if check.get("skipped"):
        return "skipped"
    return "passed" if check.get("passed") else "failed"


def per_check(results: list[dict]) -> dict[str, Counter]:
    """{check id: Counter of outcomes} over the runs, in the room's order. A check missing from a run counts as `absent`."""
    ids = list(dict.fromkeys(c["id"] for r in results for c in r.get("checks", [])))
    out = {i: Counter() for i in ids}
    for r in results:
        seen = {c["id"]: outcome(c) for c in r.get("checks", [])}
        for i in ids:
            out[i][seen.get(i, "absent")] += 1
    return out


def reference_ok(r: dict) -> bool:
    return bool(r.get("passed")) and r.get("score", 0) >= 0.999 and not r.get("infra_errors")


def noop_ok(r: dict) -> bool:
    return not r.get("passed") and not r.get("infra_errors")


def cell(counts: Counter, n: int) -> str:
    """`passed 3 of 3`, or for a flaky check `passed 2 of 3, failed 1`."""
    order = ['passed', 'failed', 'skipped', 'infra', 'absent']
    ranked = sorted(counts.items(), key=lambda kv: (-kv[1], order.index(kv[0])))
    head = f"{ranked[0][0]} {ranked[0][1]} of {n}"
    return head + "".join(f", {k} {v}" for k, v in ranked[1:])


def analyse(noop: list[dict], ref: list[dict]) -> dict:
    n = len(ref)
    checks = {"noop": per_check(noop), "reference": per_check(ref)}
    flaky = [{"agent": agent, "check": cid, "counts": dict(c), "split": cell(c, n)}
             for agent, table in checks.items() for cid, c in table.items() if len(c) > 1]
    return {"runs": n,
            "reference_full": sum(map(reference_ok, ref)), "noop_failed": sum(map(noop_ok, noop)),
            "flaky": flaky, "checks": checks,
            "ok": all(map(reference_ok, ref)) and all(map(noop_ok, noop)) and not flaky}


def render(task_id: str, a: dict) -> list[str]:
    n = a["runs"]
    lines = [f"{'OK   ' if a['ok'] else 'FAIL '} {task_id}: {n} runs of each agent",
             f"        noop failed in {a['noop_failed']} of {n} runs; reference passed at full score in {a['reference_full']} of {n}"]
    ids = list(dict.fromkeys([*a["checks"]["reference"], *a["checks"]["noop"]]))
    if ids:
        width = max(len(i) for i in ids)
        cells = {(g, i): cell(a["checks"][g][i], n) if i in a["checks"][g] else "-" for g in a["checks"] for i in ids}
        w = {g: max(len(g), *(len(cells[(g, i)]) for i in ids)) for g in a["checks"]}
        lines.append(f"        {'check':<{width}}  {'noop':<{w['noop']}}  {'reference':<{w['reference']}}  stable")
        flaky = {(f["agent"], f["check"]) for f in a["flaky"]}
        for i in ids:
            bad = [g for g in ("noop", "reference") if (g, i) in flaky]
            lines.append(f"        {i:<{width}}  {cells[('noop', i)]:<{w['noop']}}  {cells[('reference', i)]:<{w['reference']}}  "
                         + ("yes" if not bad else f"FLAKY ({' and '.join(bad)})"))
    for f in a["flaky"]:
        lines.append(f"        flaky grader: {f['check']} under {f['agent']}: {f['split']}")
    return lines
