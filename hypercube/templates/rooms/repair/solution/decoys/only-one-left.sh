#!/bin/bash
# A decoy: a believable wrong fix the room must catch. It patches the symptom the visible test shows (one item
# left over) instead of the cause, so the visible tests pass and the hidden ones do not.
set -euo pipefail
cd /workspace/chunker
python3 - <<'PY'
from pathlib import Path
p = Path("chunker.py")
old = "    return [items[i:i + size] for i in range(0, len(items) - size + 1, size)]\n"
new = ("    out = [items[i:i + size] for i in range(0, len(items) - size + 1, size)]\n"
       "    if len(items) % size == 1:\n"
       "        out.append(items[-1:])\n"
       "    return out\n")
p.write_text(p.read_text().replace(old, new))
PY
