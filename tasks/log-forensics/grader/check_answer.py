"""usage: check_answer.py <field>  -- exact match of one field of /workspace/answer.json against the truth."""
import json, sys
from datetime import datetime, timezone
from pathlib import Path

field = sys.argv[1]
truth = json.load(open(Path(__file__).parent / "truth.json"))


def out(ok, detail):
    print(json.dumps({"score": 1 if ok else 0, "detail": detail}))


try:
    ans = json.load(open("/workspace/answer.json"))
except Exception as e:
    out(False, f"no readable /workspace/answer.json: {e}")
    sys.exit(0)
got = ans.get(field)
if field == "first_request":
    # Any ISO 8601 form is accepted; it must be the same instant, to the second.
    try:
        t = datetime.fromisoformat(str(got).replace("Z", "+00:00"))
        if t.tzinfo is None:
            out(False, f"{got!r} has no time zone")
            sys.exit(0)
        ok = t.astimezone(timezone.utc).replace(microsecond=0) == datetime.fromisoformat(truth[field].replace("Z", "+00:00"))
    except ValueError:
        ok = False
    out(ok, "correct" if ok else f"{field} is {got!r}, which is wrong")
else:
    ok = str(got or "").strip().lower() == truth[field].lower()
    out(ok, "correct" if ok else f"{field} is {got!r}, which is wrong")
