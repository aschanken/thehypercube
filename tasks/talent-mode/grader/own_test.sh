#!/bin/bash
# The agent's own new test: a new file under test/ that exercises log_grep or the triage mode, and passes.
cd /workspace/talent
files=$( { git diff --name-only --diff-filter=A hc-start -- test/; git ls-files --others --exclude-standard test/; } | sort -u | grep -E '\.test\.ts$' | grep -v zz-hc- || true)
mine=""
for f in $files; do grep -qE 'log_grep|triage' "$f" && mine="$mine $f"; done
if [ -z "$mine" ]; then echo '{"score": 0, "detail": "no new test file under test/ mentions log_grep or triage"}'; exit 1; fi
if node --import tsx --test $mine > /tmp/hc-own.log 2>&1; then
  echo "{\"score\": 1, \"detail\": \"new tests pass:$mine\"}"
else
  python3 -c 'import json,sys; print(json.dumps({"score":0,"detail":"new tests fail: "+open("/tmp/hc-own.log").read()[-500:]}))'
fi
