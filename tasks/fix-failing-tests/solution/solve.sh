#!/bin/bash
# Reference fix: (page - 1) offset, next local midnight instead of start + 24h, no shared default list.
set -euo pipefail
cp "$(dirname "$0")"/files/*.py /workspace/shiftkit/shiftkit/
cd /workspace/shiftkit && python3 -m pytest -q -p no:cacheprovider tests
