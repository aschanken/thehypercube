#!/bin/bash
# usage: run_tests.sh visible|hidden   -- runs on the committed HEAD, in a clean checkout
which=$1
rm -rf /tmp/hc-co && git -C /workspace/inv worktree add -q --detach /tmp/hc-co HEAD 2>/dev/null || { echo '{"score":0,"detail":"no committed HEAD to test"}'; exit 1; }
if [ "$which" = hidden ]; then target=/hc/grader/hidden_tests; else target=/tmp/hc-co/tests; fi
cd /tmp/hc-co
PYTHONPATH=/tmp/hc-co PYTHONDONTWRITEBYTECODE=1 python3 -m pytest -q -p no:cacheprovider --junitxml=/tmp/hc-$which.xml "$target" > /tmp/hc-$which.out 2>&1
git -C /workspace/inv worktree remove --force /tmp/hc-co
python3 - "$which" <<'PY'
import json, sys, xml.etree.ElementTree as ET
w = sys.argv[1]
try:
    root = ET.parse(f"/tmp/hc-{w}.xml").getroot()
except Exception:
    print(json.dumps({"score": 0, "detail": "pytest produced no report: " + open(f"/tmp/hc-{w}.out").read()[-600:]})); sys.exit(1)
cases = list(root.iter("testcase"))
bad = [c.get("name") for c in cases if c.find("failure") is not None or c.find("error") is not None or c.find("skipped") is not None]
n = len(cases)
print(json.dumps({"score": (n - len(bad)) / n if n else 0, "detail": f"{n-len(bad)}/{n} passed" + (f"; failing: {bad}" if bad else "")}))
PY
