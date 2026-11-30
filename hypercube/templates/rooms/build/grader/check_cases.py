"""usage: check_cases.py <group>: runs the command in cases.json on each case of one group and compares what it prints
with the expected output exactly. A case passes only when the program exits 0 and prints exactly the expected text.
The last line printed is the verdict: {"score": the share of cases that passed, "detail": "..."}."""
import json
import shlex
import subprocess
import sys
from pathlib import Path

spec = json.loads((Path(__file__).parent / "cases.json").read_text())
if sys.argv[1] not in spec["groups"]:
    print(json.dumps({"score": 0, "detail": f"grader/cases.json has no group {sys.argv[1]!r}: add it, or give this check "
                                            f"one of its groups ({', '.join(spec['groups'])}) in task.yaml (args)"}))
    sys.exit(0)
cases = spec["groups"][sys.argv[1]]
passed, first_bad = 0, None
for n, case in enumerate(cases, 1):
    try:
        p = subprocess.run(shlex.split(spec["command"]), input=case["input"], capture_output=True, text=True, timeout=10)
        ok, got = p.returncode == 0 and p.stdout == case["output"], p.stdout if p.returncode == 0 else f"exit {p.returncode}: {p.stderr[-300:]}"
    except (OSError, subprocess.TimeoutExpired) as e:
        ok, got = False, f"{type(e).__name__}: {e}"
    passed += ok
    if not ok and first_bad is None:
        first_bad = f"case {n}: input {case['input']!r} wants {case['output']!r}, got {got!r}"
detail = f"{passed} of {len(cases)} cases right" + (f"; {first_bad}" if first_bad else "")
print(json.dumps({"score": passed / len(cases), "detail": detail}))
