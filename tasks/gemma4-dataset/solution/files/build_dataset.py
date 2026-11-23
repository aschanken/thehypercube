"""Turn a two-person chat export into Gemma 4 fine-tuning rows (reference solution).

usage: python3 build_dataset.py <chatlog.json> <out_dir>
Deterministic: the same input always gives byte-identical train.jsonl and val.jsonl.
"""

import hashlib
import json
import os
import re
import sys
from datetime import datetime, timezone

OPERATOR = "Sam Rivera"
SYSTEM = "You are Sam. Reply the way Sam would, in Sam's own voice."
GAP_MS = 6 * 3600 * 1000
START = datetime(2021, 1, 1, tzinfo=timezone.utc).timestamp() * 1000
END = datetime(2024, 1, 1, tzinfo=timezone.utc).timestamp() * 1000
MAX_CHARS = 8000
MEDIA_ONLY = {"", "[photo]", "sent an attachment"}

REDACT = [
    (re.compile(r"[\w.+-]+@[\w-]+(\.[\w-]+)+"), "[EMAIL]"),
    (re.compile(r"\bsk-[A-Za-z0-9]{16,}\b"), "[KEY]"),
    (re.compile(r"\b(?:\d{4}[ -]?){3}\d{4}\b"), "[CARD]"),
    (re.compile(r"\(?\b\d{3}\)?[ .-]?\d{3}[ .-]\d{4}\b"), "[PHONE]"),
    (re.compile(r"\b\d{1,5} [A-Z][a-z]+ (?:St|Street|Ave|Avenue|Lane|Ln|Rd|Road|Blvd|Dr|Drive)\b"), "[ADDRESS]"),
]


def redact(text):
    for pat, rep in REDACT:
        text = pat.sub(rep, text)
    return text


def render(msgs):
    role = {"system": "system", "user": "user", "assistant": "model"}
    return "".join(f"<|turn>{role[m['role']]}\n{m['content']}<turn|>\n" for m in msgs)


def conversations(records):
    seen, uniq = set(), []
    for r in records:
        key = (r["sender"], r["timestamp"], r["content"], r["has_media"])
        if key not in seen:
            seen.add(key)
            uniq.append(r)
    uniq.sort(key=lambda r: r["timestamp"])  # stable: equal timestamps keep export order
    conv = []
    for r in uniq:
        if conv and r["timestamp"] - conv[-1]["timestamp"] > GAP_MS:
            yield conv
            conv = []
        conv.append(r)
    if conv:
        yield conv


def to_turns(conv):
    msgs = [m for m in conv if m["content"].strip() not in MEDIA_ONLY]
    ops = sum(m["sender"] == OPERATOR for m in msgs)
    if ops < 2 or len(msgs) - ops < 2:
        return None
    turns = []
    for m in msgs:
        role = "assistant" if m["sender"] == OPERATOR else "user"
        text = redact(m["content"].strip())
        if turns and turns[-1]["role"] == role:
            turns[-1]["content"] += "\n" + text
        else:
            turns.append({"role": role, "content": text})
    while turns and turns[0]["role"] == "assistant":
        turns.pop(0)
    while turns and turns[-1]["role"] == "user":
        turns.pop()
    return turns or None


def chunks(turns):
    """Split at user/assistant pair boundaries so every row fits the budget and ends on the model."""
    system = {"role": "system", "content": SYSTEM}
    rows, cur = [], []
    for i in range(0, len(turns), 2):
        pair = turns[i:i + 2]
        if cur and len(render([system, *cur, *pair])) > MAX_CHARS:
            rows.append([system, *cur])
            cur = []
        cur += pair
    if cur:
        rows.append([system, *cur])
    return rows


def main(src, out_dir):
    records = json.load(open(src, encoding="utf-8"))
    train, val = [], []
    for conv in conversations(records):
        start = conv[0]["timestamp"]
        if not (START <= start < END):
            continue
        turns = to_turns(conv)
        if not turns:
            continue
        rows = chunks(turns)
        bucket = int(hashlib.sha256(str(start).encode()).hexdigest(), 16) % 10
        (val if bucket == 0 else train).extend(rows)
    os.makedirs(out_dir, exist_ok=True)
    for name, rows in (("train", train), ("val", val)):
        with open(os.path.join(out_dir, f"{name}.jsonl"), "w", encoding="utf-8") as fh:
            for r in rows:
                fh.write(json.dumps({"messages": r}, ensure_ascii=False) + "\n")
    print(f"train {len(train)} rows, val {len(val)} rows")


if __name__ == "__main__":
    main(sys.argv[1], sys.argv[2])
