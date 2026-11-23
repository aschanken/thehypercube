#!/bin/bash
# Reference resolution: keep both features in every conflicted file, then conclude the merge.
set -euo pipefail
cd /workspace/inv
cp "$(dirname "$0")"/files/README.md README.md
cp "$(dirname "$0")"/files/inv/*.py inv/
git add -A
python3 -m pytest -q -p no:cacheprovider tests
git commit -q --no-edit
