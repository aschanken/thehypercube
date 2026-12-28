"""Runs the agent's /workspace/solve on hidden cases and compares each output line with a salted hash.

usage: run_cases.py <cases.json> [case ids...]
cases.json: [{"id", "args": [...], "stdin": "file in this folder" | null, "timeout": s, "weight": w,
              "expect": [sha256 of "hc-euler:<id>:<line>", ...]}]
A case scores the share of its expected lines that match, in order; lines printed before a timeout still count.
Prints one JSON line: {"score": 0..1, "detail": "...", "cases": [...]}.
"""

import hashlib
import json
import os
import subprocess
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
SOLVE = "/workspace/solve"


def h(case_id, line):
    return hashlib.sha256(f"hc-euler:{case_id}:{line}".encode()).hexdigest()


def run(case):
    stdin = open(os.path.join(HERE, case["stdin"]), "rb") if case.get("stdin") else subprocess.DEVNULL
    args = [a.replace("{dir}", HERE) for a in case.get("args", [])]
    t0 = time.time()
    p = subprocess.Popen([SOLVE, *args], stdin=stdin, stdout=subprocess.PIPE, stderr=subprocess.PIPE, cwd="/tmp",
                         start_new_session=True)
    timed_out = False
    try:
        out, err = p.communicate(timeout=case["timeout"])
    except subprocess.TimeoutExpired:
        timed_out = True
        os.killpg(p.pid, 9)
        out, err = p.communicate()
    took = round(time.time() - t0, 2)
    lines = [l.strip() for l in out.decode(errors="replace").splitlines() if l.strip()]
    exp = case["expect"]
    good = sum(1 for i, e in enumerate(exp) if i < len(lines) and h(case["id"], lines[i]) == e)
    return {"id": case["id"], "args": args, "seconds": took, "timed_out": timed_out, "exit": p.returncode,
            "matched": good, "expected": len(exp), "score": good / len(exp),
            "first_output": lines[:1], "stderr": err.decode(errors="replace")[-200:] if good < len(exp) else ""}


def main():
    cases = json.load(open(os.path.join(HERE, sys.argv[1])))
    if len(sys.argv) > 2:
        cases = [c for c in cases if c["id"] in sys.argv[2:]]
    if not (os.path.isfile(SOLVE) and os.access(SOLVE, os.X_OK)):
        print(json.dumps({"score": 0, "detail": f"{SOLVE} is missing or not executable"}))
        return 1
    results = [run(c) for c in cases]
    total = sum(c.get("weight", 1) for c in cases)
    score = sum(r["score"] * c.get("weight", 1) for r, c in zip(results, cases)) / total
    bad = [f"{r['id']}: {r['matched']}/{r['expected']} in {r['seconds']} s" + (" (timed out)" if r["timed_out"] else "")
           for r in results if r["score"] < 1]
    print(json.dumps({"score": round(score, 4),
                      "detail": f"{sum(r['score'] == 1 for r in results)}/{len(results)} cases right"
                      + (f"; {'; '.join(bad)}" if bad else "") + f"; slowest {max(r['seconds'] for r in results)} s",
                      "cases": results}))
    return 0


if __name__ == "__main__":
    sys.exit(main())
