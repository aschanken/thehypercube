---
name: hypercube
description: Evaluate, benchmark or compare an agent, harness or model with TheHypercube. Use it to start a campaign, read its report, or debug a harness with the diagnostics.
---

# Using TheHypercube from another project

TheHypercube is an eval suite. Each task is a **room** (a sealed Docker sandbox with a broken start state),
graded by **checks**, with everything the agent does logged under `runs/<run id>/`. A **campaign** is one series:
one subject, a list of rooms, a number of attempts per room. The **control room** is its web interface. The
**Warden** writes a report when a campaign ends.

The canonical copy of this skill is `skills/hypercube/SKILL.md` in the repo (github.com/aschanken/thehypercube).
Where a copy kept elsewhere and the repo disagree, the repo wins: follow it and tell the owner about the difference.
"The owner" below is the person whose machine runs the suite.

## Where it lives

- **Which machine, and where:** read `local/machine.md` in the checkout if there is one. It is git-ignored and holds
  that machine's own notes: its name, the checkout's path, the control room's address and the model server's port. A
  copy of this skill kept outside the repo may carry those notes itself. With neither, ask the owner.
- **Defaults:** the checkout has a `.venv` (`. .venv/bin/activate`), runs are in its `runs/`, and the control room is
  on `http://127.0.0.1:7480`, which is what the CLI talks to (often as the systemd user service `hypercube-control`).
- **Getting there:** a session running on that machine runs the commands directly. A session elsewhere that cannot
  reach it needs a session started on the machine, in the folder the owner has approved.
- **Don't change the install** from another project: don't pull, edit or restart the checkout; if something is broken,
  tell the owner what and where.
- Before running anything, read in the repo: `CLAUDE.md`, `hypercube/control/static/guide.md`, and
  `docs/agents-and-kits.md` ("Console mode in full") and `docs/diagnostics.md`. Check the version with `git log -1 --oneline` in the checkout.

## Campaign or run?

Asked to evaluate, benchmark or compare anything, or to find out whether a change helped: **start a campaign.**
A bare `hypercube run` is only for trying one room by hand (a smoke test of a new launcher, say). Loose runs can't be
told apart as a series, get no report, and don't compare cleanly.

## Naming the subject (this is what makes series comparable)

1. Name it by three parts, never one mashed label: `--harness` (the program driving the model: `pi`, `claude`,
   `locallad`), `--model` (what is tested: `haiku`, `bonsai-2.5`), `--setup` (whatever else differs: `mirror`,
   `in-room`, `low effort`; usually empty, repeatable). The control room reads harness and model from the command
   when it names them; give them yourself when it doesn't.
2. **Never put a counter, round or date in a name** (`-2`, `r2`, `-nov`, `locallad-r2-bonsai`). The campaign numbers
   the series itself.
3. Change one thing per series and say what in `--notes`.
4. Run the same rooms: `all` is the safe choice.
5. `--repeat 3` or more when the difference you are looking for is small.
6. Leave `--parallel` at 1 if timings or resource figures matter (they usually do).
7. Don't start loose runs under a campaign's label.

## Starting a campaign

```bash
hypercube campaign start all --harness locallad --model bonsai-2.5 --setup mirror \
  --agent-cmd './run-locallad.sh {prompt_file}' --repeat 3 --notes "the one thing this series changes"

hypercube campaign list
hypercube campaign status <id>
```

It prints the campaign id and its page. Name rooms instead of `all` to run a few (`calc-web nginx-proxy`; list them
with `hypercube list`). `--wait` blocks until it ends. `--no-report` skips the Warden. Campaigns **queue**: one uses
the machine at a time, so don't start one while another runs unless the owner asks.

The agent command is a template: `{prompt_file}`, `{prompt}`, `{workdir}`, `{bin}` are filled in per attempt.

