"""usage: check.py <field>: one field of /workspace/answer.json against grader/truth.json, which the subject never sees.

Numbers are compared as numbers (12.3 and 12.30 are the same); anything else as text, ignoring case and outer spaces.
The last line printed is the verdict: {"score": 0 or 1, "detail": "..."}."""
import json
import sys
from decimal import Decimal, InvalidOperation
from pathlib import Path


def verdict(ok, detail):
    print(json.dumps({"score": 1 if ok else 0, "detail": detail}))
    sys.exit(0)


field = sys.argv[1]
truths = json.loads((Path(__file__).parent / "truth.json").read_text())
if field not in truths:
    verdict(False, f"grader/truth.json has no {field!r}: add it, or give this check another field in task.yaml (args)")
truth = truths[field]


def same(got, want):
    try:
        return Decimal(str(got).strip()) == Decimal(str(want).strip())
    except InvalidOperation:
        return str(got).strip().lower() == str(want).strip().lower()


try:
    answer = json.loads(Path("/workspace/answer.json").read_text())
except (OSError, ValueError) as e:
    verdict(False, f"no readable /workspace/answer.json ({type(e).__name__})")
if not isinstance(answer, dict) or field not in answer:
    verdict(False, f"/workspace/answer.json has no {field!r}")
if same(answer[field], truth):
    verdict(True, f"{field} is right")
verdict(False, f"{field} is {answer[field]!r}, which is wrong")
