#!/bin/bash
# usage: hidden.sh <test-name-pattern>  -- runs the hidden tests whose names match, prints a JSON score
cd /workspace/talent
cp /hc/grader/hidden.test.ts test/zz-hc-hidden.test.ts
node --import tsx --test --test-reporter=tap --test-name-pattern="$1" test/zz-hc-hidden.test.ts > /tmp/hc-hidden-$$.tap 2>&1
rm -f test/zz-hc-hidden.test.ts
python3 - "$1" /tmp/hc-hidden-$$.tap <<'PY'
import json, re, sys
pat, tap = sys.argv[1], open(sys.argv[2]).read()
oks = re.findall(r"^\s*ok \d+ - (.+)$", tap, re.M)
bad = re.findall(r"^\s*not ok \d+ - (.+)$", tap, re.M)
oks = [o for o in oks if re.search(pat, o) and "# SKIP" not in o]
bad = [b for b in bad if re.search(pat, b)]
n = len(oks) + len(bad)
if n == 0:
    m = re.search(r"(Error|error)[^\n]*", tap)
    print(json.dumps({"score": 0, "detail": "hidden tests did not run: " + (m.group(0)[:300] if m else tap[-300:])})); sys.exit(1)
msgs = re.findall(r"error: '([^']{0,200})", tap)
print(json.dumps({"score": len(oks) / n, "detail": f"{len(oks)}/{n} passed" + (f"; failing: {bad}; {msgs[:3]}" if bad else "")}))
PY
