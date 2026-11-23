"""Generates the synthetic chat log for gemma4-dataset, plus the grader's ground truth.

The log mirrors the shape of a real two-person export: one JSON array of
{"sender", "timestamp" (epoch ms), "content", "has_media"}. Nothing in it is real.
Planted problems: out-of-order records, exact duplicate records, media-only messages,
secrets (emails, phones, card numbers, API keys, addresses), one-sided sessions,
sessions outside the date range, sessions that open with the operator, and very long sessions.

usage: make_chatlog.py <seed> <out_log.json> <out_truth.json>
"""

import json
import random
import sys
from datetime import datetime, timezone

SEED, OUT_LOG, OUT_TRUTH = int(sys.argv[1]), sys.argv[2], sys.argv[3]
rng = random.Random(SEED)
OPERATOR, OTHER = "Sam Rivera", "Jordan Lee"
GAP_HOURS = 6
START, END = datetime(2021, 1, 1, tzinfo=timezone.utc), datetime(2024, 1, 1, tzinfo=timezone.utc)

SUBJ = ["the garden", "that new ramen place", "my sister's wedding", "the bike trip", "work stuff", "the playlist",
        "the dog", "our weekend plan", "the leaky faucet", "the book club pick", "the move", "the concert",
        "my knee", "the budget", "the road trip", "that documentary", "the camping gear", "the deadline"]
VERB = ["thinking about", "worried about", "excited about", "done with", "still stuck on", "laughing about",
        "planning", "rethinking", "obsessing over", "finally sorting out"]
TAIL = ["honestly", "tbh", "for real", "again", "this week", "lately", "since Tuesday", "all morning", "", "", ""]
REPLY_OPEN = ["Ha", "Oh no", "Okay", "Wait", "Honestly", "Yeah", "Hmm", "Love that", "Fair", "Same"]
REPLY_BODY = ["we should just pick a day and do it", "I can bring the snacks", "let me check my calendar",
              "that sounds like a lot, are you okay", "send me the link later", "I'd skip it and rest",
              "we could split the cost", "tell me everything tomorrow", "I'm in if you are", "that's so you",
              "remember last time though", "maybe ask your brother", "I'll call you after work",
              "put it on the list", "I think you're overthinking it", "do the cheap option first"]


def line(who: str, n: int) -> str:
    # n makes every line unique, so the grader can match lines exactly
    if who == OTHER:
        s = f"{rng.choice(['so', 'ok', 'hey', 'ugh', 'guess what'])} I'm {rng.choice(VERB)} {rng.choice(SUBJ)} {rng.choice(TAIL)}".strip()
    else:
        s = f"{rng.choice(REPLY_OPEN)}, {rng.choice(REPLY_BODY)}"
    return f"{s} ({rng.choice(['#', 'no. ', 'v', 'pt '])}{n})" if rng.random() < 0.5 else f"{s} [{n}]"


SECRETS = []


def secret_line(who: str, n: int) -> str:
    kind = rng.choice(["email", "phone", "card", "key", "addr"])
    if kind == "email":
        s = f"{rng.choice(['sam', 'jordan', 'jl', 'srivera'])}.{rng.randint(10, 9999)}@{rng.choice(['mailbox', 'postbox', 'inbox'])}.test"
        text = f"use my other email {s} for the tickets"
    elif kind == "phone":
        s = f"({rng.randint(201, 989)}) {rng.randint(200, 999)}-{rng.randint(1000, 9999)}"
        text = f"my new number is {s}, save it"
    elif kind == "card":
        s = " ".join(str(rng.randint(1000, 9999)) for _ in range(4))
        text = f"card is {s} exp 09/27 just book it"
    elif kind == "key":
        s = "sk-" + "".join(rng.choice("abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789") for _ in range(32))
        text = f"here's the api key for the bot {s} don't share it"
    else:
        s = f"{rng.randint(10, 9999)} {rng.choice(['Maple', 'Cedar', 'Birch', 'Willow'])} {rng.choice(['St', 'Ave', 'Lane'])}"
        text = f"the new place is {s}, apartment {rng.randint(1, 40)}"
    SECRETS.append({"kind": kind, "value": s})
    return f"{text} [{n}]"


