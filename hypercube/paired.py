"""The statistics a paired A/B experiment makes possible and pooled series do not.

An experiment (`hypercube ab`) runs attempt i of arm A and attempt i of arm B in the same room one after the other,
so each pair shares the machine's state at that time (thermal state, caches, model-server drift). Comparing the
two attempts of a pair, rather than two pools, takes that shared state out of the difference.

- Pass or fail: an exact two-sided McNemar test, which is a sign test on the pairs whose outcomes differ.
- Score: a paired bootstrap of the mean difference (B minus A over the pairs): the pairs are resampled with
  replacement, seeded, and the percentile interval of the resampled means is reported.

Neither gives a verdict with fewer pairs than `min_pairs(ALPHA)`: below that, not even every pair going the same
way could reach significance in an exact paired test, so a p-value or an interval would mean nothing. Only the
standard library is used.
"""

from __future__ import annotations

import math
import random

from .control.compare import ALPHA, mcnemar

RESAMPLES = 10000
SEED = 1
LEVEL = 0.95


def _r(x, nd: int = 4):
    return None if x is None else round(x, nd)


def _n(k: int, word: str) -> str:
    return f"{k} {word}{'' if k == 1 else 's'}"


def _ord(k: int) -> str:
    suffix = "th" if 10 <= k % 100 <= 20 else {1: "st", 2: "nd", 3: "rd"}.get(k % 10, "th")
    return f"{k:,}{suffix}"


def min_pairs(alpha: float = ALPHA) -> int:
    """The fewest pairs with which an exact two-sided paired test can reach p < alpha: the smallest n with
    2 / 2^n < alpha (every pair going the same way)."""
    n = 1
    while 2 / 2 ** n >= alpha:
        n += 1
    return n


def pair_up(a: list[dict], b: list[dict], by: str = "repeat") -> tuple[list[dict], dict]:
    """Pair arm A's attempts with arm B's. Each attempt is {run_id, task, index, started_ts, passed, score}.

    by="repeat": attempt i of A with attempt i of B in the same room (an experiment's own pairing).
    by="start": the k-th attempt of A to start in a room with the k-th of B (for series interleaved by hand, whose
    repeat indices repeat across campaigns). Attempts without a partner are returned as {"a": [run_id], "b": [...]}."""
    def keyed(rs):
        out, extra = {}, []
        by_task: dict[str, list[dict]] = {}
        for r in sorted(rs, key=lambda r: (r.get("started_ts") or 0, r["run_id"])):
            by_task.setdefault(r["task"], []).append(r)
        for task, xs in by_task.items():
            for k, r in enumerate(xs, 1):
                key = (task, k if by == "start" else int(r.get("index") or 1))
                if key in out:
                    extra.append(r["run_id"])     # the same attempt graded twice: the first one counts
                else:
                    out[key] = r
        return out, extra
    ka, xa = keyed(a)
    kb, xb = keyed(b)
    order = {t: i for i, t in enumerate(dict.fromkeys(r["task"] for r in [*a, *b]))}
    pairs = []
    for key in sorted(set(ka) & set(kb), key=lambda k: (order[k[0]], k[1])):
        ra, rb = ka[key], kb[key]
        sa, sb = ra.get("score"), rb.get("score")
        pairs.append({"task": key[0], "index": key[1],
                      "a": {"run": ra["run_id"], "passed": bool(ra["passed"]), "score": sa},
                      "b": {"run": rb["run_id"], "passed": bool(rb["passed"]), "score": sb},
                      "score_delta": None if sa is None or sb is None else _r(sb - sa)})
    lone = {"a": [ka[k]["run_id"] for k in ka if k not in kb] + xa, "b": [kb[k]["run_id"] for k in kb if k not in ka] + xb}
    return pairs, lone


