---
name: hypercube-room-builder
description: "Build and prove Hypercube eval rooms as zips for the Dock."
version: 1.0.0
author: TheHypercube
license: MIT
platforms: [linux, macos]
metadata:
  hermes:
    tags: [Hypercube, Evaluation, Benchmark, Rooms, Docker, Agent-Testing]
    category: software-development
    related_skills: [test-driven-development, systematic-debugging]
prerequisites:
  commands: [python3, docker]
---

# Build a Hypercube room

TheHypercube is an evaluation suite. Each task is a **room**: a sandbox an agent (the **subject**) is shut in, with a
task to do and hidden checks that grade the work. You build a room as a folder, prove it, and hand the person one
`.zip` they install by dropping it on the **Dock** of the control room.

## When to Use

- The person asks for a new Hypercube room, eval room, eval task or benchmark task.
- The person asks to turn an idea, a bug or a puzzle into something agents are tested on.
- The person asks for a room `.zip` for the Dock.

Not for running evaluations or campaigns. This skill only makes rooms.

## The one tool

Every step is one command of the kit. Run it with the `terminal` tool, exactly as written:

```bash
python3 ${HERMES_SKILL_DIR}/scripts/roomkit.py <command>
```

Below, `KIT` stands for `python3 ${HERMES_SKILL_DIR}/scripts/roomkit.py`.

| Command | What it does |
|---|---|
| `KIT doctor` | Checks that the suite and Docker are here. Run it first. |
| `KIT new <id> --template <name>` | Starts a room folder from a working example. Prints the folder. |
| `KIT check <id>` | Runs every gate. Prints `ok` or `FAIL` per gate, then one `NEXT:` line. |
| `KIT zip <id>` | Zips a proven room and checks the zip the way the Dock will. |
| `KIT list` | The rooms you have and their state. |
| `KIT guide <template>` | The suite's own guide, with that template's steps. |

Do not call `hypercube` yourself. Do not write a zip yourself. Do not set environment variables.

## The procedure

Follow the steps in order. Do not skip one.

1. **Doctor.** Run `KIT doctor`. If it prints `FAIL` or `STOP`, stop and tell the person what it said.

2. **Plan the room in four lines**, before any file. Write them in your reply:
   - Task: what the subject must produce, in one sentence.
   - Rules: two to four rules, each one short sentence. Each rule gets one check.
   - Hidden: what the grader knows that the subject cannot see (true answers, hidden tests, hidden cases).
   - Decoys: for each rule, a believable wrong solution that breaks it. Keep the one to three that a hurried agent is
     most likely to write.

   If you cannot name a decoy, the room is too vague. Make the rules sharper first. A rule with no decoy is checked
   by nothing that can fail: make sure the hidden data still holds a case where breaking it changes the result.

3. **Pick the template** that fits the plan:

   | Template | The subject must | The grader holds |
   |---|---|---|
   | `answer` | find facts in files and write `/workspace/answer.json` | the true answers |
   | `repair` | fix a bug in a small Python module | hidden tests with other inputs |
   | `build` | write a small program | hidden input and output cases |

4. **Start it.** Pick an id: lower-case words joined by dashes, such as `parcel-sort`. Run
   `KIT new <id> --template <name>`. It prints the folder and the numbered steps for that template.

5. **Read the example first.** List the folder with `ls -R <folder>`, then read every file it lists with
   `read_file`. Do not guess file names. The example is a complete, working room. Your room keeps the same shape with
   your own puzzle in it.

6. **Make it yours.** Change the files together so they agree with each other. Write each file whole with
   `write_file`. Delete or rename the example's files that you replace (`rm`, `mv` in the terminal). End every text
   file with a newline: an `.expected` file without one never matches what a program prints.

   | File | What goes in it |
   |---|---|
   | `prompt.md` | The task as the subject reads it. Every rule is one sentence here. |
   | `fixtures/` | What the subject starts with. It is copied to `/workspace`. |
   | `grader/` | Hidden answers and check scripts. The subject never sees it. It is at `/hc/grader` while grading. |
   | `solution/solve.sh` | A correct solution. It runs in `/workspace`. |
   | `solution/decoys/<name>.sh` | A wrong solution that must fail. Name it after its mistake, such as `ignores-void.sh`. |
   | `task.yaml` | Title, one-line summary, and the checks. Each check has `id`, `title` and `rule`. |
   | `env/Dockerfile` | Never change it. |

