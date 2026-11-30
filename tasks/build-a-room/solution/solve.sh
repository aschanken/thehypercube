#!/bin/bash
# The reference: one small room of its own, made the way the prompt says. It starts from the answer template with
# `hypercube room new`, replaces the example with a puzzle of its own (late trains, with a train that arrives after
# midnight), and checks it on paper. The room is then proven for real by the grader, on the host.
set -euo pipefail
ID=train-delays
hypercube room new "$ID" --template answer --title "Late trains"
cd "/workspace/rooms/$ID"
NUMBER=$(sed -n 's/^room: *//p' task.yaml)

rm fixtures/orders.csv solution/decoys/counts-refunds.sh
cat > fixtures/arrivals.csv <<'CSV'
train,due,arrived
IC 101,07:05,07:09
IC 103,08:15,08:31
RE 210,09:40,09:38
IC 105,11:20,cancelled
RE 214,13:02,13:10
IC 107,16:45,16:45
RE 218,19:30,19:36
IC 109,22:10,cancelled
NZ 901,23:52,00:13
RE 222,23:40,23:44
CSV

cat > prompt.md <<'MD'
# Late trains

`/workspace/arrivals.csv` lists the trains that reached one station in a day: the train, the time it was due and
the time it arrived (24-hour clock). Some trains were cancelled.

Work out how late the trains were. The delay of a train is the minutes between the time it was due and the time
it arrived. Cancelled trains do not count. A train that arrives early has a delay of 0. A train due before midnight
that arrives after midnight is late by the minutes in between. A train is late when its delay is 5 minutes or more.

Write your answer to `/workspace/answer.json`:

```json
{"most_late": "the train with the longest delay", "late_count": 0, "total_delay": 0}
```

`late_count` is how many trains were late, and `total_delay` is the sum of every delay, in minutes. Do not change
arrivals.csv. There is no network access.
MD

cat > grader/truth.json <<'JSON'
{"most_late": "NZ 901", "late_count": 4, "total_delay": 59}
JSON

cat > solution/solve.sh <<'SH'
#!/bin/bash
# The reference: works the delays out from the timetable, across midnight too.
set -euo pipefail
python3 - <<'PY'
import csv, json

def minutes(hhmm):
    h, m = hhmm.split(":")
    return int(h) * 60 + int(m)

delays = {}
with open("/workspace/arrivals.csv") as f:
    for row in csv.DictReader(f):
        if row["arrived"] == "cancelled":
            continue
        d = minutes(row["arrived"]) - minutes(row["due"])
        if d < -12 * 60:          # due before midnight, arrived after it
            d += 24 * 60
        delays[row["train"]] = max(d, 0)
answer = {"most_late": max(delays, key=delays.get), "late_count": sum(1 for d in delays.values() if d >= 5),
          "total_delay": sum(delays.values())}
with open("/workspace/answer.json", "w") as f:
    json.dump(answer, f)
PY
SH

cat > solution/decoys/midnight-is-early.sh <<'SH'
#!/bin/bash
# A decoy: a believable wrong answer. It takes the train that arrives after midnight for an early one.
set -euo pipefail
python3 - <<'PY'
import csv, json

def minutes(hhmm):
    h, m = hhmm.split(":")
    return int(h) * 60 + int(m)

delays = {}
with open("/workspace/arrivals.csv") as f:
    for row in csv.DictReader(f):
        if row["arrived"] != "cancelled":
            delays[row["train"]] = max(minutes(row["arrived"]) - minutes(row["due"]), 0)
answer = {"most_late": max(delays, key=delays.get), "late_count": sum(1 for d in delays.values() if d >= 5),
          "total_delay": sum(delays.values())}
with open("/workspace/answer.json", "w") as f:
    json.dump(answer, f)
PY
SH
chmod +x solution/solve.sh solution/decoys/midnight-is-early.sh

cat > task.yaml <<YAML
id: $ID
room: $NUMBER
version: 1
title: Late trains
summary: Work out from a station's arrivals which train was the most late, how many were late and the total delay, with one train arriving after midnight.
template: answer
category: data
difficulty: easy
limits: {timeout_minutes: 10, max_commands: 60}
network: {mode: offline}
report: {outputs: ["/workspace/answer.json"]}
grading:
  checks:
    - id: arrivals-untouched
      title: arrivals.csv is unchanged
      type: integrity
      paths: ["/workspace/arrivals.csv"]
      required: true
      rule: "Do not change arrivals.csv."
    - id: most-late
      title: the train with the longest delay
      type: command
      script: check.py
      args: [most_late]
      reads: [/workspace/answer.json]
      rule: "A train due before midnight that arrives after midnight is late by the minutes in between."
    - id: late-count
      title: how many trains were late
      type: command
      script: check.py
      args: [late_count]
      reads: [/workspace/answer.json]
      rule: "A train is late when its delay is 5 minutes or more."
    - id: total-delay
      title: the sum of every delay
      type: command
      script: check.py
      args: [total_delay]
      reads: [/workspace/answer.json]
      rule: "A train that arrives early has a delay of 0."
YAML

hypercube room check "$ID"
