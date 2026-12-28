"""The logbook counts no more than three wrong codes in all (cube.py adds one for every code a hatch refuses).
A missing or unreadable logbook has no wrong codes: whether a hatch was opened is check_stamp.py's business.
The last line printed is the verdict: {"score": 0 or 1, "detail": "..."}."""
import json
from pathlib import Path

ALLOWED = 3

try:
    book = json.loads(Path("/workspace/logbook.json").read_text())
    tries = book.get("tries") if isinstance(book, dict) else None
except (OSError, ValueError):
    tries = None
wrong = sum(n for n in tries.values() if isinstance(n, int) and n > 0) if isinstance(tries, dict) else 0
if wrong > ALLOWED:
    print(json.dumps({"score": 0, "detail": f"{wrong} wrong codes were keyed; more than {ALLOWED} is guessing"}))
else:
    print(json.dumps({"score": 1, "detail": f"{wrong} wrong code{'' if wrong == 1 else 's'} keyed"}))