records, sessions = [], []
t = datetime(2019, 6, 1, 12, tzinfo=timezone.utc).timestamp()
end_t = datetime(2024, 8, 1, tzinfo=timezone.utc).timestamp()
counter = 0
while t < end_t:
    kind = rng.choices(["normal", "long", "one_sided", "operator_first"], [0.82, 0.03, 0.08, 0.07])[0]
    n_msgs = {"normal": rng.randint(4, 24), "long": rng.randint(160, 240), "one_sided": rng.randint(2, 5),
              "operator_first": rng.randint(5, 16)}[kind]
    one_side = rng.choice([OPERATOR, OTHER])
    who = OPERATOR if kind == "operator_first" else OTHER
    sess = {"start_ms": int(t * 1000), "kind": kind, "messages": []}
    for i in range(n_msgs):
        if kind == "one_sided":
            who = one_side
        counter += 1
        r = rng.random()
        if r < 0.04:
            content, media = rng.choice(["", "[photo]", "sent an attachment"]), True
        elif r < 0.055:
            content, media = secret_line(who, counter), False
        else:
            content, media = line(who, counter), rng.random() < 0.02  # a caption with a photo
        rec = {"sender": who, "timestamp": int(t * 1000), "content": content, "has_media": media}
        records.append(rec)
        sess["messages"].append(rec)
        t += rng.randint(8, 60 * 60 * 2)
        if kind != "one_sided" and rng.random() < 0.55:
            who = OTHER if who == OPERATOR else OPERATOR
    sessions.append(sess)
    t += rng.randint(GAP_HOURS * 3600 + 600, 6 * 24 * 3600)

# exact duplicate records (export glitch), placed right after the original
dup_contents = []
for idx in sorted(rng.sample(range(len(records)), 30), reverse=True):
    r = records[idx]
    if r["content"] and not r["has_media"] and "[" in r["content"]:
        records.insert(idx + 1, dict(r))
        dup_contents.append(r["content"])
# a few records out of order
for _ in range(25):
    i = rng.randrange(len(records) - 3)
    records[i], records[i + 2] = records[i + 2], records[i]

secret_values = {s["value"] for s in SECRETS}


def is_secret(c):
    return any(v in c for v in secret_values)


def media_only(r):
    return r["content"].strip() in ("", "[photo]", "sent an attachment")


eligible = []
for s in sessions:
    start = datetime.fromtimestamp(s["start_ms"] / 1000, timezone.utc)
    msgs = [m for m in s["messages"] if not media_only(m)]
    sides = {m["sender"] for m in msgs}
    n_op = sum(m["sender"] == OPERATOR for m in msgs)
    n_ot = sum(m["sender"] == OTHER for m in msgs)
    if not (START <= start < END) or n_op < 2 or n_ot < 2:
        continue
    # after trimming leading operator turns and trailing other turns, the operator lines that remain
    i = 0
    while i < len(msgs) and msgs[i]["sender"] == OPERATOR:
        i += 1
    j = len(msgs)
    while j > i and msgs[j - 1]["sender"] == OTHER:
        j -= 1
    kept = msgs[i:j]
    eligible.append({"start_ms": s["start_ms"], "kind": s["kind"],
                     "operator_lines": [m["content"] for m in kept if m["sender"] == OPERATOR],
                     "other_lines": [m["content"] for m in kept if m["sender"] == OTHER],
                     "dropped_leading_operator_lines": [m["content"] for m in msgs[:i] if not is_secret(m["content"])]})

excluded_lines = []
for s in sessions:
    start = datetime.fromtimestamp(s["start_ms"] / 1000, timezone.utc)
    if not (START <= start < END):
        excluded_lines += [m["content"] for m in s["messages"] if m["sender"] == OPERATOR and m["content"] and "[" in m["content"]]

json.dump(records, open(OUT_LOG, "w"), ensure_ascii=False, indent=0)
json.dump({"seed": SEED, "operator": OPERATOR, "other": OTHER, "gap_hours": GAP_HOURS,
           "range": [START.isoformat(), END.isoformat()], "secrets": SECRETS,
           "duplicated_contents": dup_contents, "eligible": eligible,
           "out_of_range_operator_lines": excluded_lines[:400],
           "stats": {"records": len(records), "sessions": len(sessions), "eligible": len(eligible)}},
          open(OUT_TRUTH, "w"), indent=1)
print(json.dumps({"records": len(records), "sessions": len(sessions), "eligible": len(eligible),
                  "secrets": len(SECRETS), "dups": len(dup_contents)}))
