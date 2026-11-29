# TheHypercube

An evaluation suite for task-oriented agents and harnesses. Every task is a solved problem with a known
start state and a checkable end state. Each run gets its own sealed Docker sandbox, and everything the
agent does is logged for analysis afterwards.

## Quick start

```bash
pip install -e .              # Python 3.10+, Docker running, your user in the docker group
hypercube doctor              # checks docker, images and optional tools
hypercube list
hypercube validate            # proves every task: the noop agent fails, the reference solution scores 1.0
hypercube run calc-web --agent openai-tools --endpoint http://localhost:1234/v1 --model my-model
hypercube report              # a results table across runs (see Metrics)
hypercube metrics <run_dir>   # every metric for one run
hypercube replay <run_dir>    # step through one run's commands
```

Browser checks (`calc-web`) need `pip install -e .[browser]` and `playwright install chromium`, or
`HC_CHROMIUM_PATH` pointing at an existing Chromium.

## Tasks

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

Each task folder holds `task.yaml` (the spec, validated against `hypercube/schema/task.schema.json`),
`prompt.md` (what the agent sees), `env/` (the image), optional `fixtures/` and `services/`, and two
folders the agent never sees: `grader/` and `solution/`. Graders and the reference solution are copied
into the sandbox only after the agent has stopped.

## Running an agent

- `--agent openai-tools`: a built-in tool-calling loop (bash, read_file, write_file, finish) for any
  OpenAI-compatible endpoint: LM Studio, llama.cpp, Ollama, vLLM. Use `--endpoint`, `--model`,
  `--api-key` (or `HC_AGENT_API_KEY`) and `--max-steps`.
- `--agent command --agent-cmd '<template>'`: runs any agent CLI on the host. The agent reaches the
  sandbox through shims on its PATH, `hc-exec`, `hc-read` and `hc-write` (and `hc-sync` for drivers), which talk to a
  token-protected bridge on 127.0.0.1. Template placeholders: `{prompt_file}`, `{prompt}`, `{workdir}`,
  `{bin}`. A sandbox preamble explaining the shims is prepended unless you pass `--raw-prompt`. Example:
  `--agent-cmd 'claude -p "$(cat {prompt_file})" --allowedTools Bash'`.
- `--agent noop` and `--agent reference` are what `validate` uses.

`--repeat N` runs each task N times, `--label` tags runs for the report, `--timeout` overrides a task's
limit in minutes, and `--keep` leaves the containers up for inspection.

**Losing the model.** When the agent's model runs on your own machine (llama.cpp, Ollama, LM Studio, vLLM),
`hypercube run` watches that server while the agent works: the `--model-log` upstream, the `--endpoint`, a local URL
in the agent command or a console relay port, or whatever `--model-server URL` names (`off` to not watch). An
attempt during which it stops answering is cut off and recorded as stopped with `inference_lost`, never graded, and
no new attempt starts. In a campaign the control room then waits for the server and carries on by itself;
`hypercube campaign start --model-restart '<command>'` lets it restart the server too, at most twice. See
`docs/control-room.md`, "Losing the model".

## The sandbox

- One `--internal` Docker network per run. Tasks are offline by default; `network.mode: proxy` gives an
  allowlisting proxy as the only way out, and every request is logged. The proxy refuses an allowed name that
  resolves to a loopback, link-local, private or other non-global address, and a tunnel to a model host waits as
  long as the model takes to answer.
- Optional service sidecars (a local PyPI index, for example), CPU, memory and pid limits (swap is capped at
  memory, for the room, its sidecars and the proxy), a time limit and a command budget. A run the kernel's
  out-of-memory killer hit is recorded as `oom_killed: true` in manifest.json and fails as `oom`.
- After the agent stops the sandbox is closed to it; the grader may restart the container first to
  check that the work survives a reboot.

## What is logged, per run (`runs/<run_id>/`)

