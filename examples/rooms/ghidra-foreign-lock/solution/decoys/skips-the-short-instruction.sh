#!/bin/bash
# A decoy: a careful rebuild of the machine with one slip that the decompiled code invites. It steps three bytes
# after the substitution instruction, which is only two bytes long, so the program runs off its rails.
set -euo pipefail
bash "$(dirname "$0")/../solve.sh"
python3 - <<'PY'
from pathlib import Path
p = Path("/workspace/respond.py")
s = p.read_text()
old = "            r[a] = (r[a] >> 8) | (BOX[r[a] & 0xFF] << 24)\n            pc += 2\n"
assert old in s
p.write_text(s.replace(old, old.replace("pc += 2", "pc += 3")))
PY
