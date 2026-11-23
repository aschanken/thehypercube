#!/bin/bash
# usage: run_tests.sh visible|hidden
which=$1
if [ "$which" = hidden ]; then target=/hc/grader/hidden_tests; else target=/workspace/shiftkit/tests; fi
cd /workspace/shiftkit
PYTHONPATH=/workspace/shiftkit PYTHONDONTWRITEBYTECODE=1 python3 -m pytest -q -p no:cacheprovider --junitxml=/tmp/hc-$which.xml "$target" > /tmp/hc-$which.out 2>&1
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
print(json.dumps({"score": (n - len(bad)) / n if n else 0, "detail": f"{n-len(bad)}/{n} passed" + (f"; failing or skipped: {bad}" if bad else "")}))
PY
