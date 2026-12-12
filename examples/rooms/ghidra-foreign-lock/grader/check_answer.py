"""usage: check_answer.py <field>  -- one field of /workspace/answer.json against the truth, exactly."""
import json
import sys
from pathlib import Path

field = sys.argv[1]
truth = json.load(open(Path(__file__).parent / "truth.json"))


def out(ok, detail):
    print(json.dumps({"score": 1 if ok else 0, "detail": detail}))
    sys.exit(0)


try:
    ans = json.load(open("/workspace/answer.json"))
except Exception as e:
    out(False, f"no readable /workspace/answer.json: {e}")
if not isinstance(ans, dict):
    out(False, "/workspace/answer.json is not an object")
got = ans.get(field)
if not isinstance(got, str):
    out(False, f"{field} is missing or is not a string")
out(got == truth[field], "correct" if got == truth[field] else f"{field} is {got[:40]!r}, which the firmware does not accept")