| file | contents |
|---|---|
| `trace.jsonl` | every command through the exec bridge: actor, command, cwd, stdout, stderr, exit code, duration; grading events |
| `transcript.jsonl` | the agent's side: model messages and tool calls, or the CLI's output |
| `container-logs/commands.log` | one start and one end line for each top-level command a shell ran in the sandbox, and for each line typed into a long-lived interactive bash: time, folder, command, exit code. Console mode turns these into the trace's `exec` events |
| `console.cast`, `console.json` | console mode: the agent's terminal as an asciicast v3 recording, and when it started and its size. `hypercube console <run_dir>` writes a reenacted one for a run that had no terminal |
| `container-logs/audit.log` | every bash command the agent ran inside the sandbox, from a DEBUG-trap hook, subshells included |
| `network.jsonl` | proxy decisions (allowed, blocked), proxy mode only |
| `snapshots/`, `fs_diff.json` | before and after: file hashes, small file contents, processes, listening ports, and the diff |
| `grades.json`, `manifest.json` | per-check scores and details; task, agent, limits, images, usage, timings, `oom_killed`, and `sandbox_rev` (the revision of the room's limits it ran under; a manifest without it is revision 1, before swap was capped) |
| `shots/`, `shots/shots.json` | screenshots taken at grading time for tasks with a UI (`calc-web`, `talent-mode`, `sys-dashboard`), for the report's gallery; never scored |
| `resources.jsonl` | samples every 3 s while the agent works: sandbox and sidecar CPU, memory, pids, network and disk I/O, and the host-side agent process tree's CPU and memory |
| `host-traces/` | hatch agents: what the agent's CLI kept on the host for this attempt, moved here when it ends. Claude Code (and pi's Claude bridge, which drives it) writes a transcript of each session to `~/.claude/projects/<working folder>/`, and the bridge keeps session files in `~/.pi/agent/claude-bridge/sessions/`; only this attempt's own are moved, so its data lives in the run folder alone |
| `metrics.json` | everything below, worked out from the files above |

Scoring: required checks gate the pass, weighted checks make the score, penalty checks scale it down,
and each task sets a pass threshold.

## Metrics

Every run gets a `metrics.json`, computed from the run folder alone, so old runs can be recomputed
(`--recompute`) when the metrics improve.

| group | what it measures |
|---|---|
| outcome | pass, score, per-check scores, which required checks failed, where the points went, checks that passed only on a retry (flaky), and a failure class: `timeout`, `agent_error`, `command_budget`, `no_action`, `loop`, `required_check`, `gave_up_early`, `partial`, `infra`, `oom` |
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

## Console mode

By default a CLI agent runs on the host and reaches into the room through three commands (`hc-exec`,
`hc-read`, `hc-write`). That is easy to log, but it changes the agent: it cannot use its own shell tool, every
command starts in a fresh shell, and anything it does with its own tools happens on the host.

`--agent console` puts the agent **inside the room** instead, with its own tools, a lasting working folder and a
real terminal. The prompt is the task's own text with no preamble. The walls do the watching:

| what | how |
|---|---|
| the terminal | a pseudo-terminal between the harness and the agent; every chunk it prints goes to `console.cast` (asciicast v3, playable with asciinema) with its timing |
| commands | the room's own log of each top-level shell command (`commands.log`), followed live and written to `trace.jsonl` as `exec.start`/`exec.end` with `observed: "wall"`: the command, folder, duration and exit code. Its output went to the agent, so it is not in the trace; it is on the terminal if the agent printed it |
| the agent's own file writes | a watcher in the room (inotify, started by the suite, nothing installed) sees each file written under the task's watched paths. A write is kept as the agent's `file.write` (`observed: "wall"`, the shape a hatch write has: path, bytes, a preview) only when nothing but the agent's own processes was on a CPU around it and no shell command started or ended then; a command's writes stay that command's, and a write nobody can be sure of is counted in `agent_result.files_watched`, not reported. These are actions (edits, first and last write) but not commands: they do not spend the budget |
| tripwires | `tripwire` trace events, also listed in `agent_result.tripwires`: the command or audit log shrank, was replaced or removed (`wall-log`); a process of the agent's ran with `HC_AUDIT_OFF=1` (`audit-off`); a line on the watcher's signed channel was forged or lost (`wall-channel`); the watcher or the log follower stopped while the agent worked (`wall-watch`); a command named the audit hook's switches or logs (`audit-probe`, a warning). They never change the score |
| model calls | `--model-log <upstream>` works as it does elsewhere; the room reaches the recorder through a relay |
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

## Harness diagnostics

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

## Tools for the edit-test-diagnose loop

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

## The control room