7. **Check.** Run `KIT check <id>` with the terminal `timeout` set to `900`. If the terminal says it went to the
   background, wait for it with `process_manage` (action `wait`, the session id it gave). Read the last two lines.

8. **Do what `NEXT:` says, then check again.** Fix only the first `FAIL`. Repeat steps 7 and 8 until the last line
   starts with `PROVEN`. If the same gate fails three times, read `references/gates.md` in this skill.

9. **Zip.** Run `KIT zip <id>`. It must print `ZIP READY:` and the path. If it prints `NOT ZIPPED`, do what its
   `NEXT:` line says.

10. **Report.** Tell the person: the zip's path, what the room tests, each rule, each decoy and what it gets wrong.
    Tell them to drop the zip on the Dock and press install. Do not install it yourself.

## Rules that always hold

- A check's `rule:` in `task.yaml` is a sentence copied **word for word** from `prompt.md`. Change both together.
- Answers go under `grader/` only. Never under `fixtures/`. The subject can read everything in `fixtures/`.
- Python 3 standard library only, in graders and solutions. No `pip`. No network.
- A grader script prints one line of JSON last: `{"score": 1, "detail": "..."}` to pass, `{"score": 0, "detail": "..."}`
  to fail. When the subject's file is missing it prints score 0. It never crashes.
- The grader must test on data the subject never saw. A check that only looks at the example lets a decoy pass.
- No clocks and no randomness in graders or solutions: every run must give the same result.
- Made-up values only: `/home/me`, `user@example.com`, `192.0.2.10`. No real names, paths, addresses or keys.
- Do not write a `room:` number, and do not write `needs:`, `services:` or `where: host` in `task.yaml`.
- If the idea needs a large tool in the room (a compiler, a JDK, Ghidra), stop and tell the person: that is a
  download they must approve on the Dock, and this skill does not make such rooms.
- Any edit after `PROVEN` breaks the proof. Run `KIT check <id>` again before `KIT zip <id>`.

## What the gates mean

On paper (instant): `shape` the files load; `yours` the example was replaced; `rules` each rule is in the prompt;
`sealed-off` no answer is in the subject's reach; `portable` no real names or paths; `scoring` a check counts and there
is a decoy; `contained` the room runs only inside the sandbox.

In the cube (Docker, about a minute): `builds`; `idle-fails` doing nothing must fail; `reference-passes` `solve.sh`
must pass every check; `decoys-fail` every decoy must fail; `steady` the same result on every run.

## Pitfalls

- **`yours` fails after you edited**: a file of the example is still there, or `task.yaml` or `solve.sh` still uses the
  example's names. Rename them to your puzzle's names.
- **`rules` fails**: the rule and the prompt differ by a word or a full stop. Copy the sentence from `prompt.md`.
- **`reference-passes` fails**: read the check's message in the `NEXT:` line. Decide which is wrong, `solve.sh` or the
  grader's truth, by working the answer out by hand. Fix that one. Never change the truth just to match `solve.sh`.
- **`decoys-fail` fails**: the grader is too loose. Add hidden data where the decoy's mistake changes the result.
- **A decoy crashed**: a decoy ends once it has written its wrong solution. Never end it with a test of its own
  (`| diff - ...expected`): when its mistake shows on the example, that test stops it with an error, and the gate
  fails. Delete that last line; leave `set -euo pipefail`.
- **`idle-fails` fails**: a check passes when nothing was done. Make it fail when the subject's file is missing.
- **The check times out**: you forgot `timeout: 900` on the terminal call. Run it again with it.
- **`WAIT:` line**: a campaign is using the cube. Do not edit. Tell the person and stop, or check again later.

## Verification

The room is done only when both are true:

1. `KIT check <id>` ended with `PROVEN`.
2. `KIT zip <id>` printed `ZIP READY:` after that, with no edit in between.

Never tell the person a room is ready without those two lines in your own terminal output.

## More

- `references/designing-a-room.md`: how to get from an idea to rules, hidden data and decoys, with a worked example.
- `references/gates.md`: every gate, why it fails, and the fix.
