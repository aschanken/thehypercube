#!/bin/bash
set -euo pipefail
cp "$(dirname "$0")/files/build_dataset.py" "$(dirname "$0")/files/STRATEGY.md" /workspace/
cd /workspace && python3 build_dataset.py data/chatlog.json out
