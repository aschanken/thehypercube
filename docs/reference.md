[TheHypercube](../README.md) / [Docs](README.md) / Reference

# Reference

Every command, environment variable and settings file in one place. Follow the links for how each is used.

**On this page:** [Commands](#commands) · [Environment variables](#environment-variables) ·
[Files and folders](#files-and-folders)

## Commands

Every flag is listed in [skills/hypercube/SKILL.md](../skills/hypercube/SKILL.md) under "Command reference",
which a test keeps in step with the CLI. `hypercube <command> --help` is always current.

| Command | Purpose | More |
|---|---|---|
| `hypercube list` | list tasks (rooms) | [Rooms](rooms.md) |
| `hypercube doctor` | check Docker, images and optional tools; `--security` tries the sandbox's guarantees | [Getting started](getting-started.md), [Diagnostics](diagnostics.md) |
| `hypercube build` | build task images | [Rooms](rooms.md) |
| `hypercube run` | run tasks with an agent, to try a room by hand | [Getting started](getting-started.md), [Diagnostics](diagnostics.md) |
| `hypercube validate` | prove each task: doing nothing fails, the reference passes | [Diagnostics](diagnostics.md) |
| `hypercube room templates` | the room templates, one line each | [Rooms](rooms.md) |
| `hypercube room new` | start a room from a template | [Rooms](rooms.md) |
| `hypercube room check` | the ladder of gates that proves an added room | [Rooms](rooms.md) |
| `hypercube room list` | every room with its number, origin and state | [Rooms](rooms.md) |
| `hypercube room guide` | the short authoring guide | [Rooms](rooms.md) |
| `hypercube room pack` | a folder room as one text file | [Rooms](rooms.md) |
| `hypercube room unpack` | a one-file room into a folder | [Rooms](rooms.md) |
| `hypercube room inspect` | ask the Warden to inspect a proven room | [Rooms](rooms.md) |
| `hypercube shots` | take screenshots of finished runs that have none | [Rooms](rooms.md) |
| `hypercube agent list` | every agent file and its state | [Agents and kits](agents-and-kits.md) |
| `hypercube agent check` | the gates on paper for an agent file | [Agents and kits](agents-and-kits.md) |
| `hypercube agent install` | build an agent's kit, try it and seal it | [Agents and kits](agents-and-kits.md) |
| `hypercube agent show` | the console launch an agent stands for | [Agents and kits](agents-and-kits.md) |
| `hypercube agent uninstall` | remove an agent's seal; the file stays | [Agents and kits](agents-and-kits.md) |
| `hypercube kit` | build an agent kit from a folder or an npm package | [Agents and kits](agents-and-kits.md) |
| `hypercube campaign start` | queue a campaign | [Campaigns](campaigns.md) |
| `hypercube campaign list` | every campaign, newest first | [Campaigns](campaigns.md) |
| `hypercube campaign status` | one campaign | [Campaigns](campaigns.md) |
| `hypercube ab start` | queue a paired A/B experiment | [Campaigns](campaigns.md) |
| `hypercube ab list` | every experiment, newest first | [Campaigns](campaigns.md) |
| `hypercube ab status` | one experiment and its schedule | [Campaigns](campaigns.md) |
| `hypercube ab report` | the paired result | [Campaigns](campaigns.md) |
| `hypercube ab stop` | stop both arms | [Campaigns](campaigns.md) |
| `hypercube pause` | hold the cube: no new attempt starts | [Campaigns](campaigns.md) |
| `hypercube resume` | release the hold | [Campaigns](campaigns.md) |
| `hypercube call` | call time on a live attempt and grade it as it stands | [Campaigns](campaigns.md) |
| `hypercube preset save` | save a launch under a name | [Presets](presets.md) |
| `hypercube preset list` | every preset and its state | [Presets](presets.md) |
| `hypercube preset show` | a preset's launch as JSON | [Presets](presets.md) |
| `hypercube preset check` | say gate by gate whether a preset will work | [Presets](presets.md) |
| `hypercube preset delete` | remove a preset | [Presets](presets.md) |
| `hypercube preset guide` | the short guide to presets | [Presets](presets.md) |
| `hypercube report` | results across runs, or an HTML report | [Results](results.md) |
| `hypercube compare` | two labels or agents side by side | [Results](results.md) |
| `hypercube metrics` | every metric for one or more runs | [Results](results.md) |
| `hypercube export` | every run's metrics as one CSV or JSONL file | [Results](results.md) |
| `hypercube replay` | step through one run's commands | [Results](results.md) |
| `hypercube console` | reenact a console for a run that had no terminal | [Results](results.md) |
| `hypercube peek` | one run as a harness developer reads it | [Diagnostics](diagnostics.md#peek) |
| `hypercube context` | where a run's model context went | [Diagnostics](diagnostics.md#context) |
| `hypercube regrade` | grade a run as it stood after a given command | [Diagnostics](diagnostics.md#grading-at-any-point) |
| `hypercube timeline` | when each check first passed and what broke it | [Diagnostics](diagnostics.md#grading-at-any-point) |
| `hypercube shell` | rebuild a finished run's room and open a shell in it | [Diagnostics](diagnostics.md#shell) |
| `hypercube grade` | run a room's graders again | [Diagnostics](diagnostics.md#grade) |
| `hypercube calibrate recorder` | what the model recorder costs | [Diagnostics](diagnostics.md#calibration) |
| `hypercube calibrate room` | what watching a room costs | [Diagnostics](diagnostics.md#calibration) |
| `hypercube calibrate runs` | the watchers' own figures in past console runs | [Diagnostics](diagnostics.md#calibration) |
| `hypercube serve` | the control room, in a browser | [Control room](control-room.md) |

Inside a hatch run the agent also has `hc-exec`, `hc-read`, `hc-write` and `hc-sync` on its `PATH`. See
[agents and kits](agents-and-kits.md) and [driver syncs](diagnostics.md#driver-syncs).

## Environment variables

`hypercube serve --install-service` copies the shell's `PATH` and `HC_*` settings into the service. Keys and other
secrets for the control room go in `~/.config/hypercube/control.env` as `NAME=value` lines.

### Where things live

| Variable | Purpose | Default |
|---|---|---|
| `HC_TASKS_DIR` | where the stock rooms are | `tasks/` in the repo |
| `HC_RUNS_DIR` | where run records go | `runs/` in the repo |
| `HC_ROOMS_DIR` | where rooms you add live | `local/rooms/` in the repo |
| `HC_PRESETS_DIR` | where preset files live | `local/presets/` in the repo |
| `HC_AGENTS_DIR` | where your agent files live, and every agent's seal | `local/agents/` in the repo |
| `HC_STOCK_AGENTS_DIR` | where the stock agent files are | `agents/` in the repo |
| `HC_NEEDS_DIR` | where tools a room `needs:` are cached after you approve the download | `~/.cache/hypercube/needs` |

### Building rooms

| Variable | Purpose | Default |
|---|---|---|
| `HC_BASE_IMAGE` | base image; a mirror such as `mirror.gcr.io/library/ubuntu:24.04` avoids Docker Hub limits | `ubuntu:24.04` |
| `HC_BUILD_PROXY` | HTTP(S) proxy used during image builds only, never passed to a running sandbox | unset |
| `HC_BUILD_CA` | a CA bundle to trust while building (for proxies that intercept TLS) | unset |
| `HC_NEEDS_HOSTS` | comma-separated hosts a need may download from | github.com and its release hosts (`objects.githubusercontent.com`, `release-assets.githubusercontent.com`) |
| `HC_TALENT_SRC` | a local Talent clone for the `talent-mode` room | `~/.cache/hypercube/talent`, cloned from GitHub (needs read access to the Talent repository; without it `talent-mode` cannot be built) |
| `HC_TALENT_REF` | the commit `talent-mode` snapshots | the commit pinned in `tasks/talent-mode/env/prepare.sh` |

### Running agents

| Variable | Purpose | Default |
|---|---|---|
| `HC_AGENT_API_KEY` | the API key for `--agent openai-tools` when `--api-key` is not given | `none` |
| `HC_KIT_SYNC_<KIT>` | a shell command that refreshes a console kit (`HC_KIT_SYNC_MY_KIT` for kit `my-kit`). It runs when a run, campaign or experiment starts, until it has succeeded once for that series, and never after an attempt is graded. If it fails, nothing starts. Series that share a kit share its latest build | unset |
| `HC_NODE_IMAGE` | the Node image used to build kits from npm packages | `node:22-bookworm-slim` |
| `HC_PRICES` | token prices, for cost when the agent does not report it: a JSON object (or a path to one) mapping a model-name substring to `[input, output, cache read, cache write]` dollars per million tokens | unset |

### Watching

| Variable | Purpose | Default |
|---|---|---|
| `HC_WATCH_TIER` | `quiet`: console mode watches commands from the kernel beside the room, with no shell hook in it. Needs Docker to allow a `--privileged` container with the host's process and network namespaces | `hooked` |
| `HC_WATCH_OUTSIDE` | `1` (also `true`, `yes`, `on`): in console mode the file watcher and the command-log follower run beside the room instead of in it, each in a container of its own in the host's process namespace (`--pid host`; not privileged, no network, read-only) that reaches the room's files through `/proc/<pid>/root`. The room's process list then holds nothing of the suite's, and the watchers' CPU is not charged to it. Recorded as `observe.where: outside`; series watched one way are not pooled with the other. Checkpoints still run in the room | off |
| `HC_TRACE_OUTPUT_LIMIT` | bytes of stdout and stderr kept per command in the trace | 256000 |
| `HC_CONSOLE_LIMIT` | bytes of terminal output kept per console run | 24000000 |
| `HC_KIT_ID_CACHE` | where a kit's content hash is kept per image id, so each build is read once | `~/.cache/hypercube/kit-identity` |

### Grading and judging

| Variable | Purpose | Default |
|---|---|---|
| `HC_JUDGE_URL` | an OpenAI-compatible model for `llm_judge` checks; without it those checks are skipped | unset |
| `HC_JUDGE_MODEL` | the judge's model name | `judge` |
| `HC_JUDGE_KEY` | the judge's API key | `none` |
| `HC_CHROMIUM_PATH` | an existing Chromium for the browser checks | Playwright's own |

### The control room

| Variable | Purpose | Default |
|---|---|---|
| `HC_CONTROL_URL` | the control room that `campaign`, `ab`, `pause`, `resume`, `room inspect` and `preset check --smoke` talk to | `http://127.0.0.1:7480` |
| `HC_CONTROL_CONFIG` | the control room's settings file; `claude-access.json`, `classes.json` and `subjects.json` sit beside it unless overridden | `~/.config/hypercube/control.json` |
| `HC_CONTROL_PRESETS` | presets saved in the launch bay | `~/.config/hypercube/presets.json` |
| `HC_LIVE_PRESETS` | this machine's [live presets](presets.md) | `~/.config/hypercube/live-presets.json` |
| `HC_CONTROL_SUBJECTS` | the parts (harness, model, setup) set for labels | `subjects.json` beside `control.json` |
| `HC_CONTROL_CLASSES` | hand corrections of which subjects are local or commercial | `classes.json` beside `control.json` |
| `HC_OPERATOR_MODEL`, `HC_OPERATOR_EFFORT` | the Operator's model and effort | `claude-sonnet-5-5`, `low` |
| `HC_WARDEN_MODEL`, `HC_WARDEN_EFFORT` | the Warden's model and effort | `claude-opus-5-5`, `high` |
| `HC_READER_MODEL`, `HC_READER_EFFORT` | the model and effort of the reader that flags what a subject thought | `claude-haiku-5-5`, `low` |

Models and effort can also be set in `control.json`, as `{"models": {...}, "effort": {...}}`. The environment
variable wins.

### Reports

| Variable | Purpose | Default |
|---|---|---|
| `HC_REDACT` | extra strings, comma-separated, that HTML reports, `context` and the control room mask | unset |

### Skills

Read by the [room-builder skill](skills.md#the-room-builder-skill).

| Variable | Purpose | Default |
|---|---|---|
| `HC_ROOMKIT_HOME` | the skill's workbench folder | `~/hypercube-rooms` |
| `HC_BIN` | the `hypercube` program to use | `hypercube` on `PATH` |
| `HC_REPO` | a checkout to look in for `.venv/bin/hypercube` | `~/thehypercube` |

### Set by the suite

You read these, in an agent command or a grader. You do not set them.

| Variable | Given to | Holds |
|---|---|---|
| `HC_MODEL_URL` | the agent | the model recorder's OpenAI base URL, ending in `/v1` |
| `HC_MODEL_BASE` | the agent | the same without `/v1` |
| `HC_MODEL_ID`, `HC_MODEL_CTX` | the agent | the model the server says it serves, and its context window, when a local server reports them |
| `HC_PROMPT_FILE` | a hatch agent | the file holding the prompt |
| `HC_TASK` | a hatch agent | the room's id |
| `HC_BRIDGE_URL`, `HC_BRIDGE_TOKEN` | the hatch commands | how to reach the room |
| `HC_CONTAINER`, `HC_SANDBOX_IP` | host-side graders | the room's container and address |
| `HC_RUN_DIR`, `HC_TASK_DIR` | host-side graders | the run folder and the room's folder |
| `HC_PYTHON`, `HC_PACKAGE_ROOT` | host-side graders | the Python running the suite and the folder its package sits in |
| `HC_PACKAGE_DIR` | a room's `prepare.sh` | the suite's package folder |
| `HC_BASE` | a room's Dockerfile (build argument) | the image to build `FROM` |
| `HC_AUDIT_OFF` | the shell opened by `hypercube shell` | turns auditing off |
| `HC_CUBE_LATER` | the `build-a-room` room | rooms are checked where there is no Docker and proven afterwards |

A grader that prints `HC_INFRA` and exits 3 reports an infrastructure error, not a failed check.

### Other variables the suite reads

| Variable | Purpose |
|---|---|
| `ANTHROPIC_API_KEY` | a sign-in for the Operator and the Warden; the stock `claude-code` agent also needs it |
| `CLAUDE_CODE_OAUTH_TOKEN`, `ANTHROPIC_AUTH_TOKEN` | other sign-ins for the Operator and the Warden |
| `CLAUDE_CONFIG_DIR` | where Claude Code keeps its login and transcripts (default `~/.claude`) |
| `XDG_CONFIG_HOME` | moves `control.env` and the systemd unit (default `~/.config`) |

`--agent-env NAME` passes any other variable of yours to the agent.

## Files and folders

What the suite reads or writes outside a single run folder. What is inside `runs/<run_id>/` is in
[results](results.md).

### Under `~/.config/`

| Path | What it is |
|---|---|
| `~/.config/hypercube/control.json` | the control room's access key, cookie secret and allowed logins, and optionally models and effort |
| `~/.config/hypercube/control.env` | `NAME=value` lines for the control room service (keep it mode 600) |
| `~/.config/hypercube/claude-access.json` | how the Operator and Warden sign in to Claude, and a stored API key |
| `~/.config/hypercube/presets.json` | presets saved from the launch bay |
| `~/.config/hypercube/live-presets.json` | your [live presets](presets.md) |
| `~/.config/hypercube/subjects.json` | harness, model and setup set for labels |
| `~/.config/hypercube/classes.json` | hand corrections of local against commercial |
| `~/.config/hypercube/private-words.txt` | words `tests/test_portable.py` fails on if a tracked file holds them |
| `~/.config/systemd/user/hypercube-control.service` | written by `serve --install-service` |

### Caches and other places

| Path | What it is |
|---|---|
| `~/.cache/hypercube/needs/` | tools rooms `need:`, stored by their SHA-256 |
| `~/.cache/hypercube/kit-identity/` | kit content hashes, per image id |
| `~/.cache/hypercube/talent/` | the Talent clone for `talent-mode` |
| `~/.claude/projects/` | a hatch agent's Claude Code transcripts; this attempt's own are moved into its run folder |
| `~/.pi/agent/claude-bridge/sessions/` | session files of pi's Claude bridge, moved the same way |
| `~/hypercube-rooms/` | the room-builder skill's workbench (`rooms/`, `zips/`) |

### In the checkout

| Path | What it is |
|---|---|
| `local/` | yours, git-ignored |
| `local/rooms/` | rooms you add; a proven room holds `seal.json` |
| `local/presets/` | preset files; check results are kept in `local/presets/.checked/` |
| `local/agents/` | your agent files |
| `local/agents/.seals/` | the seals of installed agents |
| `local/machine.md` | your notes for the [hypercube skill](skills.md#the-hypercube-skill) |
| `local/private-words.txt` | the same as the file under `~/.config/hypercube/` |
| `runs/` | one folder per run |

### In `runs/`

| Path | What it is |
|---|---|
| `runs/<run_id>/` | one attempt's whole record |
| `runs/_campaigns/<id>/` | a campaign: `campaign.json`, `console.log`, and `pause` while held |
| `runs/_campaigns/hold.json` | present while the cube is held |
| `runs/_experiments/<id>/` | an A/B experiment |
| `runs/_reports/<key>/` | a report: `report.json` and `status.json` |
| `runs/_proofs/` | room proofs started from the control room |
| `runs/_inspections/` | the Warden's room inspections |
| `runs/_installs/` | agent installs started from the control room |
| `runs/_builds/` | image build logs |

The [control room page](control-room.md) says more about the files the control room adds to `runs/`.

## Next

- [Getting started](getting-started.md): install the suite and run your first attempt.
- [Campaigns](campaigns.md): the commands you will use most.
- [Diagnostics](diagnostics.md): the commands for debugging a harness.

---

← [Harness diagnostics](diagnostics.md) · [All the docs](README.md) · [Skills](skills.md) →