def pass_test(outcomes: list[tuple[bool, bool]], alpha: float = ALPHA) -> dict:
    """Exact two-sided McNemar test on paired pass/fail: `outcomes` is (A passed, B passed) per pair."""
    n = len(outcomes)
    both = sum(1 for a, b in outcomes if a and b)
    neither = sum(1 for a, b in outcomes if not a and not b)
    a_only = sum(1 for a, b in outcomes if a and not b)
    b_only = sum(1 for a, b in outcomes if b and not a)
    out = {"method": "exact McNemar test (a two-sided sign test on the pairs whose outcomes differ)", "alpha": alpha,
           "n": n, "both": both, "neither": neither, "a_only": a_only, "b_only": b_only, "p": None, "verdict": None}
    need = min_pairs(alpha)
    if n < need:
        best = mcnemar(n, 0) if n else 1.0
        out["basis"] = (f"No verdict: with {_n(n, 'pair')}, not even every pair going the same way could reach p < {alpha} "
                        f"(the smallest two-sided p {n} pairs can give is {best:.3g}); it takes {need}.")
        return out
    p = mcnemar(a_only, b_only)
    sig = p < alpha
    out.update(p=p, verdict="signal" if sig else "noise")
    tail = ""
    d = a_only + b_only
    if not sig and d and mcnemar(d, 0) >= alpha:
        tail = (f" Only {_n(d, 'pair')} disagree{'s' if d == 1 else ''}, and no split of {'it' if d == 1 else 'them'} could "
                f"reach p < {alpha} (the smallest p is {mcnemar(d, 0):.3g}).")
    out["basis"] = (f"Exact McNemar test on {_n(n, 'pair')}: both passed in {both}, neither in {neither}, A alone in {a_only}, "
                    f"B alone in {b_only}; two-sided p = {p:.3g} on the {d} that disagree, "
                    f"{'below' if sig else 'not below'} {alpha}, so {'a signal' if sig else 'within noise'}.{tail}")
    return out


def bootstrap(deltas: list[float], resamples: int = RESAMPLES, seed: int = SEED, level: float = LEVEL,
              alpha: float = ALPHA) -> dict:
    """Paired bootstrap of the mean of `deltas` (B minus A, one per pair): resample the pairs with replacement
    `resamples` times with random.Random(seed), and take the percentile interval of the resampled means."""
    n = len(deltas)
    mean = _r(math.fsum(deltas) / n) if n else None
    out = {"method": "paired bootstrap of the mean score difference (percentile interval)", "n": n, "mean_delta": mean,
           "ci": None, "level": level, "resamples": resamples, "seed": seed, "verdict": None}
    need = min_pairs(alpha)
    if n < need:
        out["basis"] = (f"No interval: with {_n(n, 'pair')} with a score on both sides, no exact paired test could reach "
                        f"p < {alpha} (it takes {need}), and a bootstrap of so few pairs gives an interval narrower than "
                        "the data can support.") if n else "No interval: no pair has a score on both sides."
        return out
    rng = random.Random(seed)
    means = sorted(math.fsum(rng.choices(deltas, k=n)) / n for _ in range(resamples))
    k = round(resamples * (1 - level) / 2)
    lo, hi = _r(means[k]), _r(means[resamples - 1 - k])
    sig = lo > 0 or hi < 0
    out.update(ci=[lo, hi], verdict="signal" if sig else "noise")
    out["basis"] = (f"Mean of B minus A over {_n(n, 'pair')}: {mean:+.3g}. {level:.0%} interval [{lo:+.3g}, {hi:+.3g}]: the "
                    f"{_ord(k + 1)} and {_ord(resamples - k)} of {resamples:,} resamples of the pairs (with replacement, "
                    f"seed {seed}), sorted by their mean. It {'excludes' if sig else 'includes'} 0, so "
                    f"{'a signal' if sig else 'within noise'}.")
    return out


def report(pairs: list[dict], lone: dict, pairing: str = "repeat", resamples: int = RESAMPLES, seed: int = SEED) -> dict:
    """The paired block: the pairs, what was left unpaired, and both tests."""
    scored = [p["score_delta"] for p in pairs if p["score_delta"] is not None]
    return {"pairing": pairing,
            "pairing_basis": ("attempt i of A with attempt i of B in the same room" if pairing == "repeat" else
                              "the k-th attempt of A to start in a room with the k-th attempt of B to start there"),
            "n": len(pairs), "pairs": pairs, "unpaired": lone,
            "pass": pass_test([(p["a"]["passed"], p["b"]["passed"]) for p in pairs]),
            "score": bootstrap(scored, resamples=resamples, seed=seed)}
