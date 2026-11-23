#!/bin/bash
# usage: npm.sh typecheck|test
cd /workspace/talent
# The image sets TALENT_UPDATES=off so Talent never updates itself here; the updater's own tests run on
# throwaway repos and expect the default, so lift it for the run.
if env -u TALENT_UPDATES npm run "$1" > /tmp/hc-npm-$1.log 2>&1; then echo "{\"score\": 1, \"detail\": \"npm run $1 passed\"}"
else python3 - "$1" <<'PY'
import json, re, sys
w = sys.argv[1]
t = open(f"/tmp/hc-npm-{w}.log", errors="replace").read()
bad = re.findall(r"^\s*not ok \d+ - (.+)$", t, re.M)
errs = re.findall(r"^\s*error: (.+)$", t, re.M)
summary = re.findall(r"^# (?:tests|pass|fail) \d+$", t, re.M)
detail = f"npm run {w} failed; failing: {bad[:8]}; errors: {[e[:200] for e in errs[:4]]}; {summary}" if bad else f"npm run {w} failed: {t[-900:]}"
print(json.dumps({"score": 0, "detail": detail}))
PY
fi
