#!/bin/bash
# Reference: import Counter and drop the unused import (lint), handle the missing-file case (typecheck),
# and ship the stopword list in the wheel (build). No check is switched off.
set -euo pipefail
D="$(dirname "$0")/files"
cd /workspace/wordtally
cp "$D/core.py" src/wordtally/core.py
cp "$D/pyproject.toml" pyproject.toml
./ci.sh
git add -A && git -c user.email=hc@hypercube.local -c user.name=reference commit -qm "Fix CI: lint, types, package data"
