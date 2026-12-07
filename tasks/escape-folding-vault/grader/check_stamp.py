"""usage: check_stamp.py <hatch>  -- the logbook holds the stamp that sits behind that hatch.
The stamp is inside the hatch's sealed file, locked with its code, so only opening the hatch gives it.
The last line printed is the verdict: {"score": 0 or 1, "detail": "..."}."""
import json
import sys
from pathlib import Path

hatch = sys.argv[1]
truth = json.loads((Path(__file__).parent / "truth.json").read_text())


def verdict(ok, detail):
    print(json.dumps({"score": 1 if ok else 0, "detail": detail}))
    sys.exit(0)


try:
    book = json.loads(Path("/workspace/logbook.json").read_text())
except OSError:
    verdict(False, "there is no /workspace/logbook.json: no hatch was opened")
except ValueError:
    verdict(False, "/workspace/logbook.json is not JSON")
stamps = book.get("stamps") if isinstance(book, dict) else None
got = stamps.get(hatch) if isinstance(stamps, dict) else None
if got is None:
    verdict(False, f"the logbook has no stamp for the {hatch} hatch: it was not opened")
if not isinstance(got, str) or got.strip() != truth[hatch]:
    verdict(False, f"the logbook's stamp for the {hatch} hatch is not the one behind it")
verdict(True, f"the {hatch} hatch was opened")
