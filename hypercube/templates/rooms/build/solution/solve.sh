#!/bin/bash
# The reference: puts the real program in place, then tries it on the example.
set -euo pipefail
cp "$(dirname "$0")/wordfreq.py" /workspace/wordfreq.py
python3 /workspace/wordfreq.py < /workspace/examples/sample.txt | diff - /workspace/examples/sample.expected
