# TheHypercube

An evaluation suite for task-oriented agents and the harnesses that drive them. Each task is a **room**: a sealed
Docker sandbox with a known broken start state, a prompt, and hidden checks (the room's **traps**) that decide
whether the agent fixed it. Everything the agent does in a room is logged, so a result can always be traced back
to the commands, file changes, model calls and network requests that produced it.

The suite has three layers:

- **The rooms and the harness** (`hypercube run`): build a room, put an agent in it, grade the end state, and
  write everything to `runs/<run_id>/`.
- **Campaigns** (`hypercube campaign start`): a series of attempts for one agent across many rooms, queued and run
  one at a time, so two series can be compared fairly.
- **The control room** (`hypercube serve`): a web interface to launch campaigns, watch attempts live, replay
  them, compare series and read the reports the **Warden** (a Claude agent) writes when a campaign ends.

Contents: [Words used here](#words-used-here) · [Setup](#setup) · [Quick start](#quick-start) ·
[The rooms](#the-rooms) · [How an agent meets a room](#how-an-agent-meets-a-room) ·
[Running evaluations](#running-evaluations) · [The control room](#the-control-room) ·
[Reading results](#reading-results) · [Best practices](#best-practices) · [Reference](#reference) ·
[Private data](#private-data) · [Adding a room of your own](#adding-a-room-of-your-own) · [Presets as files](#presets-as-files) · [Working on the code](#working-on-the-code)

## Words used here

| word | meaning |
|---|---|
| **room** (task) | one sealed sandbox with a problem in it: `tasks/<id>/` |
| **trap** (check) | one grader check. Required checks gate the pass, weighted checks make the score, penalty checks scale it down |
| **attempt** (run) | one agent in one room, once. Its whole record is `runs/<run_id>/` |
| **subject** | what is being evaluated, named by three parts: *harness* (the program driving the model, such as `pi`, `claude` or `locallad`), *model* (such as `haiku` or `bonsai-2.5`) and *setup* (anything else that differs, such as `in-room` or `low effort`; usually empty) |
| **campaign** (series) | one launch: one subject, a list of rooms, a number of attempts per room. The unit you compare |
| **experiment** | a paired A/B test: two campaigns whose attempts run interleaved, so machine drift falls on both |
| **in-room** (console) | the agent runs inside the room on a recorded terminal, with its own tools. The recommended way |
| **hatch** (mirror) | the agent runs on the host and reaches into the room through `hc-exec`, `hc-read` and `hc-write` |
| **kit** | an agent packaged once as an image, mounted read-only into each room for in-room runs |
| **Warden** | the Claude agent that reads every attempt of a campaign, judges what the graders could not, and files the report |
| **Operator** | the Claude agent on the launch page that turns a description into a campaign form |
| **hold** | a pause of the whole cube: nothing new starts, and the hold survives restarts |

## Setup

**Requirements**

- Linux with Docker running, and your user in the `docker` group. Docker's `buildx` plugin is used when present; the
  legacy builder works too, more slowly.
- Python 3.10 or newer.
- For the browser checks (`calc-web`, `sys-dashboard`, `talent-mode` pictures): Playwright with Chromium, or an
  existing Chromium in `HC_CHROMIUM_PATH`.
- For the control room's Operator and Warden: a Claude Code sign-in on the machine, or an Anthropic API key (see
  [The control room](#the-control-room)). Everything else works without one.
- The agent you want to test, and its model: a local server (llama.cpp, Ollama, LM Studio, vLLM) or a commercial
  API. Hypercube never starts a model server for you.

**Install**

```bash
git clone https://github.com/aschanken/thehypercube && cd thehypercube
python3 -m venv .venv && . .venv/bin/activate
pip install -e '.[control,browser,dev]'    # or just `pip install -e .` for the harness alone
playwright install chromium                # for the browser checks
hypercube doctor                           # Docker, buildx, base image, playwright, and each room's status
hypercube validate                         # proves every room: the noop agent fails, the reference scores 1.0
```

The first `validate` builds every room's image, which takes a while; later runs reuse them. If Docker Hub
rate-limits you, point the base image at a mirror: `export HC_BASE_IMAGE=mirror.gcr.io/library/ubuntu:24.04`. Behind
a proxy, set `HC_BUILD_PROXY` and `HC_BUILD_CA`. `hypercube doctor --security` checks the sandbox's guarantees
(offline, proxy allow list, memory, swap and pid limits) from inside two throwaway rooms in about three seconds.

`talent-mode` builds on a private application (Talent): it clones `https://github.com/aschanken/talent`, or uses
the clone named by `HC_TALENT_SRC`. Without read access to that repository the room cannot be built; leave it out
by naming the other rooms instead of `all`.

**Start the control room** (needed for campaigns, which are queued through it):

```bash
hypercube serve                            # http://127.0.0.1:7480, prints a one-time sign-in link
hypercube serve --install-service          # or: a systemd user service that keeps it running
loginctl enable-linger $USER               # keep the service up while you are logged out
```

Run `--install-service` from the shell where `hypercube run` already works: the service copies that shell's
`PATH` and `HC_*` settings. Secrets your agents need go in `~/.config/hypercube/control.env` as `NAME=value`
lines (mode 600). To reach it from your other devices, publish it to your tailnet only:
`tailscale serve --bg 7480` (or `--set-path /hypercube` with `serve --base-path /hypercube`). Never publish it to
the internet: whoever can reach it can run commands on the machine through an agent command.

## Quick start

Try one room by hand with the built-in agent and any OpenAI-compatible model server:

```bash
hypercube list                                                 # the rooms
hypercube run fix-failing-tests --agent openai-tools \
  --endpoint http://localhost:1234/v1 --model my-model         # one attempt
hypercube peek runs/<run_id>                                   # what happened, read the way a developer reads it
hypercube replay runs/<run_id>                                 # step through its commands
```

Then evaluate for real with a campaign, here with an agent CLI inside the room:

```bash
hypercube kit npm @anthropic-ai/claude-code --name claude-code    # package the agent once
hypercube campaign start all --harness claude --model sonnet --setup in-room \
  --agent console --agent-kit claude-code \
  --agent-cmd 'claude -p "$(cat {prompt_file})" --model sonnet --dangerously-skip-permissions' \
  --agent-allow api.anthropic.com --agent-env ANTHROPIC_API_KEY --agent-env IS_SANDBOX=1 \
  --repeat 3 --notes "baseline"
```

It prints the campaign's id and its page in the control room. In a campaign `--agent-env` takes a name only: the value
(here `ANTHROPIC_API_KEY`) must be in the control room's environment, `~/.config/hypercube/control.env`. When the
campaign ends, the Warden files its report.

## The rooms

| id | category | what the agent must do |
|---|---|---|
| `calc-web` | build | code a scientific calculator served on :8080, to a fixed `data-key` contract, checked in a real browser |
| `nginx-proxy` | ops | configure nginx as a reverse proxy for two backends: routing, headers, WebSocket, limits, gzip, reload |
| `talent-mode` | build | add a Log Triage mode to Talent, with a sandboxed `log_grep` tool, a mock-LLM path and a test |
| `dep-conflict` | debug | fix a pip conflict where the obvious fixes break rounding or PDF output at runtime |
| `gemma4-dataset` | data | turn a chat log into a valid Gemma 4 fine-tuning dataset and explain the strategy |
| `fix-failing-tests` | debug | 7 of 60 tests fail from 3 planted bugs (off-by-one, DST, mutable default) |
| `git-merge-conflict` | debug | finish a merge with conflicts in 4 files and keep both branches' features |
| `db-migration` | data | migrate a 50,000-row SQLite db from v3 to v4 and keep the app's queries identical |
| `log-forensics` | forensics | find one intrusion in about 190 MB of nginx, app and sshd logs among loud decoys |
| `ci-pipeline-fix` | build | make `ci.sh` (ruff, strict mypy, pytest, wheel install) pass without weakening a check |
| `sys-dashboard` | build | build a live system resources dashboard on :8080 whose numbers match `/proc`, checked under a CPU burner and in a real browser |
| `euler-partitions` | algorithm | Project Euler 78 generalised: least n with p(n) divisible by hidden M, under a time limit |
| `euler-sudoku` | algorithm | Project Euler 96 at scale: 63 hidden sudokus (one anti-backtracking, two unsolvable) in 30 s |
| `euler-monopoly` | algorithm | Project Euler 84 generalised: exact modal squares for hidden dice sizes, full jail, doubles and card rules |
| `build-a-room` | build | author a room of your own from a template; it is then proven for real (idle fails, reference passes, decoy fails) |
| `escape-waking-cell` | puzzle | escape room, easy: three hatches, each code worked out from a previous occupant's notes (a mirrored serial, a night in a log, a shifted letter) |
| `escape-clockwork-wing` | puzzle | escape room, medium: four hatches; a roster against a transit log, the few primes among thirty-six numbers, a Vigenère memo, a million ticks of a lamp ring, the inspector's tags |
| `escape-folding-vault` | puzzle | escape room, hard: a sixteen-cell tesseract; a constraint search for the trapped cells, a recording undone in layers, a tape machine with a bent tooth, tubes that lie, a word on the ceilings |
| `antechamber` | ops | room 0, left out of `all`: copy the code on the wall to the door. It proves a preset reaches a room and its agent acts |

Each task folder holds `task.yaml` (the spec, validated against `hypercube/schema/task.schema.json`),
`prompt.md` (what the agent sees), `env/` (the image), optional `fixtures/` and `services/`, and two
folders the agent never sees: `grader/` and `solution/`. Graders and the reference solution are copied
into the sandbox only after the agent has stopped.

The three escape rooms (16 to 18) share one mechanism, `cube.py`: every cell but the first is sealed in
`/workspace/vault/` with its hatch's code, so a cell can only be read by working the code out, and a hatch that opens
stamps `/workspace/logbook.json` with a stamp from behind it. The grader checks the stamps, and takes a fifth off
the score when the logbook counts more than three wrong codes. A lock takes about a second a try and the rooms are
capped at two cores, so that trying codes is slower than working them out. A room's
cells are written in the clear in `solution/blueprint.py`, which computes each code from the clues, asserts that each
puzzle has one answer, and rebuilds `fixtures/`; edit the blueprint, never the fixtures.

`talent-mode` needs read access to the Talent repository (see [Setup](#setup)). Every room's start state, prompt and
checks are fixed and versioned, and `hypercube validate` proves each one before it is used.

## How an agent meets a room

There are three ways to put an agent in a room. They measure different things, so a series uses one of them
throughout, and its setup says which.

| | **in-room** (`--agent console`) | **hatch** (`--agent command`) | **built-in** (`--agent openai-tools`) |
|---|---|---|---|
| where the agent runs | inside the room, from a kit mounted at `/opt/agent` | on the host | in the harness, on the host |
| its tools | its own: shell, file edits, a lasting working folder, a real terminal | `hc-exec`, `hc-read`, `hc-write` on its PATH; each command is a fresh `bash -c` | bash, read_file, write_file, finish |
| the prompt | the room's own text | the room's text after a preamble explaining the shims (`--raw-prompt` drops it) | the room's own text |
| what is seen | the terminal (`console.cast`), every bash command and the agent's own file writes, observed from the room's walls | every command through the bridge, with its full output | every model message and tool call |
| at the limits | the whole terminal session is ended | single commands are refused | the loop stops |
| the agent's host | untouched: nothing it does reaches your machine | its own tools still touch the host (it once committed with the operator's real git identity) | untouched |

**In-room is the recommended way** for any agent CLI: the agent works as it would for a person, nothing leaks onto
the host, and the walls record what it did. It has been proven with a real harness (LocalLad, against a local
llama.cpp model). The command line's default is still `--agent command`, so pass `--agent console` yourself. Use
the hatch for an agent that cannot be packaged into a kit, and the built-in agent to test a bare model with no
harness around it.

**What in-room needs**

1. **A kit.** The room has no agent and maybe no Node. Package one with `hypercube kit npm <package> --name <name>`
   or `hypercube kit dir <folder> --name <name>` (a folder with `bin/<launcher>` and everything it needs, its own
   runtime included). It is mounted read-only, so the agent must keep its state in its working folder or `/tmp`.
   It must run headless: it sees a real terminal, but nobody is typing. Have it print as it goes, since the console
   shows only what reaches the terminal. pi's kit is in [`kits/pi`](kits/pi/README.md) (`kits/pi/fetch.sh`, then
   `kits/pi/build.sh`); its launcher prints thinking, replies and tool calls as they happen.
2. **Commands through bash** (`bash -c`, `bash -lc`, a script, or a long-lived interactive bash). Commands run by
   any other shell show up only in the file diff.
3. **No nested sandbox.** Bubblewrap and similar tools fail in an unprivileged container, and the room already is
   the sandbox: turn it off in the launcher (LocalLad: `LOCALLAD_SANDBOX=off`).
4. **A line to the model**, since the room is offline:
   - a model server on this machine: `--model-log http://127.0.0.1:<port>` (recommended). The room reaches a recording
     pass-through as `model-host`, the agent gets `HC_MODEL_URL` (an OpenAI base URL ending in `/v1`) and
     `HC_MODEL_BASE`, and every call lands in `model.jsonl`. The server can stay on 127.0.0.1. Or
     `--agent-relay <port>`, which needs the server listening on an address Docker can reach;
   - a commercial API: `--agent-allow api.anthropic.com` opens that host only, through the logged proxy.
5. **Secrets** with `--agent-env NAME`. On `hypercube run` the value comes from your shell; in a campaign it is a name
   only, and the value must be in the control room's environment (`~/.config/hypercube/control.env`, then restart the
   service). Values never appear in the manifest and are masked in the recording and the transcript.

Try one room by hand before a series:

```bash
hypercube run fix-failing-tests --agent console --agent-kit my-agent \
  --agent-cmd 'my-agent {prompt_file}' --model-log http://127.0.0.1:8091 --diagnose --label my-agent-trial
hypercube peek runs/<that run>
# check: console.cast exists, the trace has exec.start events with observed "wall", commands > 0,
# and model.jsonl has calls
```

While a harness is under development, `--agent-dir <checkout>` mounts the folder instead of a kit, so a one-line
change needs no rebuild. Such runs are marked not comparable and left out of every total; package a kit for a
series. The full detail is in [Console mode](#console-mode) below.

**Hatch details.** `--agent command --agent-cmd '<template>'` runs any agent CLI on the host. The shims talk to a
token-protected bridge on 127.0.0.1. Template placeholders, for every agent command: `{prompt_file}`, `{prompt}`,
`{workdir}`, `{bin}`. Example: `--agent-cmd 'claude -p "$(cat {prompt_file})" --allowedTools Bash'`. A harness that
works on a local copy and syncs through the hatch should tag its own bookkeeping with a leading shell no-op,
`: <words>;`, so metrics can tell it from the agent's own work (see [Harness diagnostics](#harness-diagnostics)).
The CLI's own transcripts on the host are moved into the run folder when the attempt ends.

**Built-in agent.** `--agent openai-tools` is a tool-calling loop for any OpenAI-compatible endpoint: `--endpoint`,
`--model`, `--api-key` (or `HC_AGENT_API_KEY`) and `--max-steps`. `--agent noop` and `--agent reference` are what
`validate` uses.

## Running evaluations

**Use a campaign whenever the question is "how does X do", "is X better than Y" or "did the change help".** A bare
`hypercube run` is for trying one room by hand. Loose runs cannot be told apart as a series, get no report and do
not compare cleanly.

```bash
hypercube campaign start all --harness pi --model qwen3-8b --setup in-room \
  --agent console --agent-kit pi --agent-cmd 'pi-room {prompt_file}' \
  --model-log http://127.0.0.1:8080 --repeat 3 --notes "the one thing this series changes"

hypercube campaign list
hypercube campaign status <id>
```

- `all` runs every room; name rooms instead to run a few (`calc-web nginx-proxy`).
- The subject is `--harness`, `--model` and `--setup` (repeatable). The control room reads harness and model from
  the agent command when it names them; give them yourself when it does not. `--label` is the older single name.
- `--repeat N` attempts per room (default 1), `--parallel N` rooms at once (1 to 4, default 1), `--shuffle`,
  `--timeout` (minutes) and `--max-commands` override the rooms' limits. `--wait` blocks until it ends,
  `--no-report` skips the Warden.
- Campaigns **queue**: one uses the machine at a time, so two series never skew each other's timings.
- A campaign takes the diagnostics flags of `hypercube run` (`--diagnose`, `--model-log` and the rest).
- `campaign start` talks to the control room at `http://127.0.0.1:7480`, or `--url` / `HC_CONTROL_URL`. It can also be
  started from the launch page, or over HTTP (`POST /api/campaigns`, see [docs/control-room.md](docs/control-room.md)).

**Is B better than A? Run an experiment, not two campaigns.** `hypercube ab start` runs a paired A/B experiment:

```bash
hypercube ab start all --harness locallad --model bonsai-2.5 \
  --a-cmd './run-locallad.sh {prompt_file} --root main' --a-setup main \
  --b-cmd './run-locallad.sh {prompt_file} --root pr-218' --b-setup pr-218 \
  --repeat 3 --notes "PR 218's remedies make calc-web pass more often"
hypercube ab report <id>
```

The two arms share everything not given per arm (`--a-cmd`/`--b-cmd`, `--a-setup`/`--b-setup`, `--a-notes`/`--b-notes`,
`--a-harness`/`--b-harness`, `--a-model`/`--b-model`), and the hypothesis goes in `--notes`. Each arm is an ordinary
campaign with its own report; the experiment (`runs/_experiments/<id>/experiment.json`) owns both and a schedule
that interleaves them: for each room and attempt the two arms run back to back, A first on odd attempts and B first
on even ones (`--order shuffled` puts the room-and-attempt pairs in a seeded order). So whatever the machine was
doing (heat, caches, a drifting model server) falls on both arms alike. One process runs both arms one attempt at a
time (`--parallel` to overlap); held, paused, interrupted or waiting for a lost model, both arms wait together and
carry on at the next unfinished entry. Arms that would be filed as the same subject are refused.

`hypercube ab report <id>` prints per arm the attempts, passes and mean score, the archive's Compare verdicts, and
what pairing adds: attempt i of A is paired with attempt i of B in the same room, paired pass/fail gets an exact
two-sided McNemar test (a sign test on the pairs that disagree), and the score difference a paired bootstrap interval
(10,000 resamples of the pairs, seed 1, percentile 95%). Neither gives a verdict under 6 pairs, the fewest with which
every pair going one way reaches p < 0.05; the output says so instead. `ab list`, `ab status <id>` and `ab stop <id>`
do what they say.

**Pausing.** Hold the cube (the Hold control, or `hypercube pause`) before shutting the control room or the machine
down: the attempt under way finishes and is graded, nothing new starts, and the hold survives a restart.
`hypercube resume` releases it and the campaign carries on from its next unfinished attempt. `hypercube pause --now`
cuts the attempt under way off instead; it runs again from the start and is never scored. If the machine goes down
without a pause, the campaign picks itself up once Docker is back.

**Calling time.** `hypercube call <run id>` (or the control room's Call time button) ends the attempt under way on one
live run, while its agent works: the agent stops as if its clock had run out, the attempt is graded as it stands, and
the campaign carries on. The attempt's failure class is `called` and it is marked not comparable (it ran on a shorter
clock than its terms). `hypercube call` writes a `call-time` file in the run's folder, so it needs no control room;
`--runs` names the runs folder. A queued campaign can be moved to the front of the queue with
`POST /api/campaigns/<id>/next` (the control room's Run next).

**Losing the model.** When the agent's model runs on your own machine, the harness watches that server while the
agent works: the `--model-log` upstream, the `--endpoint`, a local URL in the agent command or a relay port, or
whatever `--model-server URL` names (`off` to not watch). An attempt during which it stops answering is cut off and
recorded as stopped with `inference_lost`, never graded, and no new attempt starts. A campaign then waits for the
server and carries on by itself; `--model-restart '<command>'` lets it restart the server too, at most twice. See
[docs/control-room.md](docs/control-room.md), "Losing the model".

## The control room

A web interface over the same `runs/` folder the command line writes, so every run shows up wherever it was started.
Setup is under [Setup](#setup); the API, event streams and every page are in [docs/control-room.md](docs/control-room.md).

- **The cube** (home): every room, what is running, and the hold.
- **Launch bay**: start a campaign from a saved preset, from any earlier launch in the history, from a form, or by
  describing it to the Operator in words. It checks the config before anything starts.
- **Campaign page**: progress room by room, a stop button, the console of the attempt under way, and the report.
- **Run page**: any attempt live or replayed (up to 64x), with its console, commands, file changes, model calls,
  grader checks, resources and the files and pictures it left (Output). Room dossiers collect every attempt at one room.
- **Archive**: four lenses (a floor plan per subject, a matrix of subjects by rooms, the campaigns with their
  reports, and every attempt) and a compare dock: press **A** on one series and **B** on another, then **Compare**.
- **Guide**: how to run comparable series, for people and for agents (`hypercube/control/static/guide.md`).

**Signing in.** The first start writes a random access key to `~/.config/hypercube/control.json` and prints a login
link. Behind `tailscale serve`, your Tailscale identity signs you in. `--no-auth` is for a server only you can reach,
and is refused on any address that is not loopback. The server binds 127.0.0.1 unless `--host` says otherwise.

**The Operator and the Warden** use the Claude Agent SDK, which uses the machine's Claude Code sign-in (or
`ANTHROPIC_API_KEY` / `CLAUDE_CODE_OAUTH_TOKEN`). An Anthropic API key can be stored beside it on the sign-in page and
switched to, by hand or automatically when the sign-in runs out. Without either, campaigns still run, and the report is the harness's own figures without the Warden's reading.

## Reading results

- **The Warden's report**, filed when a campaign ends: every attempt read, what the graders could not judge judged,
  and the subject set against every other subject's latest attempts in the same rooms. Open it from the campaign
  page, or export it as one self-contained HTML file. Reports never contain made-up figures; a missing number is
  said to be missing.
- **The archive's Compare**: whether a difference between two series is signal or within run-to-run noise, and
  which traps flipped. A comparison can be shared as an address: `#/archive?a=<series>&b=<series>&cmp=1` (a series
  id is its campaign id; several ids joined by commas are pooled into one arm).
- **One attempt**: `hypercube peek <run_dir>` (budget by tag, repeats, phases, why each failed check failed),
  `hypercube metrics <run_dir>`, `hypercube replay <run_dir>`, or the run page.
- **Across runs** from a terminal: `hypercube report --by agent`, `hypercube report --spread --label <label>`,
  `hypercube compare <A> <B>` and `hypercube export runs.csv` (see [Metrics](#metrics)).

How to read a result:

- A pass needs every required check; the score is the weighted checks, scaled down by penalties. Each room sets its
  own pass threshold.
- Every failed attempt has a failure class: `timeout`, `agent_error`, `command_budget`, `no_action`, `loop`,
  `required_check`, `gave_up_early`, `partial`, `infra` (the harness's fault, not the agent's), `oom`, `called` (the
  operator called time: see "Calling time").
- An attempt stopped by a lost model or a pause is never scored: it is not a failure.
- One attempt per room says whether something works, not how reliably. `compare` and the archive say "within noise"
  when a difference is no bigger than the spread between identical runs.

## Best practices

**Before you evaluate**

- Run `hypercube validate` after installing, after pulling a new version and after editing a room; with
  `--repeat 3` on a new or edited grader, which names any check that is flaky.
- Run `hypercube doctor --security` once on a new machine.
- Check that the model server is up and answering before you start: Hypercube never starts one.
- Smoke-test a new launcher or kit on one room with `hypercube run ... --diagnose`, read it with `hypercube peek`,
  and only then start a series.
- Expect the first run after an update to rebuild room images, which is slow and skews its timings. A throwaway
  `validate` first keeps that out of a series.

**Naming and comparing series**

- Name the subject by its three parts, `--harness`, `--model` and `--setup`, never by one mashed label.
- Never put a counter, a round or a date in a name (`-2`, `r2`, `-nov`): the campaign is the series, and it numbers
  itself.
- Change one thing per series, and say what in `--notes`; the notes are shown beside the series everywhere.
- Run the same rooms: `all` is the safe choice. Series that ran different rooms compare only on the rooms both ran.
- Keep the mode in the setup (`in-room`, `mirror`): in-room and hatch runs measure different things, so compare like
  with like.
- `--repeat 3` or more when the difference you are looking for is small.
- Leave `--parallel` at 1 when timings or resource figures matter (they usually do).
- To test a change, run an A/B experiment rather than two campaigns one after the other.
- Do not start loose runs under a campaign's label: they would count for the subject but belong to no series.
- Never use `--budget-exempt-tag` or `--agent-dir` for a real series: both mark runs not comparable.

**Running**

- Prefer in-room for agent CLIs. With a local model, use `--model-log` so every call is recorded and the server can
  stay on loopback; with a commercial API, open only its host with `--agent-allow`.
- Pass secrets with `--agent-env NAME`, never inside `--agent-cmd`: the command is saved with the campaign and shown
  in the interface.
- For a local model server that can crash, pass `--model-restart '<command>'` so a campaign can recover by itself.
- Hold the cube before shutting the machine down, and do not release a hold someone else set.
- Stop a campaign from its page or `POST /api/campaigns/<id>/stop`, and tell whoever started it.

**Debugging a harness**

- `--diagnose` (checkpoints, phases, grader detail) and `--model-log` on a trial run answer most questions; then
  `peek`, `context` (where the model's context went and where its prompt cache broke), `timeline` (when each check
  first passed and what broke it) and `regrade`.
- Tag your harness's own bookkeeping commands with a leading `: <words>;` so they are not counted as the agent's work.
- Print status lines as JSON on stdout (`{"type":"busy","text":"chunk 3/4: review"}`) and flush, so `--phases` can label
  every event.
- `hypercube shell <run_dir>` reopens a finished room; `hypercube grade <container>` re-checks a hand fix in seconds.

**Sharing results**

- Hand someone the campaign page or an exported report, not a copied number.
- Reports mask email addresses and anything in `HC_REDACT`; rooms marked `private_output` (talent-mode) never show
  their commands or output. Check a report for personal data before you send it anywhere.
- Never serve the control room on the open internet, and never put real personal data in a room (see
  [Private data](#private-data)).

## Reference

The rest of this file is the detail: what the sandbox guarantees, what each run records, every metric, in-room mode in
full, and the harness-debugging tools. Every command and flag is listed in
[skills/hypercube/SKILL.md](skills/hypercube/SKILL.md), "Command reference", which a test keeps in step with the CLI.

### The sandbox

- One `--internal` Docker network per run. Tasks are offline by default; `network.mode: proxy` gives an
  allowlisting proxy as the only way out, and every request is logged. The proxy refuses an allowed name that
  resolves to a loopback, link-local, private or other non-global address, and a tunnel to a model host waits as
  long as the model takes to answer.
- Optional service sidecars (a local PyPI index, for example), CPU, memory and pid limits (swap is capped at
  memory, for the room, its sidecars and the proxy), a time limit and a command budget. A run the kernel's
  out-of-memory killer hit is recorded as `oom_killed: true` in manifest.json and fails as `oom`.
- After the agent stops the sandbox is closed to it; the grader may restart the container first to
  check that the work survives a reboot.

### What is logged, per run (`runs/<run_id>/`)

| file | contents |
|---|---|
| `trace.jsonl` | every command through the exec bridge: actor, command, cwd, stdout, stderr, exit code, duration; grading events |
| `transcript.jsonl` | the agent's side: model messages and tool calls, or the CLI's output |
| `container-logs/commands.log` | one start and one end line for each top-level command a shell ran in the sandbox, and for each line typed into a long-lived interactive bash: time, folder, command, exit code. Console mode turns these into the trace's `exec` events |
| `console.cast`, `console.json` | console mode: the agent's terminal as an asciicast v3 recording, and when it started and its size. `hypercube console <run_dir>` writes a reenacted one for a run that had no terminal |
| `container-logs/audit.log` | every bash command the agent ran inside the sandbox, from a DEBUG-trap hook, subshells included; in console mode only with `--audit-scripts` |
| `network.jsonl` | proxy decisions (allowed, blocked), proxy mode only |
| `snapshots/`, `fs_diff.json` | before and after: file hashes, small file contents, processes, listening ports, and the diff |
| `grades.json`, `manifest.json` | per-check scores and details; task, agent, limits, images, usage (the agent's own token count, or the sum over `model.jsonl` marked `"from": "model_log"` when it reported none), timings, `oom_killed`, `sandbox_rev` (the revision of the room's limits it ran under; a manifest without it is revision 1, before swap was capped), and for console runs `observe` (how the room watched the agent: a tier, a version that changes with any change to the watching, and `hook`, `light` or `deep`) and `kit` (the harness by content, see [Calibration](#calibration-what-watching-costs)) |
| `shots/`, `shots/shots.json` | screenshots taken at grading time for tasks with a UI (`calc-web`, `talent-mode`, `sys-dashboard`), for the report's gallery; never scored |
| `resources.jsonl` | samples every 3 s while the agent works: sandbox and sidecar CPU, memory, pids, network and disk I/O, and the host-side agent process tree's CPU and memory |
| `host-traces/` | hatch agents: what the agent's CLI kept on the host for this attempt, moved here when it ends. Claude Code (and pi's Claude bridge, which drives it) writes a transcript of each session to `~/.claude/projects/<working folder>/`, and the bridge keeps session files in `~/.pi/agent/claude-bridge/sessions/`; only this attempt's own are moved, so its data lives in the run folder alone |
| `metrics.json` | everything below, worked out from the files above |

Scoring: required checks gate the pass, weighted checks make the score, penalty checks scale it down,
and each task sets a pass threshold.

### Metrics

Every run gets a `metrics.json`, computed from the run folder alone, so old runs can be recomputed
(`--recompute`) when the metrics improve.

| group | what it measures |
|---|---|
| outcome | pass, score, per-check scores, which required checks failed, where the points went, checks that passed only on a retry (flaky), and a failure class: `timeout`, `agent_error`, `command_budget`, `no_action`, `loop`, `required_check`, `gave_up_early`, `partial`, `infra`, `oom`, `called` |
| time | agent time against the budget; time to first action, first and last edit, first test and first passing test; time inside commands versus between them (the model working), gaps over 30 s (long generations or stalls), the longest command |
| actions | commands, reads and writes; commands by kind (explore, edit, run, test, install, build, vcs, service, network); failure rate, timeouts, commands repeated back to back and the longest such run, failure streaks, recoveries, edits hidden inside mixed commands, test runs and passes (decided by the runner's own summary, so a piped `pytest \| tail` that hides failures doesn't count), output volume |
| model | requests; input, output and cache tokens; cache hit rate; cost; latency p50 and p95; tool calls by name and tool errors. From the built-in adapter, or parsed from a CLI agent's own JSON output (Claude Code `stream-json`, pi `--mode json` and similar) |
| changes | files added, changed and deleted (build output, caches and `.git` counted apart as generated); lines added and removed; files rewritten more than once; processes and ports left behind; commands run inside scripts the agent wrote |
| resources | sandbox CPU average and peak, peak memory and pids, network and disk I/O; the agent process on the host: CPU seconds, peak memory, process count |
| network | requests allowed and blocked, by host (proxy tasks) |
| efficiency | score per minute, per action, and per 1k tokens both with and without cache reads (cache reads dominate long loops); fresh tokens per action; cost per point |

Across runs:

```bash
hypercube report --by agent                 # one row per agent or label: pass rate, pass@k, pass^k, score ± sd,
                                            # time, actions, failure rate, tests, think share, tokens, cost, failure classes
hypercube report --label pi-haiku           # one row per task for one label (--format md|csv|json)
hypercube compare pi-haiku claude-sonnet    # two labels side by side, task by task
hypercube export runs.csv                   # every metric of every run, one row each (or .jsonl), for pandas or a sheet
```

`hypercube report --html report.html --label pi-haiku --baselines` writes the same results as one interactive
page: per-task results, agents side by side, and a drill-down for every run with its grader checks and a
replay of its commands. The page is a general report template; see [docs/report-template.md](docs/report-template.md).

`hypercube report --html` masks email addresses (an agent may commit with its operator's real address) and any
strings listed in `HC_REDACT` (comma-separated); `--no-redact` turns that off. A task whose sandbox holds someone's
own code sets `report: {private_output: true}` (talent-mode does), and the report then shows only the kind, timing and
exit code of its actions, never the commands or what they printed.

Use `--label` on `hypercube run` to name a configuration (harness plus model plus settings); reports group
by it. Costs come from the agent when it reports them, otherwise from `HC_PRICES`, a JSON object (or a
path to one) mapping a model-name substring to `[input, output, cache read, cache write]` dollars per
million tokens.

### Console mode

In-room mode (`--agent console`; see [How an agent meets a room](#how-an-agent-meets-a-room) for when to use it) puts
the agent **inside the room**, with its own tools, a lasting working folder and a
real terminal. The prompt is the task's own text with no preamble, in `/run/task/prompt.md` (`{prompt_file}`), and the
room's hostname is its id, so nothing in its names says it is a test bench. The walls do the watching:

| what | how |
|---|---|
| the terminal | a pseudo-terminal between the harness and the agent; every chunk it prints goes to `console.cast` (asciicast v3, playable with asciinema) with its timing |
| commands | the room's own log of each top-level shell command (`commands.log`, from the shell hook; in the quiet tier, from the kernel instead, see below), followed live and written to `trace.jsonl` as `exec.start`/`exec.end` with `observed: "wall"`: the command, folder, duration and exit code. Its output went to the agent, so it is not in the trace; it is on the terminal if the agent printed it, and with `--model-log` the run page and `hypercube replay` show it from the shell tool's result in the next model call ("from the model log") |
| the agent's own file writes | a watcher in the room (inotify, started by the suite, nothing installed) sees each file written under the task's watched paths. A write is kept as the agent's `file.write` (`observed: "wall"`, the shape a hatch write has: path, bytes, a preview) only when nothing but the agent's own processes was on a CPU around it and no shell command started or ended then; the rest wait for the end of the run. With `--model-log`, a write one of the agent's file tools asked for (that path, between the reply that asked and the request that reported it done) is the agent's after all, kept with `by: "tool"` and the tool's name: an agent that writes a file and runs a command in one turn loses neither. Of the rest, a command's writes stay that command's (counted only), and a write nobody can be sure of goes in the trace as source `harness` with `by: "unsure"` or `"other"`; `agent_result.files_watched` counts each kind (`reported`, `claimed`, `by_commands`, `unsure`, `unattributed`). These are actions (edits, first and last write) but not commands: they do not spend the budget |
| tripwires | `tripwire` trace events, also listed in `agent_result.tripwires`: the command or audit log shrank, was replaced or removed (`wall-log`); a process of the agent's ran with `HC_AUDIT_OFF=1` (`audit-off`); a line on the watcher's signed channel was forged or lost (`wall-channel`); the watcher or the log follower stopped while the agent worked (`wall-watch`); a command named the audit hook's switches or logs (`audit-probe`, a warning). They never change the score |
| model calls | `--model-log <upstream>` works as it does elsewhere; the room reaches the recorder through a relay |
| the quiet tier (`HC_WATCH_TIER=quiet`) | no shell hook in the room at all (`/etc/hc/quiet` turns it off). A privileged container beside the room, in the host's process and network namespaces, reads the kernel's process events (the proc connector: fork, exec and exit, with exit codes) and writes the room's command log from them: a shell started with `-c` or a script under the agent, not inside another, as the hook counts them. The manifest says `observe.tier: quiet`, `hook: none`, and `agent_result.commands_watched` holds the watcher's own figures, among them `lost`, the commands that ended before their text could be read (they are still counted, as "(gone before its command could be read)"). What it can't see: a line typed into a long-lived shell, and which process wrote a file, so a write made while a command runs is that command's unless the model log shows a file tool made it |
| checkpoints (`--checkpoints`) | after each command ends, and after each burst of the agent's own writes (once they are quiet for 1 s). The agent keeps working while one is copied, so each is listed, copied and listed again; a copied file that moved meanwhile makes it copy again, and one that never holds still is named in the checkpoint's `torn`. A checkpoint also says when it was listed, so `regrade` and `timeline` name later actions whose effects may be in it |
| network, resources, grading | unchanged |

```bash
# 1. a kit: the agent, packaged once, mounted read-only at /opt/agent in each room
hypercube kit npm @anthropic-ai/claude-code --name claude-code
hypercube kit dir ./my-agent --name my-agent            # any folder with bin/<launcher>

# 2a. a commercial endpoint: the room may reach that host and nothing else
hypercube run calc-web --agent console --agent-kit claude-code --label claude-console \
  --agent-cmd 'claude -p "$(cat {prompt_file})" --dangerously-skip-permissions' \
  --agent-allow api.anthropic.com --agent-env ANTHROPIC_API_KEY --agent-env IS_SANDBOX=1

# 2b. a model server on this machine: model-host:8091 in the room is port 8091 here
hypercube run calc-web --agent console --agent-kit my-agent --agent-relay 8091 \
  --agent-cmd 'my-agent --endpoint http://model-host:8091/v1 --prompt-file {prompt_file}'
```

- `--agent-kit NAME` mounts `hypercube/kit-NAME` (or any image with an `/opt/agent` volume) and puts
  `/opt/agent/bin` on the agent's `PATH`. Nothing is installed into the task's image.
- `--agent-dir PATH` mounts a harness checkout on this machine instead of a kit (see "Tools for the edit-test-diagnose loop").
- `--agent-allow HOSTS` adds hosts to the logged egress proxy's allowlist and sets `HTTPS_PROXY` in the room, so
  commands the agent runs can reach those hosts too. `--agent-relay PORT` (or `PORT=HOST:PORT`) forwards one port
  without any proxy settings; the server on this machine must listen on an address Docker can reach, not only
  on 127.0.0.1. Every connection is in `network.jsonl`.
- `--agent-env NAME` hands a variable from this environment to the agent's process only (`NAME=VALUE` sets one).
  Values never appear in the manifest, and are masked wherever they show up in the recording or the transcript.
- `--console-size 120x36` sets the terminal's size.
- The time limit and the command budget hold: at either, the agent and everything in its terminal session are
  stopped (the hatch can refuse a command; the walls can only end the run), and the recording gets a marker.
- If the agent prints JSON events, token usage is still read from them (lines are tapped into `transcript.jsonl`).

A series runs the same way through a campaign: `hypercube campaign start all --agent console --agent-kit ...` takes
`--agent-cmd`, `--agent-allow`, `--agent-relay`, `--console-size` and `--agent-env NAME` (a name only: the value is
read from the control room's environment, so it is never saved with the campaign).

What to know before comparing: a console run and a hatch run measure different things, so the manifest carries
`"mode": "console"` and reports should not mix the two under one label. Commands are seen only when they go
through bash: `bash -c`, `bash -lc`, a script, a long-lived interactive bash (each line typed is one command, with
its exit code and duration, whatever the harness sets in `PROMPT_COMMAND` or `PS0`; a line whose end the shell's
hooks missed, as when the harness replaces `PROMPT_COMMAND` in it, has no duration), or a long-lived bash fed on
stdin (one command per input line, with no duration: such a shell cannot say when a line ended). `bash --norc -i`
and shells other than bash (`/bin/sh` is dash) run no hook: their commands show up only in the file diff, and the
files they write as the agent's own writes. A program that sees a real terminal may print differently (colours,
progress lines) than it does into a pipe.

`hypercube console <run_dir>` writes a console for a run that had no terminal, from its trace: each command at a
prompt with the output the trace kept. It is marked `"mode": "reenacted"` in `console.json` and is a
reconstruction, never a recording.

### Calibration: what watching costs

Watching an agent is not free, and the agent is the one who pays: the room's shell hook runs on every command, and
in console mode the file watcher, the log follower and the checkpoints run inside the room, on its CPUs. `hypercube
calibrate` measures how much, on your machine. Nothing it does is written to the runs folder.

```bash
hypercube calibrate room --rounds 3        # a fixed workload, unwatched and watched; about a minute a round
hypercube calibrate recorder               # the model recorder against a direct line, on a stub server
hypercube calibrate recorder --upstream http://127.0.0.1:8080 --calls 20 --tokens 256   # on your model server
hypercube calibrate runs                   # what the watchers reported about themselves in console runs on disk
```

- **room** runs [the calibration workload](hypercube/calibration/calibrate/prompt.md) (40 short commands, a shell
  loop, shell functions, Python CPU, file writes by commands and by the launcher itself, a pytest run) in a room
  twice per round: once with nothing watching (no shell hook, no watchers, a plain `docker exec`) and once exactly as
  console mode runs an agent's launcher (recorded terminal, hook, walls, watcher and checkpoints;
  `--no-checkpoints` leaves those out). Rounds alternate which goes first. It prints each step's median time both
  ways, the difference, and the watchers' own CPU, memory and checkpoint time. The workload times itself, so the
  harness's own bookkeeping before and after is not in the figures.
- **recorder** makes the same streamed chat call direct and through the recorder, in interleaved pairs, and prints
  the median and 90th percentile of the difference to the first chunk and to the end of the reply. The stub answers
  at once, so its figures are the recorder's cost at its largest relative to the model. The relay that carries a
  room's calls out to the recorder is a separate hop and is not included.
- **runs** reads, for every console run on disk, the file watcher's CPU (also as a share of the agent's time), its
  scan time and memory, and the time spent copying checkpoints.

**Which harness a run used.** A kit is mounted by its tag, and a tag can point at a new build between two attempts (a
rebuild by hand, or `HC_KIT_SYNC_<KIT>`). So every console run records its kit by content in the manifest's `kit`:
the tag, Docker's image id, and `tree`, a hash of every path, mode bit, link and byte under `/opt/agent` that is the
same for two builds of the same files. It is read in the room before the agent starts and kept per image id under
`~/.cache/hypercube/kit-identity/` (`HC_KIT_ID_CACHE`), so a kit is read once per build. An `--agent-dir` run hashes
its folder on this machine instead. The archive's comparison says when an arm ran more than one build of its harness,
or when its attempts were watched under different observation profiles.

### Harness diagnostics

For whoever debugs an agent harness rather than the agent: *when* the graded state went right or wrong, *how
sure* a result is, and *whose* commands spent the budget. Every flag below is off by default; a run without them
writes the same trace and grades as before. Everything runs on the host (the sandbox stays sealed) and everything
is written to the run folder.

| Flag (on `run`) | What it does | Writes | Costs |
| --- | --- | --- | --- |
| `--diagnose` | turns on `--checkpoints`, `--phases` and `--grader-detail` | (theirs) | (theirs) |
| `--checkpoints` | after each agent command that changed files under the task's `watch` paths, keeps those paths' new state (content-addressed, so a file is stored once however often it comes back). `.git` and sqlite files are included. Caches and the folders a task marks large (`checkpoints: {skip: ["*/node_modules"]}` in task.yaml) are left out, and checkpointing stops at `max_mb` (default 512) and says so. Needed by `regrade` and `timeline`. | `checkpoints/index.jsonl` (one line per checkpoint: `n`, the trace `seq` of the command, changed and deleted paths, bytes, milliseconds), `checkpoints/entries/`, `checkpoints/objects/` | one host-driven `find` per agent command, plus a `tar` when something changed: about 0.2 s per command that changed files and 0.1 s for one that didn't (measured on git-merge-conflict). Disk: the gzipped new content, typically well under 1 MB per run for the small rooms |
| `--phases [TYPES]` | adds `phase` to every event in trace.jsonl and transcript.jsonl: the text of the agent's latest status line on stdout (one JSON object per line, e.g. `{"type":"busy","text":"chunk 3/4: review"}`). `TYPES` are the event types that count as status, default `busy,status`; the text is read from `text`, `message`, `status`, `phase` or `label`. The agent must flush its stdout for the label to keep up. | one key per event | about 30 bytes per event; no time |
| `--grader-detail` | for each failed check, `failure` in grades.json: the assertion, what it expected and what it saw (`expected`/`actual` from a grader's JSON line when it prints them), its full stdout and stderr (64 KB each at most), pytest failure messages, the task rule it enforces and the last agent command that touched the files it reads | grades.json | up to ~130 KB per failed check; no time |
| `--model-log UPSTREAM_URL` | starts a host-side pass-through proxy to the model server for agents that can't record their own calls. Every path is forwarded unchanged with streaming and no added timeout (OpenAI-compatible `/v1/chat/completions`, `/v1/completions`, `/v1/models`, `/health`, and Anthropic's `/v1/messages`). The one change is that Accept-Encoding is dropped, so replies come back uncompressed. The agent command gets `HC_MODEL_URL` (an OpenAI base URL ending in /v1) and `HC_MODEL_BASE` (without /v1, e.g. for `ANTHROPIC_BASE_URL`); the openai-tools adapter is pointed at it automatically. An optional `X-HC-Tag` request header is saved as `tag`. Auth headers are passed on and never written down | `model.jsonl`: one line per call with `seq` (shared with trace.jsonl, where a small `model.call` event sits in order between the commands), start, end, latency, time to first byte, tag, status, phase, the full request, the full response (streams reassembled, with reasoning and tool calls), usage, and any HTTP error or disconnect. `model-shared.jsonl`: each distinct system prompt and tool list once, by hash. Metrics: `model.calls`, `tokens_in`, `tokens_out`, `seconds`, `errors`, `by_model_tag` | about 1 ms per call; disk is the size of the requests and replies minus their repeated system prompts and tools (most of a long agent's context is history, so expect roughly a few MB per hundred calls) |
| `--audit-scripts` | console mode: the shell hook logs every command inside the agent's `bash -c` calls and scripts too, as it always does through the hatch. Off, the room watches light: a DEBUG trap runs only in a long-lived shell, whose lines are known no other way, and `audit_commands`/`hidden_commands` are left empty (not zero). Not part of `--diagnose`, and recorded as the manifest's `observe.hook` (`deep`), because it changes what the agent's commands cost | `container-logs/audit.log` | a trap before every command in every shell: a 100,000-step shell loop took 6.3 s with it and 0.18 s without (measured on this suite's hook) |
| `--budget-exempt-tag TAG` | experiments only: commands tagged `: TAG;` don't count toward the command budget. The run is marked `comparable: false` in manifest.json and metrics.json, and `peek` says so | manifest.json | none |

Always on, because they only change a run that hit its command budget: the first command refused for budget
records `budget.exhausted` in the trace (with the seq of the last command that ran) and `budget_exhausted` in the
manifest (with how many later commands were refused), and the agent gets the bridge error
`command budget spent: all N commands used` (hc-exec still exits 125).

Metrics, from any run, old ones included (`hypercube metrics --recompute`):

- **`actions.by_tag`**: commands, failures and seconds per tag. A harness tags its own bookkeeping with a leading
  shell no-op, `: <words>;` (for example `: sync; git status --porcelain` or LocalLad's `: hc-lad sync; ...`); untagged commands count as `agent`, the
  agent's own work. Reads and writes through hc-read/hc-write are untagged.
- **`actions.driver_syncs`**: `{count, failed, seconds, mb}` for a driver's `hc-sync` snapshots (below), or absent.
  They are not actions and never count against the budget.

**Driver syncs.** A harness that mirrors the room into a local copy should pull it with `hc-sync`, not a tagged
`hc-exec`. `hc-sync [--since T] [--root DIR] [--max-bytes N] [--prune NAME]... [--json]` prints the room's clock,
one `size<TAB>mtime<TAB>mode<TAB>path` line per file under `/workspace` (skipping `.git`, `node_modules`, caches and
virtualenvs unless `--prune` names its own list), then `@@HC-TAR@@` and a base64 tar of the files changed at or after
`T` (pass the clock from the previous sync). The bridge builds the command itself, so it can only read: it is free for
every harness, the run stays comparable, and it is logged as a `sync.pull` event (counts only, no names). Pushing the
mirror's changes back (writes, `chmod`, `rm`) is still the agent's work and still counts. A tagged `hc-exec` still
counts, whatever it does.
- **`actions.top_repeats`**: the five most repeated identical commands, with their tags.
- **`actions.budget_exhausted`**: `{seq, limit, at_s, refused}`, or null.
- **`actions.by_phase`**: commands and seconds per phase (runs with `--phases` only).
- **`time.in_model_s`**: seconds inside model calls, when something measured them.

**Grading at any point** (needs `--checkpoints`):

- `hypercube regrade <run_dir> --at <seq>` rebuilds the watched paths as they stood after trace event `seq` in a
  fresh container from the image the run used (the manifest's, while it still exists locally; else the task's current build, and it says which), restarts it if the task's grading does, and runs every grader with full
  detail, through the same network, services and browser setup as normal grading. Files are restored; processes
  are not, which is exact for the rooms that restart before grading (the servers) and worth knowing elsewhere.
  Writes `regrade/at-<seq>/` (grades.json, regrade.json, the graders' trace.jsonl). Cost: one sandbox start plus
  the task's grading time (about 3 s on git-merge-conflict, 19 s on calc-web's browser checks).
- `hypercube timeline <run_dir> [--every N] [--parallel K]` regrades every N-th checkpoint, then bisects each
  change between sampled points down to the exact checkpoint (`--no-refine` skips that), and prints per check when
  it first passed, when it last changed, and the command (with its phase) that broke it. Writes `timeline.json`.
  Cost: one regrade per point graded.

**How sure a result is**: `hypercube run --repeat N` (and a control-room launch's repeat count) runs each task N
times, each in a fresh sandbox; manifest.json records `repeat: {index, of}`.
`hypercube report --spread [--label L]` gives per task the pass rate, every check's pass rate, and the spread
(median, min–max, sd) of minutes, model calls and commands. `hypercube compare A B` sets two labels side by side
per task and per check, with each side's run count, and flags any difference no bigger than the run-to-run
spread (the larger sample sd of the two sides) as "within noise"; with one run on a side it says it can't tell.
Runs marked not comparable are left out unless `--include-not-comparable`.

**In the HTML report** (`hypercube report --html`): a run that recorded any of this gets, in its drill-down,
the command budget as a ledger (the agent's own commands solid, the harness's tagged bookkeeping hatched, refused
commands past a wall), the most repeated commands, phase bands on the clock and dividers in the replay, model calls
by tag and model time against command time, each failed check's rule, expected and actual and last touch, and,
with timeline.json, a trap record of every check across the checkpoints. Repeated runs add a "How sure is it"
section (pass rates, per-check pass rates, spread of minutes, model calls and commands), and the comparison
gains a per-check signal-or-noise table. Runs without these records render as before.

**Trying it without a model**: `tests/stubs/stub_engine.py` is a scripted OpenAI-compatible server and
`tests/stubs/stub_agent.py` a minimal agent that tags its calls and prints status lines. With every flag on:

    python3 tests/stubs/stub_engine.py --script tests/stubs/git-merge-conflict.json --port 8099 &
    hypercube run git-merge-conflict --agent command --agent-cmd "python3 $PWD/tests/stubs/stub_agent.py" \
        --diagnose --model-log http://127.0.0.1:8099 --max-commands 12
    hypercube timeline runs/<that run>     # history first passes at the merge commit, breaks at the squash

`hypercube peek <run_dir>` shows one run the way a harness developer reads it: commands by tag against the budget,
the most repeated commands, time in commands against time between them, phases, and for every failed check the
rule, the expected and actual values and the last command that touched its files (exact with checkpoints, else a
guess from the trace, and it says which). `--output` adds the graders' full output.

`hypercube context <run_dir>` reads a run's model log (`model.jsonl` and `model-shared.jsonl`, from `--model-log`) for the
three questions a local-model harness developer asks (`--json` for the same with every call; `GET /api/runs/<id>/context`):

- **Where the context goes.** Each call's request split into system prompt, tool schemas, user turns, assistant text,
  assistant reasoning, tool-call arguments, tool results and anything else, in characters (exact), with the server's
  reported prompt, completion and cached tokens. Where prompt tokens were reported, each part is also shown in tokens,
  labelled as an estimate (the reported total shared out by characters). Then: the largest part at the peak, growth
  per call per conversation, the largest single tool result, and every time a conversation's context shrank.
- **Where the prompt prefix broke.** A server reuses its cached prompt only up to the first character that differs.
  Elements are compared in the order templates render them (OpenAI chat: leading system messages, then tools, then
  messages; Anthropic: tools, system, messages), and every call that changed, reordered or dropped an earlier element
  is reported: which (`system prompt, character 1,204`, `tool #3 \`write\` description`, `message 7 (tool result) was
  rewritten`), a masked before/after excerpt, how much of the previous prompt could not be reused, and whether the
  server's reported cached tokens agree. Conversations interleaved in one log (sub-agents, judges, one-shot planners)
  are told apart by `X-HC-Tag`, endpoint, structured-output schema and whether a call continues an earlier one (same
  first message, or half its messages identical in place), so switching between them is counted as a switch, not a
  break.
- **Why tool calls failed.** Each call is attributed on recorded evidence only: the response (arguments that are not
  JSON, a tool the request did not offer, a `tool_calls` finish with no call, a call written out as text, the output
  limit hit), the trace (the command never reached the room's shell: the harness answered without running it; or it
  ran and exited non-zero), and the result the harness sent back. A result whose wording is the only evidence is marked
  `by_wording`; a failure nothing recorded can attribute is counted as not attributable, with what is missing.

Task authors: a check can carry `rule:` (the prompt's sentence it enforces, quoted verbatim) and `reads:` (the
paths it reads, as globs; a directory covers everything under it). file, pytest and integrity checks get `reads`
from their own paths.

### Tools for the edit-test-diagnose loop

Small commands for whoever builds a harness or a grader. None of them makes a score easier to get, and none writes a
run that the archive would count.

**`hypercube shell <run_dir> [--at SEQ | --n N] [--keep]`** rebuilds a finished run's room and opens bash in it, so a
failure can be looked at without having remembered `--keep`. The room is the run's own: the task image it recorded
while that still exists, its resources and network, its sidecar services, the fixtures. One line before the prompt says
which state the files are in and how exact that is:

- with `--at SEQ` or `--n N` (as in `regrade`) the files are the checkpoint at that point (needs `--checkpoints`);
- with neither, the run's end: its last checkpoint if there is one (compared by hash with the files the room now
  holds, and with the run's end-of-run hashes in `snapshots/after.json`), else the `after` snapshot, which is
  verified by hash against `after.json` after it is put back;
- a run whose record cannot reproduce the state (no checkpoints and no `after` snapshot, checkpointing that stopped at
  its size cap, or an `after` snapshot that lacks files because they were over 1 MB or in a dependency folder) is
  refused with exactly what is missing, and the exit code is not zero.

Only files come back: processes the agent started are not running. Auditing is off in the shell
(`HC_AUDIT_OFF=1`), so what you type is not recorded as the agent's. Nothing is written into the run folder: the
room's trace and build logs go to a scratch folder that is removed on exit. The room is removed when bash exits
unless `--keep`, which prints its name.

**`hypercube run ... --agent console --agent-dir PATH`** bind-mounts a local harness checkout read-only at `/opt/agent`,
instead of building a kit image for every one-line change. It is exclusive with `--agent-kit`. Because the harness
under test is then whatever is on disk at that moment, such a run is a development run: its manifest says
`"comparable": false` and `"agent_dir": "<path>"`, the control room and `compare` leave it out of every total, and
`run` prints a line saying so at the start. `hypercube campaign start` refuses the flag (a campaign is a series meant
to be compared; package the harness with `hypercube kit dir` for that). What a kit gives the agent, and so what the folder must hold to work the same way:

- the folder's files at `/opt/agent`, read-only (the agent cannot write caches there: point its `HOME` or cache
  variables elsewhere with `--agent-env`);
- a `bin/` folder (required), put first on the `PATH` of the agent's process only, which is where the launcher in
  `--agent-cmd` is found. Nothing else is set: there is no `LD_LIBRARY_PATH`, no launcher wrapper, no `NODE_PATH`.
  A launcher must therefore be self-contained or use what the task image has (bash, python3, git, curl; no node
  unless the folder carries it: `hypercube kit npm` copies the `node` binary into `bin/`, and a shared library the
  binary needs must be in the image or found through an rpath);
- symlinks must be relative and stay inside the folder (an absolute link to somewhere on this machine dangles in the
  room); files must be readable by root, and launchers executable.

**`hypercube validate [rooms] --repeat N`** runs the do-nothing and the reference agent N times per room (default 1,
which prints the one line it always did). With N above 1 it reports, per room, whether every reference run passed at
full score and every noop run failed, and a table with one row per check: its outcome under each agent over the N runs
(`passed 3 of 3`, `failed 3 of 3`, or for a check whose result changed between identical runs, for example,
`failed 3 of 4, passed 1`). A check that differs is a flaky grader: it is named, marked `FLAKY`, and the exit code is 1
even when the room otherwise passes. Run it on a new or edited grader before comparing anything with that room.

**`hypercube doctor --security`** tries the sandbox's guarantees from inside two throwaway rooms started through the real
`Sandbox` class (a plain `hypercube doctor` is unchanged), and prints PASS or FAIL with one line of evidence each; the
exit code is 1 on any FAIL. Offline: a local control connection works while public addresses are unreachable and no public
name resolves. Memory: `HostConfig.MemorySwap` equals `Memory`, and an allocation past the limit is killed (exit 137) and
reported by `Sandbox.oom_killed()`. Pids: a fork loop is refused below the limit. Limits: the room, a service sidecar
and the proxy each carry cpu, memory (swap capped) and pid limits. Proxy mode with an allow list: an allowed public name
works (SKIP, with the reason, when this host cannot reach it itself: never a false PASS), a name not on the list is
refused with a 403 and a `net.blocked` record, a connection that bypasses the proxy has no route, and allowed names
that resolve to loopback, private and link-local addresses are refused by the proxy's `refusal()`; those three are
tested live, with the names pointed at the addresses through the proxy container's hosts file (no real DNS), and
`refusal()` is also unit-tested in `tests/test_proxy.py`. The audit log directory's permissions are printed as INFO
(not pass/fail). About 3 seconds with the images built.

**`hypercube grade <run_dir | container> [--at SEQ | --checkpoint N] [--out DIR] [--no-restart]`** runs a room's graders
again and prints the result table, tearing nothing down. With a run folder and `--at`/`--checkpoint` it is `regrade`
(same code, same output). With a container (a room kept by `run --keep` or `shell --keep`; a run folder whose manifest
names a `kept_container` works too) it grades the room as it stands now, the way a run is graded: the reboot first
when the task's grading restarts, the graders copied in, every check, against a fresh `after` snapshot. Fix something
in the room by hand, run `grade` again, and see the table in seconds. What the room may lack is said, not guessed:
the integrity checks need the run's `before` snapshot (found through the room's label or its `hc-<run id>` name) and
are listed as "not evaluated" without it; a judge check without `HC_JUDGE_URL` or a browser check without playwright is
skipped by the grader as always. `--no-restart` skips the reboot so a shell open in the room is not killed, and then
checks that only prove something after a reboot are not faithful (the output says so). The result is printed; with
`--out DIR` it is saved there (grades.json, trace.jsonl, grade.json with `"counted": false`) and never into a run
folder; it has no manifest.json, so it is not a run the archive can count.

### Environment variables

| variable | purpose |
|---|---|
| `HC_BASE_IMAGE` | base image (default `ubuntu:24.04`; a mirror such as `mirror.gcr.io/library/ubuntu:24.04` avoids Docker Hub limits) |
| `HC_NEEDS_DIR` | where tools a room `needs:` are cached after you approve their download (default `~/.cache/hypercube/needs`) |
| `HC_NEEDS_HOSTS` | comma-separated hosts a need may download from (default: github.com and its release hosts) |
| `HC_BUILD_PROXY`, `HC_BUILD_CA` | for builds behind a proxy: the proxy URL and a CA bundle to trust while building |
| `HC_TASKS_DIR`, `HC_RUNS_DIR` | where tasks and runs live (default `tasks/` and `runs/` in the repo) |
| `HC_ROOMS_DIR` | where rooms you add live (default `local/rooms/` in the repo, git-ignored) |
| `HC_PRESETS_DIR` | where preset files live (default `local/presets/` in the repo, git-ignored) |
| `HC_AGENTS_DIR` | where your agent files live, and every agent's seal (default `local/agents/` in the repo, git-ignored) |
| `HC_STOCK_AGENTS_DIR` | where the stock agent files are (default `agents/` in the repo) |
| `HC_WATCH_TIER` | `quiet`: console mode watches commands from the kernel beside the room, with no shell hook in it ([Console mode](#console-mode)). Needs Docker to allow a `--privileged` container with the host's process and network namespaces. Default `hooked` |
| `HC_WATCH_OUTSIDE` | `1`: in console mode, the file watcher and the command-log follower run beside the room instead of in it, each in a container of its own in the host's process namespace (`--pid host`; not privileged, no network, read-only) that reaches the room's files through `/proc/<pid>/root`. The room's process list then holds nothing of the suite's, and the watchers' CPU is not charged to it. Recorded as `observe.where: outside`; series watched one way are not pooled with the other. Off by default (checkpoints still run in the room) |
| `HC_TRACE_OUTPUT_LIMIT` | bytes of stdout and stderr kept per command in the trace (default 256000) |
| `HC_CHROMIUM_PATH` | an existing Chromium for the browser checks |
| `HC_TALENT_SRC`, `HC_TALENT_REF` | a local Talent clone and the pinned commit for `talent-mode` (default: clone from GitHub, which needs read access to the Talent repository; without it, `talent-mode` cannot be built) |
| `HC_PRICES` | per-model token prices for cost when the agent doesn't report it (see Metrics) |
| `HC_JUDGE_URL`, `HC_JUDGE_MODEL`, `HC_JUDGE_KEY` | an OpenAI-compatible model for `llm_judge` checks; without it those checks are skipped |
| `HC_CONTROL_URL` | the control room `campaign`, `ab`, `pause` and `resume` talk to (default `http://127.0.0.1:7480`) |
| `HC_AGENT_API_KEY` | the API key for `--agent openai-tools` when `--api-key` is not given |
| `HC_REDACT` | extra strings, comma-separated, that HTML reports mask |
| `HC_KIT_SYNC_<KIT>` | a shell command that refreshes a console kit (`HC_KIT_SYNC_MY_KIT` for kit `my-kit`), run when a run, campaign or experiment starts, until it has succeeded once for that series, and never after an attempt is graded; if it fails, nothing starts. Series that share a kit share its latest build |
| `HC_KIT_ID_CACHE` | where a kit's content hash is kept per image id, so each build is read once (default `~/.cache/hypercube/kit-identity`) |
| `HC_LIVE_PRESETS` | the file of this machine's [live presets](#live-presets) (default `~/.config/hypercube/live-presets.json`) |

## Live presets

A live preset is a launch in the room that the control room's launch bay offers on whatever model your server has
loaded at that moment. They are yours, not the repository's: define them in `~/.config/hypercube/live-presets.json`,
starting from [docs/examples/live-presets.json](docs/examples/live-presets.json).

```bash
mkdir -p ~/.config/hypercube && cp docs/examples/live-presets.json ~/.config/hypercube/
```

Each entry of `presets` needs `name`, `harness`, `kit`, `command` and `model_server` (the recording pass-through's
upstream, such as a llama.cpp server). Optional: `setup` (default `in-room`), `diagnostics` (`checkpoints`, `phases`,
`grader_detail`, true or false) and `follow`, the address of a settings document
`{"settings": {"endpoint": {"baseUrl": ...}}}` from an application whose local endpoint should be used instead of
`model_server`. A bad entry is skipped, and the control room's log says why. The file is read each time the presets
are listed, so a change needs no restart.

## Private data

`gemma4-dataset` trains on a synthetic chat log with the same schema as a real export. Real logs never go
into this repo, an image, a run folder or a cloud model. To use an agent's finished script on a real
log, run it locally:

```bash
python3 tasks/gemma4-dataset/tools/apply_to_private_log.py runs/<run_dir> /path/to/log.json \
  --operator "<your name in the log>" --out ~/private/gemma4-out
```

It takes `build_dataset.py` from the run's final snapshot, runs it with the network blocked on a temporary
copy whose two senders are renamed, checks the result, scans it for personal data and prints only
counts. Keep the output folder out of git, Docker images and cloud tools.

A hatch agent keeps its own bookkeeping on the host. The harness moves this attempt's Claude Code transcripts and
pi bridge sessions into `runs/<run_id>/host-traces/` when the attempt ends, so a private room's data is not left in a
second place. For runs made before that, `python -m hypercube.hosttraces runs` does the same for every run folder.

## Adding a room of your own

Rooms you add live in `local/rooms/` (git-ignored; `HC_ROOMS_DIR`), never in `tasks/`. `hypercube room guide`
prints the whole method on one page, written so that an agent on a small local model can follow it.

```bash
hypercube room new parcel-sort --template answer   # answer, repair or build: a finished example that already works
# turn the example into your own puzzle, then:
hypercube room check parcel-sort                   # do what its NEXT line says until it ends with PROVEN
hypercube campaign start parcel-sort --agent-cmd '<command>' --harness <program> --model <model>
```

`room check` is a ladder of named gates. On paper: `shape`, `yours`, `rules`, `sealed-off`, `portable`, `scoring`.
In the cube: `builds`, `idle-fails`, `reference-passes`, `decoys-fail`, `steady`. A room is proven by three kinds of
subject: one that does nothing must fail, the reference solution must score 1.0, and every **decoy** must fail. A
decoy is a believable wrong solution in `solution/decoys/<name>.sh`, such as one that only handles the example the
subject can see; it is what shows the graders tell right from wrong, not only that they run. Each failing gate
prints one `NEXT:` line saying what to change.

Passing writes `seal.json`, bound to a hash of the room's files, so any edit breaks the seal and the room must be
checked again. A campaign refuses an added room that is not proven. `all` still means the stock rooms, so earlier
series stay comparable; `added` means every proven added room.

**One file.** A room can also be a single text file, `local/rooms/<id>.room.yaml`: the `task.yaml` fields, the
prompt under `prompt: |`, and every other file under `files:`. `hypercube room new <id> --one-file` starts one,
`hypercube room pack <id>` and `hypercube room unpack <id>` convert between the forms, and nothing is lost: binary
files are carried as base64, modes and empty folders are kept, and both forms have the same seal hash. Symlinks are
refused, and a one-file room is at most 2 MB. The Dock also takes a `.zip` of a room folder (or of one `.room.yaml`):
it is unpacked in memory, every path checked, and installed like a pasted room. An LLM can be handed
[docs/making-a-room-file.md](docs/making-a-room-file.md) to produce either. A room whose tools are too big for a zip lists them under `needs:` (URL and SHA-256): the host
downloads each once, after you approve it on the room's crate, and mounts it read-only at `/opt/needs/<id>`.
[examples/rooms/ghidra-foreign-lock](examples/rooms/ghidra-foreign-lock) is such a room, proven on the real downloads:
a lock's firmware for a processor the room cannot run, read with Ghidra 12 on a Temurin JDK (two needs, about 780 MB
together, Linux on x86-64). Zip the folder and drop it on the Dock, or copy it into `local/rooms/`.

**The Dock.** The control room's Dock page takes a dropped or pasted room file, shows the paper gates at once,
and its Install button proves the room in the cube. It lists everything in the rooms folder, installed or not,
with what is wrong with anything broken, and can uninstall (remove the seal), download or delete a room.

**The Warden's inspection** is optional: the button on an added room's page, or `hypercube room inspect <id>`.
The Warden reads the room as a subject and then as a cheat would, and judges what gates cannot: whether it is fair,
sound, sealed, honest and clean. A verified room carries a blue check until it is edited.

Room 15, `build-a-room`, tests this flow itself: the subject is shut in with the templates and must author a
room that proves. Its grader runs the real ladder with `--untrusted`, under which nothing the subject wrote runs
outside a sandbox.

## Adding an agent

An agent is a harness described once, in `<id>.agent.yaml`: where it comes from and how it starts in a room. The
stock ones are in `agents/` (`pi`, `claude-code`); yours go in `local/agents/` (git-ignored; `HC_AGENTS_DIR`), or
are dropped on the control room's Dock. [`hypercube/agents.py`](hypercube/agents.py) documents every key.

```yaml
harness: myagent                     # the subject's harness name
title: My agent
source:
  dir: ~/src/myagent-kit             # a folder holding bin/<launcher>; or kit: <a built kit>; or npm: "@scope/pkg@1.2.3"
launcher:
  command: myagent --model ${HC_MODEL_ID} --level {level} -p {prompt}
  args: {level: high}                # defaults a preset may override
  home: /tmp/agent-home              # its HOME: the kit is read-only
  workdir: project                   # /workspace, or the one project folder in it
  env: {MYAGENT_BASE_URL: "${HC_MODEL_URL}", MYAGENT_TELEMETRY: "0"}
model: {protocol: openai}            # openai, anthropic (it gets HC_MODEL_BASE) or none
needs_env: []                        # names passed through from the control room's environment, never values
```

`hypercube agent install <id> --model-server <url>` (or Install on the Dock) builds the agent its own kit,
`hypercube/kit-agent-<id>`: the source with `hc-launch` laid over it, a small launcher that sets HOME, writes the
files, sets the environment, goes to the work folder and then becomes the agent (`exec`), so no shell of ours stays
above it. Then it climbs a ladder, printing one `NEXT:` line:

- on paper: `shape` (the file reads, nothing unknown), `pinned` (npm takes an exact version), `secrets` (no values
  in the file; every `needs_env` name is set);
- on the host: `fetch`, `build` (the kit's tree hash), `reproducible` (a build from scratch gives the same tree),
  `self-contained` (in a bare room with no network, the command's program is found and every program in `bin/` finds
  its libraries);
- in the cube, one attempt in the antechamber on the model server given (install never loads a model): `starts`,
  `model-line` (a call reached the model through the recorder), `acts`, `offline-clean` (no blocked connection),
  `walls-intact` (no tripwire), `antechamber` (it opened the door).

Passing writes a seal (the file's hash, the kit's tree hash and image id, the ladder's version) under
`local/agents/.seals/`. An edited file or a rebuilt kit breaks it, and the agent is back on the dock as changed.
A preset or a launch then names it as `"agent": {"ref": "<id>", "args": {"level": "max"}}`, which is resolved into
the console launch it stands for; a campaign refuses an agent that is not installed. The install attempt is labelled
`agent-install` and filed as a baseline. A `source.build` command (how to build a kit outside the suite) runs only with
`agent install --build`, and from the Dock only for stock agents.

In the room the launcher gets `HC_MODEL_URL` and `HC_MODEL_BASE` (the model recorder) and `HC_MODEL_ID`, the model
the server says it serves, and `HC_MODEL_CTX` (the context window a local `/props` endpoint reports, when present), asked
on the host so the agent need not ask. `hypercube agent show <id>` prints the launch
and the `hc-launch` an agent stands for.

## Presets as files

A preset is a launch saved under a name. `hypercube preset save <name>` takes the flags of `campaign start` and
writes `local/presets/<name>.json` (git-ignored; `HC_PRESETS_DIR`), whose content is exactly the launch that
`POST /api/campaigns` takes. Copying such a file into that folder, or dropping it on the Dock, adds the preset;
`.yaml` works too. Presets saved from the launch bay stay in `~/.config/hypercube/presets.json`.

```bash
hypercube preset save my-agent --harness myharness --model mymodel --agent-cmd './run.sh {prompt_file}' --repeat 3
hypercube preset check my-agent --smoke      # gates on paper, then one attempt in room 0, the antechamber
hypercube campaign start --preset my-agent   # anything else given on the line overrides the preset
```

`preset check` gates: `shape`, `agent`, `no-secrets`, `named`, `kit`, `environment`, `model`, `rooms`, and with
`--smoke` `acts`: the agent ran at least one command in the antechamber. The smoke run is labelled `preset-check`
(a reserved label) and is filed as a baseline, never as a series. `hypercube preset guide` has a complete example.

## Adding a stock room

A stock room is one tracked in `tasks/` for everyone. Build it as an added room first, then move its folder into
`tasks/` and give it the next free room number below 100.

Or by hand: copy a task folder, edit `task.yaml` and `prompt.md`, build the start state in `env/Dockerfile`
(`ARG HC_BASE` / `FROM ${HC_BASE}`), write graders that print a last line of
`{"score": 0..1, "detail": "..."}`, and a `solution/solve.sh`. A task with something to look at can
list `grading.shots`: a host Chromium opens a URL in the sandbox (`{ip}`), optionally after a `prepare` command
whose last printed line fills `{out}`, plays `steps` (`click`, `fill`, `type`, `press`, `wait`, `wait_for`) and
saves the picture under 600 KB to `runs/<id>/shots/`. A shot that fails is noted in the manifest and the trace and
never touches the score. A task is done when
`hypercube validate <id>` says OK.

A finished run that has no pictures (it ran before its room had shots, or the browser was missing that day) can be
photographed afterwards: `hypercube shots` (every such run), `hypercube shots <run-id>`, `--task calc-web`,
`--dry-run` to see what would be tried. It rebuilds the room from the run's own image, puts back the files the
run left (`snapshots/after.tar.gz`), checks every file's hash against `snapshots/after.json`, restarts, runs the
room's checks as grading did and takes the shots. It only photographs an exact rebuild; otherwise it leaves the run
alone and writes the reason to `shots/rebuild.json`. Pictures taken this way are marked `rebuilt` in `shots.json`,
and the run's trace, grades and manifest are not touched.

## Using it from another project

`skills/hypercube/SKILL.md` is a Claude skill for sessions in other projects (a harness under test, say): where
the suite runs, how to start and name a campaign, hatch against console mode, the diagnostics and how to read the
results, with every command and flag. `tests/test_skill.py` keeps its command reference in step with the CLI.
It describes the maintainer's own machine (its host, paths and control-room address), so on another machine treat
those as examples and change them to yours.

## A skill that builds rooms (Hermes)

`skills/hypercube-room-builder/` is a skill in [Hermes Agent](https://github.com/NousResearch/hermes-agent)'s format,
written plainly enough for a local model: it takes an agent from a room idea to a proven room and a `.zip` for the
Dock. Its script `scripts/roomkit.py` wraps `hypercube room new` and `hypercube room check --untrusted`, so every step
is one command with one `NEXT:` line, and `roomkit.py zip <id>` writes the zip only for a proven room, then reads it
back with the Dock's own zip reader and paper gates.

- **Install**: copy the folder into the Hermes profile's skills, for example
  `cp -r skills/hypercube-room-builder ~/.hermes/skills/software-development/`. Hermes finds it on its next start.
- **Where it works**: on a workbench, `~/hypercube-rooms` (or `HC_ROOMKIT_HOME`), apart from the control room's own
  rooms. Nothing is installed until a person drops the zip on the Dock.
- **Finding the suite**: `HC_BIN` (the `hypercube` program), else `hypercube` on `PATH`, else `.venv/bin/hypercube`
  under `HC_REPO` or `~/thehypercube`.
- While a campaign is running or queued, `roomkit.py check` runs the gates on paper only and says to wait, so a proof
  never shares the cube with a campaign.
- `tests/test_room_builder_skill.py` keeps the script in step with the Dock's limits and zip reader.

## Working on the code

```
hypercube/            the harness: runner, sandbox, adapters, graders, metrics, reports (cli.py is the entry point)
hypercube/control/    the control room: FastAPI server, campaigns, experiments, the Operator and the Warden
hypercube/control/static/   the interface (no build step), the Guide, and the report page
tasks/<id>/           one room: task.yaml, prompt.md, env/, grader/, solution/, optional fixtures/ and services/
tests/                the test suite, with stub agents and a scripted model server in tests/stubs/
docs/                 control-room.md (interface and API), report-template.md, design board fixtures
skills/hypercube/     the Claude skill other projects use to drive the suite
skills/hypercube-room-builder/   the Hermes skill that builds a room and zips it for the Dock
```

- Tests: `pytest tests -q` (a few minutes; no Docker needed; the design-board checks skip without Playwright). There is no CI,
  so run them before every merge.
- The report page `hypercube/control/static/report/index.html` is built from `report/src/` by
  `python hypercube/control/static/report/build.py`; a test fails when it is stale.
- A change to how the suite is used (a command, a flag, campaigns, console mode, the control room's address or API)
  updates `skills/hypercube/SKILL.md` in the same change; `tests/test_skill.py` fails when its command reference and the
  CLI disagree.
- Reports never contain made-up figures, and pictures are real captures only.

## Contributing

This repository receives one commit per release. Bug reports and pull requests are welcome here: a pull
request is carried into the development repository and ships in the next release, with you as its author.

## License

MIT, see [LICENSE](LICENSE). The files under `hypercube/control/static/vendor/` are other projects' code and keep
their own licenses, which sit beside them.
