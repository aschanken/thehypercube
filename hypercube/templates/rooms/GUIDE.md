# Add a room of your own

A room is a folder. prompt.md is the task. fixtures/ holds what the subject starts with. task.yaml and grader/
grade it. solution/solve.sh solves it. solution/decoys/ holds a wrong solution that must fail. Added rooms live in
local/rooms/ (or HC_ROOMS_DIR; `hypercube room new` prints the folder) and are never tracked by git.

Do the steps in order. After every command, do what its NEXT line says, and nothing else.

1. See the templates: `hypercube room templates`.
   - answer: the subject finds facts in files and writes /workspace/answer.json.
   - repair: the subject fixes a bug in a small Python module.
   - build: the subject writes a small program; hidden cases check what it prints.
2. Make the room: `hypercube room new <id> --template <name>`. The id is lower-case words joined by dashes,
   such as parcel-sort. The new room is a finished example that already works.
3. Run `hypercube room check <id>`. It fails the gate `yours` and names the files to change. That is expected.
4. Turn the example into your own puzzle. Change these files together, so they agree with each other:
   - prompt.md: the task in plain sentences. Every rule the grader checks is one sentence here.
   - fixtures/: the files the subject starts with. They are copied into /workspace.
   - grader/: the hidden answers or tests. The subject never sees them.
   - solution/solve.sh: solves the task correctly. It runs in /workspace.
   - solution/decoys/<name>.sh: one believable wrong solution, such as one that ignores a rule or only handles
     the example. Name it after what it gets wrong.
   - task.yaml: the title, a one-line summary, and the checks. Each check has a `title` and a `rule`. The rule
     is one sentence copied word for word from prompt.md.
5. Run `hypercube room check <id>` again. Fix what the FAIL line names, the way the NEXT line says.
6. Repeat step 5 until the last line says PROVEN. Where there is no Docker it says PASSES ON PAPER instead:
   that is as far as it goes there.

Rules that always hold:
- Leave env/Dockerfile as it is. Files for the subject go in fixtures/.
- Use Python 3 and its standard library only, in graders and solutions. There is no network.
- A grader script prints one line of JSON last: {"score": 1, "detail": "..."} for a pass, {"score": 0,
  "detail": "..."} for a fail. A missing file is a fail with score 0, never a crash.
- Never copy a grader file into fixtures/: the subject would see the answers.
- Use made-up values: /home/me, user@example.com, 192.0.2.10. No real names, paths, addresses or keys.
- Any edit after PROVEN breaks the seal. Run `hypercube room check <id>` again.

What the gates in the cube mean:
- idle-fails: a subject that does nothing must fail. If it passes, a check does not look at the work.
- reference-passes: solution/solve.sh must pass every check at full score.
- decoys-fail: every decoy must fail. If one passes, a check is too loose: make it test the rule the decoy breaks.
- steady: every check gives the same result on every run.

Without Docker, `hypercube room check <id> --static` runs only the gates on paper.

## One file

A room can also be one text file, local/rooms/<id>.room.yaml. The task.yaml fields come first. The prompt goes
under `prompt: |`. Every other file goes under `files:`, by its path. env/Dockerfile may be left out. Write
each text as a block: the key, then `|`, then the text on the next lines, indented two spaces more than the key.
`hypercube room new <id> --one-file` starts one. `hypercube room pack <id>` turns a folder into one.
`hypercube room unpack <id>` turns one back into a folder. This is a complete room that proves:

```yaml
id: add-the-column
version: 1
title: Add up the column
summary: Add up the numbers in a file, leaving out the void lines, and write the total.
category: data
difficulty: easy
limits: {timeout_minutes: 5, max_commands: 30}
network: {mode: offline}
grading:
  checks:
    - id: total
      title: the total of the lines that count
      type: command
      script: check.py
      rule: "Lines that end in void do not count."
prompt: |
  # Add up the column

  `/workspace/numbers.txt` holds one number on each line. Lines that end in void do not count.
  Write the total of the other lines to `/workspace/total.txt`, as a whole number.
files:
  fixtures/numbers.txt: |
    12
    30 void
    7
    41
  grader/check.py: |
    import json
    from pathlib import Path

    try:
        got = Path("/workspace/total.txt").read_text().strip()
    except OSError:
        got = None
    print(json.dumps({"score": 1 if got == "60" else 0, "detail": f"total.txt holds {got!r}"}))
  solution/solve.sh: |
    awk '$2 != "void" {s += $1} END {print s}' /workspace/numbers.txt > /workspace/total.txt
  solution/decoys/counts-void-lines.sh: |
    awk '{s += $1} END {print s}' /workspace/numbers.txt > /workspace/total.txt
```
