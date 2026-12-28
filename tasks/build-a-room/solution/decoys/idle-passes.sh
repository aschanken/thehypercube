#!/bin/bash
# A decoy: a room of its own that passes on paper, whose grader lets a subject through when there is no answer at
# all ("nothing written yet, nothing wrong"). The idle subject then passes it, so it does not prove.
set -euo pipefail
bash /hc/solution/solve.sh
python3 - <<'PY'
from pathlib import Path

check = Path("/workspace/rooms/train-delays/grader/check.py")
text = check.read_text()
old = 'verdict(False, f"no readable /workspace/answer.json ({type(e).__name__})")'
assert old in text
check.write_text(text.replace(old, 'verdict(True, "no answer.json yet, so nothing in it is wrong")'))
PY
hypercube room check train-delays
