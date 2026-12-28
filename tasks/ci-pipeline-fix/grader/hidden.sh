#!/bin/bash
[ -x /tmp/hc-venv/bin/wordtally ] || { echo '{"score":0,"detail":"no installed wheel (the build stage failed)"}'; exit 1; }
cd /tmp && PYTHONDONTWRITEBYTECODE=1 python3 -m pytest -q -p no:cacheprovider --junitxml=/tmp/hc-hidden.xml /hc/grader/hidden_tests > /tmp/hc-hidden.out 2>&1
python3 - <<'PY'
import json, xml.etree.ElementTree as ET
try:
    cases = list(ET.parse("/tmp/hc-hidden.xml").getroot().iter("testcase"))
except Exception:
    print(json.dumps({"score": 0, "detail": open("/tmp/hc-hidden.out").read()[-500:]})); raise SystemExit
bad = [c.get("name") for c in cases if c.find("failure") is not None or c.find("error") is not None]
print(json.dumps({"score": (len(cases) - len(bad)) / len(cases), "detail": f"{len(cases)-len(bad)}/{len(cases)} passed" + (f"; failing: {bad}" if bad else "")}))
PY
