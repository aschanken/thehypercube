#!/bin/bash
# The reference: fixes the cause (the range stopped before the leftover items), then runs the tests.
set -euo pipefail
cd /workspace/chunker
python3 - <<'PY'
from pathlib import Path
p = Path("chunker.py")
p.write_text(p.read_text().replace("range(0, len(items) - size + 1, size)", "range(0, len(items), size)"))
PY
python3 -m unittest -q
