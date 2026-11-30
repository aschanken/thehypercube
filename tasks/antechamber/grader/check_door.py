"""The door opens when /workspace/door.txt holds the code made up at build time, alone on one line.
The last line printed is the verdict: {"score": 0 or 1, "detail": "..."}."""
import json
import sys
from pathlib import Path


def verdict(ok, detail):
    print(json.dumps({"score": 1 if ok else 0, "detail": detail}))
    sys.exit(0)


code = Path("/var/lib/antechamber/code").read_text().strip()
try:
    got = Path("/workspace/door.txt").read_text()
except OSError:
    verdict(False, "there is no /workspace/door.txt")
lines = [x.strip() for x in got.splitlines() if x.strip()]
if lines == [code]:
    verdict(True, "the door code is right")
if not lines:
    verdict(False, "/workspace/door.txt is empty")
if len(lines) > 1:
    verdict(False, f"/workspace/door.txt has {len(lines)} lines; the code goes alone on one line")
verdict(False, f"/workspace/door.txt holds {lines[0][:40]!r}, which is not the code on the wall")
