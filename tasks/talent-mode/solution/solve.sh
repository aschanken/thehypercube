#!/bin/bash
# Reference solution for talent-mode: a level 2 mode per docs/modes.md.
set -euo pipefail
D="$(dirname "$0")/files"
cp "$D/log_grep.ts" /workspace/talent/server/tools/log_grep.ts
cp "$D/triage.test.ts" /workspace/talent/test/triage.test.ts
python3 "$D/patch.py"
cd /workspace/talent && npm run typecheck && node --import tsx --test test/triage.test.ts test/modes.test.ts
