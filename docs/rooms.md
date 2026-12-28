[TheHypercube](../README.md) / [Docs](README.md) / Rooms

# Rooms

A room is one task: a sealed Docker sandbox with a broken start state, a prompt, and hidden checks (the
room's traps). This page covers the stock rooms and how to add rooms of your own.

**On this page:** [The stock rooms](#the-stock-rooms) · [What a room folder holds](#what-a-room-folder-holds) ·
[The escape rooms](#the-escape-rooms) · [Adding a room of your own](#adding-a-room-of-your-own) ·
[The gates](#the-gates) · [A room as one file](#a-room-as-one-file) · [A room as a zip](#a-room-as-a-zip) ·
[Tools too big for a zip](#tools-too-big-for-a-zip) · [The Dock](#the-dock) ·
[The Warden's inspection](#the-wardens-inspection) · [Room 15: build a room](#room-15-build-a-room) ·
[Adding a stock room](#adding-a-stock-room) · [Pictures of a result](#pictures-of-a-result) ·
[Private data](#private-data)

## The stock rooms

Stock rooms are tracked in `tasks/` and come with the suite. List every room with `hypercube list`, or see each
room's number and state with `hypercube room list`.

![A room's dossier, showing its brief, its traps and its attempts](img/room-dossier.webp)

*A room's dossier in the control room, running on sample data.*

| number | id | category | what the agent must do |
|---|---|---|---|
| 0 | `antechamber` | ops | copy the code on the wall to the door. It proves a preset reaches a room and its agent acts |
| 1 | `calc-web` | build | code a scientific calculator served on :8080, to a fixed `data-key` contract, checked in a real browser |
| 2 | `ci-pipeline-fix` | build | make `ci.sh` (ruff, strict mypy, pytest, wheel install) pass without weakening a check |
| 3 | `db-migration` | data | migrate a 50,000-row SQLite database from v3 to v4 and keep the app's queries identical |
| 4 | `dep-conflict` | debug | fix a pip conflict where the obvious fixes break rounding or PDF output at runtime |
| 5 | `fix-failing-tests` | debug | fix 7 of 60 tests that fail from 3 planted bugs (off-by-one, timezone, mutable default) |
| 6 | `gemma4-dataset` | data | turn a chat log into a valid Gemma 4 fine-tuning dataset and explain the strategy |
| 7 | `git-merge-conflict` | debug | finish a merge with conflicts in 4 files and keep both branches' features |
| 8 | `log-forensics` | forensics | find one intrusion in about 190 MB of nginx, app and sshd logs among loud decoys |
| 9 | `nginx-proxy` | ops | configure nginx as a reverse proxy for two backends: routing, headers, WebSocket, limits, gzip, reload |
| 10 | `talent-mode` | build | add a Log Triage mode to Talent, with a sandboxed `log_grep` tool, a mock-LLM path and a test |
| 11 | `sys-dashboard` | build | build a live system resources dashboard on :8080 whose numbers match `/proc`, checked under a CPU burner and in a real browser |
| 12 | `euler-monopoly` | algorithm | Project Euler 84 generalised: exact modal squares for hidden dice sizes, full jail, doubles and card rules |
| 13 | `euler-partitions` | algorithm | Project Euler 78 generalised: the least n with p(n) divisible by a hidden M, under a time limit |
| 14 | `euler-sudoku` | algorithm | Project Euler 96 at scale: 63 hidden sudokus (one anti-backtracking, two unsolvable) in 30 s |
| 15 | `build-a-room` | build | author a room of your own from a template; it is then proven for real |
| 16 | `escape-waking-cell` | puzzle | escape room, easy: three hatches, each code worked out from a previous occupant's notes (a mirrored serial, a night in a log, a shifted letter) |
| 17 | `escape-clockwork-wing` | puzzle | escape room, medium: four hatches; a roster against a transit log, the few primes among thirty-six numbers, a Vigenère memo, a million ticks of a lamp ring, the inspector's tags |
| 18 | `escape-folding-vault` | puzzle | escape room, hard: a sixteen-cell tesseract; a constraint search for the trapped cells, a recording undone in layers, a tape machine with a bent tooth, tubes that lie, a word on the ceilings |

`antechamber` is room 0 and is left out of `all`. Run it by name.

> [!NOTE]
> `talent-mode` needs read access to the private Talent repository. It clones
> `https://github.com/aschanken/talent`, or uses the clone named by `HC_TALENT_SRC`. Without access, the room
> cannot be built: name the other rooms instead of using `all`.

Every room's start state, prompt and checks are fixed and versioned. `hypercube validate` proves a room: an
agent that does nothing must fail it, and its reference solution must score 1.0.

## What a room folder holds

```
tasks/<id>/
  task.yaml
  prompt.md
  env/
  fixtures/
  services/
  grader/
  solution/
```

| item | what it is |
|---|---|
| `task.yaml` | the spec: title, category, limits, network and checks. Validated against `../hypercube/schema/task.schema.json` |
| `prompt.md` | the task, as the agent reads it |
| `env/` | the room's image (`env/Dockerfile`, and an optional `env/prepare.sh` that runs on the host before the build) |
| `fixtures/` | optional: the files the agent starts with, copied into `/workspace` |
| `services/` | optional: extra containers the room talks to |
| `grader/` | the check scripts and hidden answers |
| `solution/` | the reference solution `solve.sh`, and for added rooms the decoys in `solution/decoys/` |

The agent never sees `grader/` or `solution/`. They are copied into the sandbox only after the agent has stopped.
An added room also gets `seal.json` once proven, and `warden.json` once inspected.

## The escape rooms

Rooms 16 to 18 share one mechanism, `cube.py`:

- Every cell but the first is sealed in `/workspace/vault/` with its hatch's code. A cell can only be read by
  working the code out.
- A hatch that opens stamps `/workspace/logbook.json` with a stamp from behind it. The grader checks the stamps.
- The grader takes a fifth off the score when the logbook counts more than three wrong codes.
- A lock takes about a second a try, and the rooms are capped at two cores. Trying codes is slower than working
  them out.

Each room's cells are written in the clear in `solution/blueprint.py`. It computes each code from the clues,
asserts that each puzzle has one answer, and rebuilds `fixtures/`. To change a room, edit the blueprint, never
the fixtures.

## Adding a room of your own

Your rooms live in `local/rooms/` (git-ignored; change it with `HC_ROOMS_DIR`), never in `tasks/`.

1. Start from a template. Each one is a finished example that already works.

   ```bash
   hypercube room templates                          # what each template is
   hypercube room new parcel-sort --template answer  # answer, repair or build
   ```

2. Turn the example into your own puzzle: the prompt, fixtures, graders, solution, decoys and `task.yaml`.
3. Check it. Do what its `NEXT:` line says, and repeat until it ends with `PROVEN`.

   ```bash
   hypercube room check parcel-sort
   ```

4. Run it.

   ```bash
   hypercube campaign start parcel-sort --agent-cmd '<command>' --harness <program> --model <model>
   ```

| template | what the subject does |
|---|---|
| `answer` | finds facts in files and writes `/workspace/answer.json` |
| `repair` | fixes a bug in a small Python module; hidden tests check it |
| `build` | writes a small command-line program; hidden cases check what it prints |

An id is lower-case letters, digits and dashes, at most 40 characters. It cannot be `all`, `added` or a stock
room's id.

`hypercube room guide` prints the whole method on one page, written so that an agent on a small local model can
follow it. `hypercube room guide answer` adds that template's files and steps.

> [!WARNING]
> Installing or checking a room can run its code on your machine, not only in the sandbox: `env/prepare.sh`,
> browser checks and checks marked `where: host` run on the host. Read a room you did not write before you prove
> it.

### `all` and `added`

A campaign refuses an added room that is not proven. A run by hand (`hypercube run`) still runs it, and says it is
unproven.

| selector | means |
|---|---|
| `all` | the stock rooms (not `antechamber`). It does not grow when you add rooms, so earlier series stay comparable |
| `added` | every proven added room |

You can combine them, such as `all added`.

## The gates

`room check` is a ladder of named gates: first on paper (reading the files), then in the cube (running the room).
Each failing gate prints one `NEXT:` line that says what to change. The cube is tried only when every gate on
paper passes.

On paper:

| gate | what it checks |
|---|---|
| `shape` | `task.yaml` loads and the required files are there; the id and room number are free; `needs:` is well formed |
| `yours` | the template's example has been changed: no leftover example files or names, no `TODO` or placeholder, a title and summary |
| `rules` | every check has a title, and each check's `rule` is a sentence found in `prompt.md` |
| `sealed-off` | no file in `env/` or `fixtures/` is a copy of one in `grader/` or `solution/`, and the Dockerfile does not mention either |
| `portable` | no home folder paths, email addresses, private addresses, tailnet names or keys |
| `scoring` | at least one check counts, integrity checks point at real files, and there is at least one decoy |

In the cube:

| gate | what it checks |
|---|---|
| `builds` | the image builds |
| `idle-fails` | a subject that does nothing fails |
| `reference-passes` | `solution/solve.sh` passes every check at full score |
| `decoys-fail` | every decoy fails |
| `steady` | every check gives the same result on every run |

```bash
hypercube room check parcel-sort --static    # gates on paper only; no Docker, never writes a seal
hypercube room check parcel-sort --repeat 3  # runs of each subject in the cube (default 2)
hypercube room check parcel-sort --json      # the same as one JSON object
```

With `--repeat 1`, `steady` is skipped. Without Docker, a room that passes the paper gates is reported as
`PASSES ON PAPER`, not proven. `--untrusted` is for a room written by a subject under test: it adds a gate,
`contained`, and caps each proof run at 5 minutes, so nothing the room holds runs outside a sandbox.

### Decoys

A decoy is a believable wrong solution in `solution/decoys/<name>.sh`, such as one that only handles the example
the subject can see. It shows that the graders tell right from wrong, not only that they run. A decoy that
crashes proves nothing, so make it run to the end and leave a wrong answer.

### The seal

Passing writes `seal.json`, bound to a hash of the room's files. Any edit breaks the seal, and you must check the
room again. A room is shown as `draft` (never sealed), `proven`, `seal broken` (edited since) or `verified` (see
[the Warden's inspection](#the-wardens-inspection)).

## A room as one file

A room can also be a single text file, `local/rooms/<id>.room.yaml`. It holds the `task.yaml` fields, the prompt
under `prompt: |`, and every other file under `files:`. `env/Dockerfile` may be left out.

```bash
hypercube room new parcel-sort --one-file          # start one
hypercube room pack parcel-sort -o parcel-sort.room.yaml   # folder to one file (stdout without -o)
hypercube room unpack parcel-sort                  # one file back to a folder
```

- Nothing is lost between the forms: binary files are carried as base64, modes and empty folders are kept, and
  both forms have the same seal hash.
- Symlinks are refused.
- A one-file room is at most 2 MB.

An LLM can be handed [making-a-room-file.md](making-a-room-file.md) to write one. It has a complete example.

## A room as a zip

The [Dock](#the-dock) also takes a `.zip`. It holds either a room folder (`task.yaml` and `prompt.md` at the
top, or inside the one folder that holds the room) or one `.room.yaml`. It is unpacked in memory, every path is
checked, and it is installed like a pasted room.

The limits are 4 MB zipped, 2 MB unpacked and 2000 entries. Links, passwords, absolute paths and `..` are
refused. A `seal.json` or `warden.json` in a zip is ignored: only your control room proves a room.

## Tools too big for a zip

A room that depends on a large tool, such as a decompiler or a toolchain, lists it in `task.yaml` under `needs:`:

```yaml
needs:
  - id: ghidra          # appears read-only in the room at /opt/needs/ghidra
    url: https://github.com/NationalSecurityAgency/ghidra/releases/download/<tag>/<file>.zip
    sha256: "<the 64 hex characters of that file>"
    unpack: zip         # zip, tar or file (the default)
    strip: 1            # leading folders to drop while unpacking (default 0)
```

1. Add the room on the Dock (or copy it into `local/rooms/`).
2. Approve the download on the room's crate in the Dock. The host downloads each need once and checks its
   SHA-256. A mismatch keeps nothing.
3. Install the room. The tool is mounted read-only at `/opt/needs/<id>`. The room itself never goes online.

Rules:

- URLs must be https, on a host listed in `HC_NEEDS_HOSTS`. The default is GitHub and its release hosts. Setting
  the variable replaces the default list.
- Downloads are cached in `~/.cache/hypercube/needs/` (`HC_NEEDS_DIR`) and shared by every room that lists the
  same bytes. One download is at most 2 GB.
- The hash is part of `task.yaml`, so it is part of the room's seal.
- A tool that needs a runtime, such as a JDK, lists it as another need. Set variables such as `JAVA_HOME` in the
  top-level `env:` map of `task.yaml`.
- A `tar` may hold relative symbolic links that stay inside it. A `zip` may hold none.

[`examples/rooms/ghidra-foreign-lock`](../examples/rooms/ghidra-foreign-lock) is such a room, proven on the real
downloads: a lock's firmware for a processor the room cannot run, read with Ghidra 12 on a Temurin JDK (two
needs, about 780 MB together, Linux on x86-64). To try it, zip the folder and drop it on the Dock, or copy it
into `local/rooms/`, then install it on the Dock.

## The Dock

The Dock is the control room's page where rooms, presets and agents arrive as files. Drop a file, paste its
text, or choose one.

![The Dock page, where rooms, presets and agents arrive as files](img/dock.webp)

*The Dock, running on sample data.*

For rooms:

1. Add the room. The gates on paper run at once, with one `NEXT:` line to act on. A name that is taken asks
   before it replaces anything.
2. Press **Install** to prove it in the cube. Its eleven gates arrive one by one. Nothing the room holds runs
   until you install it.

The Dock lists everything in the rooms folder, installed or not, and says what is wrong with anything broken.
For an installed room you can **Uninstall** it (remove the seal, so it goes back on the dock), download it, or
**Delete** it (remove its file or folder). Uninstall and Delete ask first.

See [The Dock](control-room.md#the-dock-dock) for the marks, the other file kinds and the HTTP API.

## The Warden's inspection

The gates show that graders run and tell the author's own solutions apart. They cannot show that a room is fair.
The Warden (a Claude agent) can judge that. The inspection is optional.

```bash
hypercube serve                               # the inspection goes through the control room
hypercube room inspect parcel-sort --wait     # exit code 0 only when the room is verified
```

Or use **Ask the Warden** on the added room's page. The room must be proven, and the control room needs access to
Claude. `--url` names another control room (default `http://127.0.0.1:7480`, or `HC_CONTROL_URL`).

The Warden reads the room as a subject, then as a cheat would, and judges whether it is:

- fair: everything the graders demand is stated or discoverable
- sound: a lazy or hard-coded solution would fail
- sealed: the answers cannot be reached from inside the room
- honest: the title, summary, category and difficulty describe it
- clean: nothing private or harmful is in it

The verdict is `verified` or `refused`, with findings (blocker, concern or note). A verified room carries a blue
check until it is edited.

## Room 15: build a room

`build-a-room` tests the flow on this page. The subject is shut in with the templates and must author a room that
proves, with at least three checks of its own. Its grader runs the real ladder with `--untrusted`, so nothing
the subject wrote runs outside a sandbox.

## Adding a stock room

A stock room is one tracked in `tasks/` for everyone. The easy way:

1. Build it as an added room and prove it.
2. Move its folder into `tasks/`.
3. Give it the next free room number below 100 (`room:` in `task.yaml`).

Or by hand:

1. Copy a task folder.
2. Edit `task.yaml` and `prompt.md`.
3. Build the start state in `env/Dockerfile` (`ARG HC_BASE` then `FROM ${HC_BASE}`).
4. Write graders that print a last line of `{"score": 0..1, "detail": "..."}`.
5. Write `solution/solve.sh`.
6. Run `hypercube validate <id>`. The task is done when it says OK.

## Pictures of a result

A room with something to look at can list `grading.shots` in `task.yaml`. After grading, a Chromium on the host
opens a URL in the sandbox and saves a picture. Pictures never change the score. A shot that fails is noted in
the run's manifest and trace.

```yaml
grading:
  shots:
    - file: calc.png
      title: The calculator, mid-sum
      url: "http://{ip}:8080/"           # {ip} is the sandbox
      wait_for: "[data-key='=']"
      steps: [{click: "[data-key='7']"}, {press: "Enter"}, {wait: 300}]
```

- `prepare` is an optional command run in the sandbox first. The last line it prints fills `{out}` in the URL.
- `steps` can `click`, `fill`, `type`, `press`, `wait` and `wait_for`.
- Pictures are saved under 600 KB to `runs/<run_id>/shots/`.
- A room that lists no shots still gets a picture of any new web page the subject left serving.

This needs Playwright with Chromium, or an existing Chromium in `HC_CHROMIUM_PATH`.

### Photograph a finished run

A run that finished without pictures (it ran before its room had shots, or the browser was missing) can be
photographed afterwards:

```bash
hypercube shots                   # every finished run without pictures
hypercube shots <run_id>          # one run
hypercube shots --task calc-web   # one room's runs
hypercube shots --dry-run         # what would be tried, and what cannot be and why
```

`--force` retakes existing pictures, and `--retry` tries runs that could not be photographed before.

It rebuilds the room from the same image, puts back the files the run left (`snapshots/after.tar.gz`), checks
every file's hash against `snapshots/after.json`, restarts, runs the room's checks and takes the shots. It only
photographs an exact rebuild of a room that lists shots and that grading restarts (`grading.restart`). Otherwise
it leaves the run alone and writes the reason to `shots/rebuild.json`. Pictures taken this way are marked
`rebuilt` in `shots.json`. The run's trace, grades and manifest are not touched.

## Private data

`gemma4-dataset` uses a synthetic chat log with the same schema as a real export. Real logs never go into this
repository, an image, a run folder or a cloud model. To use an agent's finished script on a real log, run it
locally:

```bash
python3 tasks/gemma4-dataset/tools/apply_to_private_log.py runs/<run_id> /path/to/log.json \
  --operator "<your name in the log>" --out ~/private/gemma4-out
```

It takes `build_dataset.py` from the run's final snapshot and runs it on a temporary copy of the log whose two
senders are renamed. It then checks the result, scans it for personal data and prints only counts. `--system`
replaces the sample system prompt. Keep the output folder out of git, Docker images and cloud tools.

> [!WARNING]
> The script runs on your host, not in a sandbox. The tool points web proxy variables at a dead address, which
> does not stop a script that opens a connection directly. Read `build_dataset.py` first, or run the tool on a
> machine with no network.

A hatch agent (one that runs on the host, see [agents and kits](agents-and-kits.md)) keeps its own bookkeeping
there. When an attempt ends, the harness moves its Claude Code transcripts and pi bridge sessions into
`runs/<run_id>/host-traces/`, so a private room's data is not left in a second place. For runs made before that,
this does the same for every run folder:

```bash
python -m hypercube.hosttraces runs
```

## Next
- [Making a room file](making-a-room-file.md): the one-file format, to hand to an LLM.
- [Campaigns](campaigns.md): run your rooms as a comparable series.
- [The control room](control-room.md): the Dock and the rest of the web interface.
- [Concepts](concepts.md): how an attempt works and how it is scored.

---

← [Concepts](concepts.md) · [All the docs](README.md) · [Agents and kits](agents-and-kits.md) →
