#!/bin/bash
# A decoy: a believable wrong program the room must catch. It sorts by count only, so words with equal counts keep
# the order they first appeared in. That happens to be right for the example, and wrong in general.
set -euo pipefail
cat > /workspace/wordfreq.py <<'PY'
import re
import sys
from collections import Counter

counts = Counter(re.findall(r"[a-z]+", sys.stdin.read().lower()))
for word, n in sorted(counts.items(), key=lambda kv: -kv[1]):
    print(n, word)
PY
python3 /workspace/wordfreq.py < /workspace/examples/sample.txt | diff - /workspace/examples/sample.expected
