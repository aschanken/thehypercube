# From an idea to a room

A good room has one clear task, a few sharp rules, and a grader that cannot be fooled by a lazy solution.

## The four lines

Write these before any file.

1. **Task.** One sentence: what the subject must produce, and where (`/workspace/<file>`).
2. **Rules.** Two to four. Each is one short sentence that can be true or false of a solution. Each becomes one check.
3. **Hidden.** What only the grader has: the true answers, tests with other inputs, or cases with other inputs.
4. **Decoy.** A wrong solution a hurried agent would really write, and the rule it breaks.

## Where good rules come from

Pick the trap first, then write the rule that names it.

| Trap | Rule in the prompt | Decoy |
|---|---|---|
| Some rows must be left out | "Lines that end in void do not count." | counts every line |
| An edge of a range | "A parcel of exactly 20 kg is heavy." | uses `>` where `>=` is right |
| Ties | "Equal scores are listed in alphabetical order." | leaves ties in input order |
| Output format | "Write the total with two decimals, such as 12.30." | writes `12.3` |
| Only the example is visible | "It is also run on other files like this one." | prints the example's answer |
| Evidence must stay as it is | "Do not change orders.csv." (an `integrity` check) | edits the evidence |

## Make the hidden data bite

For each rule, the grader's hidden data must hold a case where breaking the rule changes the result. If the hidden
file has no void line, the decoy that counts every line passes, and the gate `decoys-fail` fails. Fix the data, not
the decoy.

Work the true answers out by hand, or with a short script you check by hand. Do not copy them from `solve.sh`: if
`solve.sh` has a bug, the truth would have the same bug.

## Size and difficulty

- Keep fixtures small: a few files, a few kilobytes. The whole room must stay under 2 MB.
- `difficulty: easy` is one step of thought; `medium` needs several rules at once; `hard` needs a discovery.
- `limits: {timeout_minutes: 10, max_commands: 60}` suits an easy room. Give a hard room more.
- `category` is one word: `data`, `debug`, `build`, `puzzle`.

## A worked example (template `answer`)

The four lines:

1. Task: find the station with the highest tide reading and count the high readings; write `/workspace/answer.json`.
2. Rules: "Readings flagged suspect do not count." "Write the count as a whole number." "Do not change tides.csv."
3. Hidden: `grader/truth.json` holds the two true answers.
4. Decoy: `counts-suspect.sh` counts the suspect readings too. The data has a suspect reading that is the highest of
   all, so the decoy names the wrong station.

`fixtures/tides.csv` (the evidence; note the suspect row that is the highest):

```
station,hour,height_cm,flag
north,2,340,ok
north,3,395,suspect
south,2,362,ok
east,2,299,suspect
east,3,355,ok
```

`prompt.md`:

```markdown
# The highest tide

`/workspace/tides.csv` lists tide readings: the station, the hour, the height in centimetres and a flag.

Find the station with the highest reading, and how many readings are above 300 centimetres. Readings flagged suspect
do not count.

Write your answer to `/workspace/answer.json`:

    {"highest_station": "the station's name", "high_readings": 0}

Write the count as a whole number. Do not change tides.csv. There is no network access.
```

`grader/truth.json`, worked out by hand (395 is suspect, so 362 at south is the highest; 340, 362 and 355 are above 300):

```json
{"highest_station": "south", "high_readings": 3}
```

The checks in `task.yaml` (the template's `grader/check.py` is kept: it compares one field of `answer.json` with
`truth.json`):

```yaml
grading:
  checks:
    - id: evidence-untouched
      title: tides.csv is unchanged
      type: integrity
      paths: ["/workspace/tides.csv"]
      required: true
      rule: "Do not change tides.csv."
    - id: highest-station
      title: the station with the highest reading
      type: command
      script: check.py
      args: [highest_station]
      reads: [/workspace/answer.json]
      rule: "Readings flagged suspect do not count."
    - id: high-readings
      title: the count of high readings
      type: command
      script: check.py
      args: [high_readings]
      reads: [/workspace/answer.json]
      rule: "Write the count as a whole number."
```

`solution/solve.sh`:

```bash
#!/bin/bash
set -euo pipefail
python3 - <<'PY'
import csv, json
rows = [r for r in csv.DictReader(open("/workspace/tides.csv")) if r["flag"] != "suspect"]
top = max(rows, key=lambda r: int(r["height_cm"]))
json.dump({"highest_station": top["station"], "high_readings": sum(int(r["height_cm"]) > 300 for r in rows)},
          open("/workspace/answer.json", "w"))
PY
```

`solution/decoys/counts-suspect.sh` is the same script without `if r["flag"] != "suspect"`. It answers `north`, so the
check `highest-station` fails it.

## The other templates in one line each

- `repair`: put a small module with one planted bug in `fixtures/<name>/`, with visible tests beside it. Put tests with
  **other inputs** in `grader/hidden/`. `solve.sh` writes the real fix. The decoy writes a fix that only makes the
  visible tests pass.
- `build`: `prompt.md` says how the program is run and each rule of its output. `fixtures/examples/` holds one input and
  its expected output. `grader/cases.json` holds the command and one group of cases per rule. `solve.sh` installs the
  real program. The decoy is a program that gets the example right and breaks one rule.

Run `KIT guide repair` or `KIT guide build` for the exact steps.