Over HTTP (`$BASE` is `http://127.0.0.1:7480` on the machine; from elsewhere, the address in the machine's notes):

```bash
curl -s -X POST $BASE/api/campaigns -H 'content-type: application/json' -d '{
  "subject": {"harness": "pi", "model": "sonnet", "setup": []}, "tasks": ["all"], "repeat": 3,
  "agent": {"adapter": "command", "command": "pi -p \"$(cat {prompt_file})\" --model sonnet"},
  "notes": "after the prompt change"}'
```

`POST $BASE/api/campaigns/validate` checks a config without starting anything (a bad one is a 422 with `fields`).
`GET $BASE/api/presets` lists the launches the owner saved by name in the Launch bay: a `saved[]` entry's `config` is a
whole launch without its note, so adding `notes` and posting it to `/api/campaigns` runs that preset.
`$BASE/#/launch?preset=<name>` opens the Launch bay with it loaded.
`GET $BASE/api/presets` also has `builtin[]`: the live presets the machine defines (`docs/presets.md`, "Live presets"), each on
whatever model its server is serving (`served.model`, read at that moment); each `config` is ready to post, with empty
`tasks`.
`GET $BASE/api/campaigns/<id>` follows one; `POST $BASE/api/campaigns/<id>/stop` stops it. If you stop one, tell
the owner you did.

## Is B better than A? An experiment

To test a change (a PR against main, one prompt against another), start one A/B experiment, not two campaigns:
`hypercube ab start all --harness locallad --model bonsai-2.5 --a-cmd '<main launcher> {prompt_file}' --a-setup main
--b-cmd '<PR launcher> {prompt_file}' --b-setup pr-218 --repeat 3 --notes "<hypothesis>"`. Each arm is an ordinary
campaign; one process runs both, A's and B's attempt at each room back to back, so machine and server drift fall on
both. Each arm needs its own setup word (arms filed as one subject are refused). `hypercube ab report <id>` gives the
paired result (exact McNemar on paired pass/fail, seeded paired bootstrap on the score difference, no verdict under
6 pairs); `GET $BASE/api/experiments/<id>` is the same as JSON and carries `compare_route` for the archive.

## Two ways an agent meets a room

**Hatch, or mirror** (`--agent command`, the default): the agent runs on the host and reaches the room through
three shims on its PATH, `hc-exec`, `hc-read`, `hc-write`, which talk to a token-protected bridge. A sandbox preamble
explaining them is prepended to the prompt unless `--raw-prompt`. Every command starts in a fresh shell. A harness
that works on a local copy and syncs through the hatch should tag its own bookkeeping with a leading shell no-op,
`: <words>;` (LocalLad uses `: hc-lad sync; ...`): metrics split commands by tag (`actions.by_tag`), and untagged
ones count as the agent's own work. A tagged command still counts against the budget. To mirror the room, pull it with
`hc-sync [--since T] [--json]` instead: a read-only snapshot (the room's clock, a file list, then `@@HC-TAR@@` and a
base64 tar of files changed since T) that never counts and keeps the run comparable (`actions.driver_syncs`). Pushing
changes back (writes, chmod, rm) still counts.

**In-room, or console** (`--agent console`; recommended for any agent CLI, proven with LocalLad): the agent runs inside the room with its own tools, a lasting working
folder and a real recorded terminal. The prompt is the task's own text, no preamble. The walls watch:
`console.cast` (asciicast), and each top-level **bash** command written to the trace as `exec.start`/`exec.end` with
`observed: "wall"` (a line typed into a long-lived interactive bash is one command). Those count as actions and
against the command budget. Files the agent writes with its own tools appear as `file.write` with `observed: "wall"`:
actions, but not commands. Integrity alarms are `tripwire` trace events (also in `agent_result.tripwires`). At the
time limit or the budget the room ends the whole terminal session; it cannot refuse a single command the way the
hatch can.

The simplest way in is an **installed agent**: one file, `<id>.agent.yaml`, saying where the harness comes from
and how it starts. Stock ones are in `agents/` (`pi`, `claude-code`); the owner's go in `local/agents/`.
`hypercube agent install <id> --model-server <url>` climbs a ladder of 13 gates (on paper: shape, pinned, secrets;
on the host: fetch, build, reproducible, self-contained; in the cube, one attempt in the antechamber: starts,
model-line, acts, offline-clean, walls-intact, antechamber), printing one `NEXT:` line, and seals it. Then a preset or
a launch names it as `"agent": {"ref": "<id>", "args": {...}}`, and the launch bay lists it. Editing the file or
rebuilding its kit breaks the seal; install again. Install never loads a model: give the server that is serving one.

```bash
hypercube agent list                                   # stock and yours, with their state
hypercube agent install pi --model-server http://127.0.0.1:8080   # until: INSTALLED  pi  kit sha256:...
hypercube preset save pi-local --harness pi --model <model> --setup in-room ...   # or write "agent": {"ref": "pi"} in a preset file
```

What in-room needs when you assemble it by hand (what an agent file says for you):

- **A kit.** The room has no agent and maybe no Node. `hypercube kit dir <folder> --name <name>` (a folder with
  `bin/<launcher>` and everything it needs, including its own runtime such as an official nodejs.org linux-x64
  build) or `hypercube kit npm <package> --name <name>`. Mounted read-only at `/opt/agent`, `/opt/agent/bin` on PATH,
  picked with `--agent-kit <name>`. The agent must write state to its working folder or `/tmp`, never the kit, and
  run headless (it sees a real terminal).
- **A kit that stays current** (optional): `HC_KIT_SYNC_<KIT>` in the environment of whatever starts the run (for
  campaigns, the control room's) names a command that refreshes that kit. It runs when a run, campaign or experiment
  starts, until it has succeeded once for that series, and never after an attempt is graded; if it fails, nothing
  starts. Series that share a kit share its latest build.
- **Commands through bash** (`bash -c`, `bash -lc`, a script). Anything else shows in the file diff, not as actions.
- **No nested sandbox.** Bubblewrap and similar will likely fail in an unprivileged container, and the room is
  already the sandbox; turn it off in the launcher (LocalLad: `LOCALLAD_SANDBOX=off`). With a new harness, try one room first.
- **A line to the model** (the room is offline). Recommended: `--model-log http://127.0.0.1:<port>`, a recording
  pass-through; the agent gets `HC_MODEL_URL` (OpenAI base ending `/v1`, reached as `model-host` in the room) and
  `HC_MODEL_BASE` (plus `HC_MODEL_ID` and `HC_MODEL_CTX` when a local server reports them), and every call lands in `model.jsonl`. Or `--agent-relay <port>`: the room reaches
  `http://model-host:<port>/v1` directly, which needs the server listening on an address Docker can reach, not only
  127.0.0.1. Don't change how a model server listens without asking the owner. For a commercial API,
  `--agent-allow api.anthropic.com` opens that host only, through the logged proxy. Hypercube never starts a model
  server: check it is up first.
- **Secrets:** `--agent-env NAME`. In a campaign it is a name only; the value must be in the control room's
  environment (`~/.config/hypercube/control.env`, then a service restart, which is the owner's call). Values are masked.

Hatch and in-room measure different things: give them different `--setup` values and compare like with like.

Try one room by hand first, then the series:

```bash
hypercube run fix-failing-tests --agent console --agent-kit locallad \
  --agent-cmd '<launcher> {prompt_file}' --model-log http://127.0.0.1:8080 --diagnose --label locallad-inroom-trial
hypercube peek runs/<that run>
# check: console.cast exists, trace has exec.start with observed "wall", commands > 0, model.jsonl has calls

hypercube campaign start all --harness locallad --model bonsai-2.5 --setup in-room \
  --agent console --agent-kit locallad --agent-cmd '<launcher> {prompt_file}' \
  --model-log http://127.0.0.1:8080 --repeat 3 --notes "LocalLad inside the room"
```

The first run after an update rebuilds room images once, which is slow.

## Adding a room or a preset of your own

Both are files the owner's machine keeps to itself (`local/` is git-ignored), and both work the same way: start
from something that passes, run `check`, and do what its one `NEXT:` line says until the last line is the verdict.

**A room.** `hypercube room guide` is the whole method in one page; read it first.

```
hypercube room new parcel-sort --template answer     # or repair, build; add --one-file for a single .room.yaml
# make it your own puzzle: prompt.md, fixtures/, grader/, solution/solve.sh, solution/decoys/<name>.sh, task.yaml
hypercube room check parcel-sort                      # repeat until: PROVEN  parcel-sort  seal <hash>
```

- A room is proven by three subjects: one that does nothing must fail, the reference (`solution/solve.sh`) must
  score 1.0, and every decoy (a believable wrong solution in `solution/decoys/`) must fail, the same way each time.
- PROVEN writes a seal bound to a hash of the room's files. Any edit breaks it: check again. Campaigns refuse an
  added room that is not proven.
- `all` means the stock rooms, as always, so series stay comparable. `added` means every proven added room. Name
  rooms to mix: `hypercube campaign start all parcel-sort ...`.
- A room can be one text file, `local/rooms/<id>.room.yaml` (`room pack` and `room unpack` convert, nothing is
  lost). It can be dropped on the control room's Dock page, where Install proves it.
- Optional: `hypercube room inspect <id> --wait` asks the Warden whether the room is fair, sound, sealed, honest
  and clean. A verified room carries the blue check until it is edited. This spends Claude tokens: ask the owner
  first unless they asked for it.

**A preset** is the launch you would type, saved under a name.

```
hypercube preset save my-agent --harness myharness --model mymodel --setup in-room \
  --agent console --agent-kit myharness --agent-cmd 'myharness-room {prompt_file}' --repeat 3
hypercube preset check my-agent --smoke               # CHECKED on paper, PROVEN once it acted in room 0
hypercube campaign start --preset my-agent --notes "what changed"
```

- The file is `local/presets/<name>.json` (or `.yaml`; `HC_PRESETS_DIR`): exactly the JSON `POST /api/campaigns`
  takes. Copying such a file into that folder, or dropping it on the Dock, adds the preset. `hypercube preset guide`
  has a complete example.
- Never put a key in a preset. `agent.env` holds names; the values live in the control room's environment.
- `--smoke` runs one attempt in the antechamber (room 0, left out of `all`): it proves the launch reaches a room
  and the agent gets to act. It is filed as a baseline, never as a series.

## Diagnostics, for debugging a harness

All off by default; `run` and `campaign start` take the same ones.

- `--checkpoints`: keep the graded paths after each command that changed them. Needed by
  `hypercube regrade <run_dir> --at <seq>` (grade the room as it stood after trace event `seq`) and
  `hypercube timeline <run_dir>` (when each check first passed, and which command broke it).
- `--phases`: label every event with the agent's latest status line, read from JSON lines on stdout such as
  `{"type":"busy","text":"chunk 3/4: review"}`. Flush stdout.
- `--grader-detail`: for each failed check, what it expected, what it saw and the last command that touched its files.
- `--audit-scripts` (console mode): log every command inside the agent's scripts and `bash -c` too. Off by default
  because the trap it needs slows shell loops many times over; not part of `--diagnose`.
- `--model-log <url>`: every model call with timing and tokens. An `X-HC-Tag` request header is saved as its tag.
- `--diagnose`: checkpoints, phases and grader detail together.
- Never use `--budget-exempt-tag` for a real series: it marks runs not comparable.

## Reading results

- Every console run records its kit by content (`kit.tree` in the manifest), and the archive's comparison warns when
  an arm ran more than one build of its harness. If you rebuild a kit mid-series, say so in the notes, or start a new
  campaign. `hypercube calibrate room` measures what watching costs on this machine; run it before reading small
  timing differences between harnesses.
- In-room watching is light by default: the shell hook adds no trap inside the agent's commands, and its writes and
  command output are completed from the model log (`--model-log`). `--audit-scripts` watches deep (every command
  inside scripts; slows shell loops). `HC_WATCH_OUTSIDE=1` on the machine runs the watchers beside the room instead of
  in it. `HC_WATCH_TIER=quiet` drops the hook altogether and reads commands from the kernel beside the room
  (privileged). Each is recorded in the manifest's `observe`, and series watched differently are not pooled. The
  prompt is at `/run/task/prompt.md` (`{prompt_file}`) and the room's hostname is its id.

- **Campaign page:** `$BASE/#/campaign/<id>`. The Archive (`#/archive`)
  compares series of a subject, and subjects against each other. To hand someone a comparison, give the address
  `#/archive?a=<series>&b=<series>&cmp=1`: a campaign's series id is its campaign id, several ids joined by commas
  in one bay are pooled into one arm (control `a=c-1,c-4`, treatment `b=c-2,c-3`), and the page says whether the
  difference is signal or within noise and which checks flipped. `GET $BASE/api/compare?a=...&b=...` is the same
  as JSON.
- **Report:** filed by the Warden when the campaign ends; its key is the campaign id (`c-...`). `GET $BASE/api/reports/<key>` gives
  `{status, report}` (`report` is null while it's written; poll `status`). `GET $BASE/api/reports/<key>/export` is
  one self-contained HTML file. `POST $BASE/api/reports` with `{"campaign": "<id>"}` (re)writes one.
- **One run:** `hypercube peek <run_dir>` (budget by tag, repeats, phases, why each failed check failed),
  `hypercube metrics <run_dir>`, `hypercube replay <run_dir>`, or `GET $BASE/api/runs/<run id>`.
- **Across runs:** `hypercube report --spread --label <label>` (pass rates and spread across repeats) and
  `hypercube compare <A> <B>` (per task and check, flags differences within run-to-run noise).
- Failure classes in metrics: `timeout`, `agent_error`, `command_budget`, `no_action`, `loop`, `required_check`,
  `gave_up_early`, `partial`, `infra`, `oom` (the room ran out of memory), `called` (the operator called time).
- The full HTTP API is in `docs/control-room.md`.

## Rules

- Reports and summaries never contain made-up figures. If a number is missing, say it is missing. Pictures are
  real captures only.
- Private data: `talent-mode` holds the owner's private code (`private_output`), so its commands and output are never
  quoted in reports. Real chat logs never go into the repo, a run, an image or a cloud model.
- Never serve anything of Hypercube's on the root of the machine's tailnet host, and never enable Tailscale Funnel.
- Stop a campaign only from its page or the stop API, and say so.
- A campaign can be `paused`: the owner held the cube (`hypercube pause`), or the machine went down mid-campaign. Its
  graded attempts stand and it carries on from the next unfinished one when the cube is released; attempts cut
  off by the pause are re-run, never scored. Don't release a hold you didn't set (`hypercube resume`): tell the owner
  the cube is held instead. `GET $BASE/api/hold` says whether it is.
- `POST $BASE/api/campaigns/<id>/next` moves a `queued` campaign to the front of the queue (409 for any other status); each
  campaign's `queue` is its 1-based place in the order it will start, or null.
- `POST $BASE/api/runs/<run id>/call` calls time on one live attempt in its agent phase (409 otherwise; so does
  `hypercube call <run id>`). The attempt is graded as it stands, not dropped: failure class `called`, `comparable: false`
  and `called: {at, agent_s, limit_s}` on its summary. Say so to the owner; don't call time on an attempt you didn't start.
- A campaign is also `paused` (reason `inference`) when its model server stops answering, such as llama.cpp
  crashing. The attempts that lost the model are cut off and never scored, and the campaign carries on by itself
  once the server answers again. The watched server is the local `--model-log` upstream, endpoint, URL in the agent
  command or relay port (`--model-server URL` to name it, `off` to not watch). For a local llama.cpp, pass
  `--model-restart '<command that restarts it>'` (such as `llamactl restart <profile>`) so the control room can
  bring it back by itself, at most twice per campaign. Don't restart a model server by hand mid-campaign without
  saying so.
- When done, tell the owner: the campaign id and page, which subject and setup ran, anything that didn't behave as
  described here, and anything you changed in your own harness or launcher to make it work.

## Command reference

Every `hypercube` command and flag. A test in the repo (`tests/test_skill.py`) fails when this list and the CLI
disagree, so it is current as of the repo's main.

- `hypercube list`: every room.
- `hypercube doctor`: checks Docker, images and optional tools. `--security`: instead, self-tests of the sandbox's guarantees from inside throwaway rooms (no route out offline, proxy allow list and private-address refusal, memory/swap/pid limits, limits on sidecars and the proxy), PASS/FAIL/SKIP with evidence, exit 1 on any FAIL.
- `hypercube build [tasks]`: builds room images.
- `hypercube validate [tasks]`: proves each room (noop fails, reference scores 1.0). `--keep`, `--repeat` (N runs of each agent per room; prints a per-check stability table and exits 1 when a check's result differs between identical runs: a flaky grader).
- `hypercube run <tasks>`: one or more attempts outside a campaign. `--agent` (noop, reference, command, openai-tools, console), `--agent-cmd`, `--raw-prompt`, `--endpoint`, `--model`, `--api-key`, `--max-steps`, `--timeout` (minutes), `--repeat`, `--label`, `--max-commands`, `--cpus`, `--memory`, `--parallel`, `--shuffle`, `--campaign` (set by the control room), `--model-server` (the model server to watch; `off` to not watch), `--resume` (with `--campaign`: only the attempts it has no graded run for; set by the control room), `--keep`; console: `--agent-kit`, `--agent-dir` (a local harness folder with bin/, mounted read-only at /opt/agent instead of a kit: a development run, `comparable: false`, left out of every total; exclusive with `--agent-kit`), `--agent-allow`, `--agent-relay`, `--agent-env`, `--console-size`; diagnostics: `--diagnose`, `--checkpoints`, `--phases`, `--grader-detail`, `--audit-scripts`, `--model-log`, `--budget-exempt-tag`, `--attempt` (with `--repeat N`: only attempt I of each room; set by the control room for experiments).
- `hypercube campaign start [tasks|all]`: queue a series. `--harness`, `--model`, `--setup`, `--label`, `--notes`, `--agent` (command, console, openai-tools, noop, reference), `--agent-cmd`, `--raw-prompt`, `--endpoint`, `--max-steps`, `--repeat`, `--parallel`, `--shuffle`, `--timeout`, `--max-commands`, `--no-report`, `--wait`, `--url`, `--model-server`, `--model-restart` (a command that restarts the model server; run at most twice), `--preset` (start from a saved preset; anything else given overrides it); console: `--agent-kit`, `--agent-dir` (refused: a campaign is a series meant to be compared, so use a kit), `--agent-allow`, `--agent-relay`, `--agent-env` (name only), `--console-size`; an installed agent instead of those: `--agent-ref` (its id; its harness is the subject's unless `--harness` says otherwise), `--agent-arg` (`NAME=VALUE`, repeatable); diagnostics: `--diagnose`, `--checkpoints`, `--phases`, `--grader-detail`, `--audit-scripts`, `--model-log`.
- `hypercube campaign list`: every campaign, newest first. `--url`.
- `hypercube campaign status <id>`: one campaign. `--url`.
- `hypercube ab start [tasks|all]`: queue a paired A/B experiment, two arms run interleaved (the two arms back to back for each room and attempt, A first on odd attempts and B first on even ones). `--notes` (the hypothesis; required), per arm `--a-cmd`, `--b-cmd`, `--a-setup`, `--b-setup` (the word that tells the arms apart, e.g. `main` and `pr-218`), `--a-notes`, `--b-notes`, `--a-harness`, `--b-harness`, `--a-model`, `--b-model`; shared: `--harness`, `--model`, `--setup`, `--agent`, `--agent-cmd`, `--raw-prompt`, `--endpoint`, `--max-steps`, `--repeat` (default 3), `--parallel` (default 1), `--order` (listed, shuffled), `--seed`, `--timeout`, `--max-commands`, `--no-report`, `--wait`, `--url`, `--model-server`, `--model-restart`, `--model-log`; console: `--agent-kit`, `--agent-allow`, `--agent-relay`, `--agent-env`, `--console-size`; diagnostics: `--diagnose`, `--checkpoints`, `--phases`, `--grader-detail`, `--audit-scripts`.
- `hypercube ab list`: every experiment, newest first. `--url`.
- `hypercube ab status <id>`: one experiment, its arms' campaigns and its schedule. `--url`.
- `hypercube ab report <id>`: the paired result: per arm figures, the archive's Compare verdicts, an exact McNemar test on paired pass/fail and a seeded paired bootstrap interval on the score difference. `--url`.
- `hypercube ab stop <id>`: stop both arms. `--url`.
- `hypercube room templates`: the room templates (`answer`, `repair`, `build`), one line each.
- `hypercube room new <id>`: a new added room from a template, already working. `--template` (default answer), `--title`, `--one-file` (write `<id>.room.yaml` instead of a folder).
- `hypercube room check <id>`: the proving ladder: gates on paper, then in the cube (builds, idle-fails, reference-passes, decoys-fail, steady). Prints one `NEXT:` line; exit 0 only when PROVEN (or PASSES ON PAPER with `--static` or without Docker). `--static` (paper gates only, no seal), `--repeat` (rounds in the cube, default 2), `--json`, `--untrusted` (for a room a subject wrote: nothing of it may run outside a sandbox).
- `hypercube room list`: every room with its number, origin and state (stock, draft, seal broken, proven, verified), and anything in the rooms folder that is broken. `--json`.
- `hypercube room guide [template]`: the short authoring guide.
- `hypercube room pack <id>`: a folder room as one text file, to stdout. `--output` (write it to a file).
- `hypercube room unpack <id>`: a one-file room turned into a folder.
- `hypercube room inspect <id>`: ask the Warden, through the control room, to inspect a proven room; `verified` gives it the blue check. Exit 0 only for verified. `--wait`, `--url`.
- `hypercube preset save <name> [tasks]`: save a launch under a name as `local/presets/<name>.json`; it takes the flags of `campaign start`: `--preset` (start from another preset), `--harness`, `--model`, `--setup`, `--label`, `--notes`, `--agent`, `--agent-cmd`, `--raw-prompt`, `--endpoint`, `--max-steps`, `--repeat`, `--parallel`, `--shuffle`, `--timeout`, `--max-commands`, `--no-report`, `--model-server`, `--model-restart`; console: `--agent-kit`, `--agent-dir` (refused, as for a campaign), `--agent-allow`, `--agent-relay`, `--agent-env` (name only), `--console-size`; an installed agent instead of those: `--agent-ref` (its id; its harness is the subject's unless `--harness` says otherwise), `--agent-arg` (`NAME=VALUE`, repeatable); diagnostics: `--diagnose`, `--checkpoints`, `--phases`, `--grader-detail`, `--audit-scripts`, `--model-log`.
- `hypercube preset list`: every preset (file, saved in the launch bay, live) with its state. `--json`.
- `hypercube preset show <name>`: the preset's launch as JSON, which is also what its file holds.
- `hypercube preset check <name>`: the preset ladder (shape, agent, no-secrets, named, kit, environment, model, rooms); one `NEXT:` line; ends CHECKED. `--smoke` (also one attempt in room 0, the antechamber, through the control room: PROVEN when the agent ran at least one command), `--json`, `--url`.
- `hypercube preset delete <name>`: remove a preset.
- `hypercube preset guide`: the short guide to presets, with a complete example file.
- `hypercube pause`: hold the cube (the running campaign starts no new attempt; the hold survives restarts). `--now` (cut the attempts under way off; they run again on resume), `--wait` (until nothing is under way), `--url`.
- `hypercube call <run id>`: call time on a live attempt (while its agent works): the agent stops as if its clock had run out and the attempt is graded as it stands (class `called`, `comparable: false`); the campaign carries on. `--runs`.
- `hypercube resume`: release the cube; a paused campaign carries on from its next unfinished attempt. `--url`.
- `hypercube report`: results across runs. `--by` (task, agent), `--label`, `--spread`, `--format` (text, md, json, csv), `--baselines`, `--recompute`, `--runs`, `--html` (an interactive page), `--versus`, `--title`, `--no-redact`.
- `hypercube compare <A> <B>`: two labels side by side with noise flags. `--format`, `--runs`, `--include-not-comparable`.
- `hypercube metrics <run_dirs>`: every metric for runs. `--recompute`.
- `hypercube export <out.csv|out.jsonl>`: every run's metrics in one file. `--runs`, `--recompute`.
- `hypercube peek <run_dirs>`: one run as a harness developer reads it. `--output`.
- `hypercube context <run_dirs>`: from a run's model log (`model.jsonl`, kept by running with the model-log flag): where the context goes per call (by category, characters exact, tokens estimated), where the prompt prefix broke and how much cache that cost, and why tool calls failed. `--json`, `--calls`, `--limit`.
- `hypercube replay <run_dir>`: step through a run's commands. `--no-output`.
- `hypercube regrade <run_dir>`: grade a run as it stood mid-way (needs checkpoints). `--at`, `--checkpoint`, `--keep`.
- `hypercube shell <run_dir>`: rebuild a finished run's room and open bash in it (files as the run left them, or as at a checkpoint; refused with what is missing when the record cannot reproduce them; processes are not restored). `--at` (trace seq), `--n` (checkpoint number; `--checkpoint` is the same), `--keep`.
- `hypercube grade <run_dir|container>`: run the graders again and print the table, tearing nothing down: a run folder with `--at`/`--checkpoint` is regrade; a kept container (`run --keep`, `shell --keep`) is graded as it stands now, so a hand fix can be re-checked in seconds (checks it cannot evaluate faithfully are listed). `--out` (save the result there; never into a run folder, never a counted run), `--no-restart`.
- `hypercube timeline <run_dir>`: when each check first passed and what broke it. `--every`, `--no-refine`, `--parallel`.
- `hypercube kit <dir|npm> <source>`: package an agent for console mode. `--name`, `--node-image`.
- `hypercube agent list`: every agent file, stock (`agents/`) and yours (`local/agents/`, `HC_AGENTS_DIR`), with its state: on the dock, installed, changed or broken. `--json`.
- `hypercube agent check <id>`: the gates on paper only (shape, pinned, secrets): no Docker, no model. One `NEXT:` line. `--json`.
- `hypercube agent install <id>`: the whole ladder, then a seal: builds the agent's kit (`hypercube/kit-agent-<id>`), tries it once in the antechamber on the model server given. `--model-server` (never loaded for you), `--build` (run the file's `source.build` when its kit is missing), `--json`, `--jsonl` (one line per gate).
- `hypercube agent show <id>`: the console launch an agent stands for, and the `hc-launch` its kit carries. `--arg` (`NAME=VALUE`, over the file's default), `--json`.
- `hypercube agent uninstall <id>`: remove its seal; the file stays.
- `hypercube calibrate recorder`: the model recorder's cost against a direct line, in interleaved pairs. `--upstream` (a real model server; default a stub), `--calls`, `--tokens`, `--pace-ms`, `--json`.
- `hypercube calibrate room`: a fixed workload in a room, unwatched and watched as console mode watches an agent, step by step. `--rounds`, `--no-checkpoints`, `--audit-scripts` (watched deep, as a run with that flag is), `--keep`, `--json`.
- `hypercube calibrate runs`: the watchers' own CPU, memory and checkpoint time in console runs on disk. `--runs`, `--json`.
- `hypercube console <run_dirs>`: reenact a console for a run that had no terminal. `--force`.
- `hypercube shots [run_ids]`: photograph finished runs that have no pictures, from an exact rebuild. `--task`, `--runs`, `--force`, `--retry`, `--dry-run`.
- `hypercube serve`: the control room (usually already running as a service; don't start another). `--host`, `--port`, `--runs`, `--base-path`, `--no-auth`, `--new-key`, `--install-service`.