```bash
pip install -e '.[control]'
hypercube serve                 # prints a login link for http://127.0.0.1:7480
tailscale serve --bg 7480       # optional: HTTPS on your tailnet, signed in by your Tailscale identity
```

A web interface over the same `runs/` folder: browse past runs, launch campaigns (tasks x repeats for one agent,
queued one at a time, up to four rooms in parallel), stop them, and watch any run live, including ones started
from a terminal. Finished runs can be replayed at up to 64x. See [docs/control-room.md](docs/control-room.md)
for the API and the event streams.

A series meant to be compared with another is started as a campaign, from the launch form or from a terminal:
`hypercube campaign start all --harness my-agent --model some-model --agent-cmd './agent.sh' --repeat 3` (then
`campaign list`, `campaign status <id>`). A subject is named by harness, model and setup, read from the command
when it names them; the series is the campaign. The control room's Guide page says how to make series comparable.

**Is B better than A?** `hypercube ab start` runs a paired A/B experiment: two arms (a control and a treatment) that
share everything not given per arm (`--a-cmd`/`--b-cmd`, `--a-setup`/`--b-setup`, `--a-notes`/`--b-notes`,
`--a-harness`/`--b-harness`, `--a-model`/`--b-model`), with the hypothesis in `--notes`. Each arm is an ordinary
campaign and series; the experiment (`runs/_experiments/<id>/experiment.json`) owns both and a schedule that
interleaves them: for each room and attempt the two arms run back to back, A first on odd attempts and B first on even ones (`--order shuffled`: the room-and-attempt pairs in a seeded
order, each pair back to back, A first on odd attempts and B first on even ones). One process runs both arms one
attempt at a time (`--parallel` to overlap), each attempt through `hypercube run` itself; held, paused, interrupted
or waiting for a lost model, both arms wait together and carry on at the next unfinished entry of the schedule.
Arms that would be filed as the same subject are refused.

`hypercube ab report <id>` prints per arm the attempts, passes and mean score, the archive's Compare verdicts (the same
code as `GET /api/compare`), and what pairing adds: attempt i of A is paired with attempt i of B in the same room, and
paired pass/fail gets an exact two-sided McNemar test (a sign test on the pairs that disagree), the score difference a
paired bootstrap interval (10,000 resamples of the pairs, seed 1, percentile 95%). Neither gives a verdict under 6
pairs, the fewest with which every pair going one way reaches p < 0.05; the output says so instead.
`ab list`, `ab status <id>` and `ab stop <id>` do what they say.

Each run page and report has an Output section: the files the subject left, opened in place, and pictures of
any page it built. The Operator and the Warden use the machine's Claude Code sign-in; an Anthropic API key can be
stored beside it on the sign-in page and switched to, by hand or automatically when the sign-in runs out.

## Using it from another project

`skills/hypercube/SKILL.md` is a Claude skill for sessions in other projects (a harness under test, say): where
the suite runs, how to start and name a campaign, hatch against console mode, the diagnostics and how to read the
results, with every command and flag. `tests/test_skill.py` keeps its command reference in step with the CLI.

## Environment variables

| variable | purpose |
|---|---|
| `HC_BASE_IMAGE` | base image (default `ubuntu:24.04`; a mirror such as `mirror.gcr.io/library/ubuntu:24.04` avoids Docker Hub limits) |
| `HC_BUILD_PROXY`, `HC_BUILD_CA` | for builds behind a proxy: the proxy URL and a CA bundle to trust while building |
| `HC_TASKS_DIR`, `HC_RUNS_DIR` | where tasks and runs live (default `tasks/` and `runs/` in the repo) |
| `HC_TRACE_OUTPUT_LIMIT` | bytes of stdout and stderr kept per command in the trace (default 256000) |
| `HC_CHROMIUM_PATH` | an existing Chromium for the browser checks |
| `HC_TALENT_SRC`, `HC_TALENT_REF` | a local Talent clone and the pinned commit for `talent-mode` (default: clone from GitHub) |
| `HC_PRICES` | per-model token prices for cost when the agent doesn't report it (see Metrics) |
| `HC_JUDGE_URL`, `HC_JUDGE_MODEL`, `HC_JUDGE_KEY` | an OpenAI-compatible model for `llm_judge` checks; without it those checks are skipped |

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

## Adding a task

Copy a task folder, edit `task.yaml` and `prompt.md`, build the start state in `env/Dockerfile`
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
