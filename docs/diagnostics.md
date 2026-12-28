[TheHypercube](../README.md) / [Docs](README.md) / Harness diagnostics

# Harness diagnostics

This page is for you if you debug an agent's harness (the program that drives the model) rather than the agent,
or if you write a room's grader. It shows when the graded state went right or wrong, how sure a result is, and
whose commands spent the command budget. New to the words used here? See [concepts](concepts.md).

**On this page:** [Quick path](#quick-path) · [The flags](#the-flags) · [Budget records](#budget-records) ·
[Driver syncs](#driver-syncs) · [Extra metrics](#extra-metrics) · [peek](#peek) · [context](#context) ·
[Grading at any point](#grading-at-any-point) · [How sure a result is](#how-sure-a-result-is) ·
[shell](#shell) · [grade](#grade) · [Flaky graders](#flaky-graders) · [The sandbox check](#the-sandbox-check) ·
[Calibration](#calibration) · [Kit identity](#kit-identity) · [Without a model](#without-a-model) ·
[For room authors](#for-room-authors)

## Quick path

To debug a harness in five steps:

1. Try one room with the diagnostics on and every model call recorded:

   ```bash
   hypercube run git-merge-conflict --agent console --agent-kit my-kit \
     --agent-cmd 'my-agent {prompt_file}' --diagnose --model-log http://127.0.0.1:8080
   ```

2. Read the run: `hypercube peek runs/<run_id>`.
3. See where the model's context went and where its prompt cache broke: `hypercube context runs/<run_id>`.
4. See when each check first passed and what broke it: `hypercube timeline runs/<run_id>`, then
   `hypercube regrade runs/<run_id> --at <seq>` for one moment.
5. Reopen the room with `hypercube shell runs/<run_id>`, fix something by hand, and check it with `hypercube grade`.

Two habits make the records easier to read:

- Tag your harness's own bookkeeping commands with a leading `: <words>;` so they are not counted as the agent's
  work (see [Driver syncs](#driver-syncs)).
- Print status lines as JSON on stdout, such as `{"type":"busy","text":"chunk 3/4: review"}`, and flush, so
  `--phases` can label every event.

`--diagnose` (checkpoints, phases, grader detail) and `--model-log` on a trial run answer most questions.
`run` is for trying one room by hand. To compare harnesses or versions, start a [campaign](campaigns.md).

## The flags

Every flag below is off by default. A run without them writes the same trace and grades as before. Everything
runs on the host (the sandbox stays sealed) and everything is written to the run folder.

| Flag (on `run`) | What it does | Writes | Costs |
| --- | --- | --- | --- |
| `--diagnose` | turns on `--checkpoints`, `--phases` and `--grader-detail` | (theirs) | (theirs) |
| `--checkpoints` | after each agent command that changed files under the task's `watch` paths, keeps those paths' new state (content-addressed, so a file is stored once however often it comes back). `.git` and sqlite files are included. Caches and the folders a task marks large (`checkpoints: {skip: ["*/node_modules"]}` in `task.yaml`) are left out, and checkpointing stops at `max_mb` (default 512) and says so. Needed by `regrade` and `timeline`. | `checkpoints/index.jsonl` (one line per checkpoint: `n`, the trace `seq` of the command, changed and deleted paths, bytes, milliseconds), `checkpoints/entries/`, `checkpoints/objects/` | one host-driven `find` per agent command, plus a `tar` when something changed: about 0.2 s per command that changed files and 0.1 s for one that didn't (measured on git-merge-conflict). Disk: the gzipped new content, typically well under 1 MB per run for the small rooms |
| `--phases [TYPES]` | adds `phase` to every event in `trace.jsonl` and `transcript.jsonl`: the text of the agent's latest status line on stdout (one JSON object per line). `TYPES` are the event types that count as status, default `busy,status`; the text is read from `text`, `message`, `status`, `phase` or `label`. The agent must flush its stdout for the label to keep up. | one key per event | about 30 bytes per event; no time |
| `--grader-detail` | for each failed check, `failure` in `grades.json`: the assertion, what it expected and what it saw (`expected`/`actual` from a grader's JSON line when it prints them), its full stdout and stderr (64 KB each at most), pytest failure messages, the task rule it enforces and the last agent command that touched the files it reads | `grades.json` | up to ~130 KB per failed check; no time |
| `--model-log UPSTREAM_URL` | starts a host-side pass-through proxy to the model server for agents that can't record their own calls. Every path is forwarded unchanged with streaming and no added timeout (OpenAI-compatible `/v1/chat/completions`, `/v1/completions`, `/v1/models`, `/health`, and Anthropic's `/v1/messages`). The one change is that Accept-Encoding is dropped, so replies come back uncompressed. The agent command gets `HC_MODEL_URL` (an OpenAI base URL ending in `/v1`) and `HC_MODEL_BASE` (without `/v1`, for example for `ANTHROPIC_BASE_URL`); the `openai-tools` adapter is pointed at it automatically. An optional `X-HC-Tag` request header is saved as `tag`. Auth headers are passed on and never written down | `model.jsonl`: one line per call with `seq` (shared with `trace.jsonl`, where a small `model.call` event sits in order between the commands), start, end, latency, time to first byte, tag, status, phase, the full request, the full response (streams reassembled, with reasoning and tool calls), usage, and any HTTP error or disconnect. `model-shared.jsonl`: each distinct system prompt and tool list once, by hash. Metrics: `model.calls`, `tokens_in`, `tokens_out`, `seconds`, `errors`, `by_model_tag` | about 1 ms per call; disk is the size of the requests and replies minus their repeated system prompts and tools (most of a long agent's context is history, so expect roughly a few MB per hundred calls) |
| `--audit-scripts` | console mode: the shell hook logs every command inside the agent's `bash -c` calls and scripts too, as it always does through the hatch. Off, the room watches light: a DEBUG trap runs only in a long-lived shell, whose lines are known no other way, and `audit_commands`/`hidden_commands` are left empty (not zero). Not part of `--diagnose`, and recorded as the manifest's `observe.hook` (`deep`), because it changes what the agent's commands cost | `container-logs/audit.log` | a trap before every command in every shell: a 100,000-step shell loop took 6.3 s with it and 0.18 s without (measured on this suite's hook) |
| `--budget-exempt-tag TAG` | experiments only: commands tagged `: TAG;` don't count toward the command budget. The run is marked `comparable: false` in `manifest.json` and `metrics.json`, and `peek` says so | `manifest.json` | none |

> [!WARNING]
> Never use `--budget-exempt-tag` or `--agent-dir` for a real series: both mark runs not comparable.

## Budget records

Two records are always on, because they only change a run that hit its command budget. The first command refused
for budget:

- records `budget.exhausted` in the trace (with the `seq` of the last command that ran);
- records `budget_exhausted` in the manifest (with how many later commands were refused);
- and the agent gets the bridge error `command budget spent: all N commands used` (`hc-exec` still exits 125).

## Driver syncs

**Tagging your commands.** A harness tags its own bookkeeping with a leading shell no-op, `: <words>;`, for
example `: sync; git status --porcelain` (LocalLad, one harness, uses `: hc-lad sync; ...`). Metrics then count
those commands under that tag. Untagged commands count as `agent`, the agent's own work. Reads and writes through
`hc-read` and `hc-write` are untagged. A tagged command still counts against the budget.

**Mirroring the room.** A harness that keeps a local copy of the room should pull it with `hc-sync`, not a tagged
`hc-exec`:

```bash
hc-sync [--since T] [--root DIR] [--max-bytes N] [--prune NAME]... [--json]
```

It prints:

1. the room's clock;
2. one `size<TAB>mtime<TAB>mode<TAB>path` line per file under `/workspace`, skipping `.git`, `node_modules`,
   caches and virtualenvs unless `--prune` names its own list;
3. `@@HC-TAR@@`, then a base64 tar of the files changed at or after `T` (pass the clock from the previous sync).

The bridge builds the command itself, so it can only read. It is free for every harness, the run stays
comparable, and it is logged as a `sync.pull` event (counts only, no names). Pushing the mirror's changes back
(writes, `chmod`, `rm`) is still the agent's work and still counts. A tagged `hc-exec` still counts, whatever it
does.

## Extra metrics

These come from any run, old ones included (recompute with `hypercube metrics --recompute <run_dir>`). The other
metric groups are in [results](results.md).

| Metric | What it holds |
| --- | --- |
| `actions.by_tag` | commands, failures and seconds per tag |
| `actions.driver_syncs` | `{count, failed, seconds, mb}` for a driver's `hc-sync` snapshots, or absent. They are not actions and never count against the budget |
| `actions.top_repeats` | the five most repeated identical commands, with their tags |
| `actions.budget_exhausted` | `{seq, limit, at_s, refused}`, or null |
| `actions.by_phase` | commands and seconds per phase (runs with `--phases` only) |
| `time.in_model_s` | seconds inside model calls, when something measured them |

## peek

To see one run the way a harness developer reads it:

```bash
hypercube peek runs/<run_id>             # several run folders are allowed
hypercube peek runs/<run_id> --output    # also the failed graders' full output
```

It shows:

- commands by tag against the budget, and the most repeated commands;
- time in commands against time between them;
- phases;
- for every failed check: the rule, the expected and actual values, and the last command that touched its files
  (exact with checkpoints, else a guess from the trace, and it says which).

## context

To find out where a run's model context went, read its model log (`model.jsonl` and `model-shared.jsonl`, written
by `--model-log`):

```bash
hypercube context runs/<run_id>           # the text report
hypercube context runs/<run_id> --calls   # also list every call: size, reported tokens, prefix
hypercube context runs/<run_id> --json    # the same as JSON, with every call
```

`--limit` sets the rows per section in the text (default 12). The control room serves the same at
`GET /api/runs/<id>/context`. It answers the three questions below.

### Where the context goes

Each call's request is split into system prompt, tool schemas, user turns, assistant text, assistant reasoning,
tool-call arguments, tool results and anything else. Sizes are in characters (exact), with the server's reported
prompt, completion and cached tokens. Where prompt tokens were reported, each part is also shown in tokens,
labelled as an estimate (the reported total shared out by characters).

Then: the largest part at the peak, growth per call per conversation, the largest single tool result, and every
time a conversation's context shrank.

### Where the prompt prefix broke

A server reuses its cached prompt only up to the first character that differs. Elements are compared in the order
templates render them:

- OpenAI chat: leading system messages, then tools, then messages;
- Anthropic: tools, system, messages.

Every call that changed, reordered or dropped an earlier element is reported:

- which element (`system prompt, character 1,204`, ``tool #3 `write` description``,
  `message 7 (tool result) was rewritten`);
- a masked before and after excerpt;
- how much of the previous prompt could not be reused;
- whether the server's reported cached tokens agree.

One log can hold several conversations (sub-agents, judges, one-shot planners). They are told apart by
`X-HC-Tag`, endpoint, structured-output schema and whether a call continues an earlier one (same first message,
or half its messages identical in place), so switching between them is counted as a switch, not a break.

### Why tool calls failed

Each failed call is attributed on recorded evidence only:

- the response: arguments that are not JSON, a tool the request did not offer, a `tool_calls` finish with no
  call, a call written out as text, the output limit hit;
- the trace: the command never reached the room's shell (the harness answered without running it), or it ran and
  exited non-zero;
- the result the harness sent back.

A result whose wording is the only evidence is marked `by_wording`. A failure nothing recorded can attribute is
counted as not attributable, with what is missing.

## Grading at any point

Both commands need a run made with `--checkpoints` (or `--diagnose`).

**One moment.** To grade the room as it stood after trace event `seq`:

```bash
hypercube regrade runs/<run_id> --at <seq>
hypercube regrade runs/<run_id> --checkpoint <n>   # or pick a checkpoint number
```

It rebuilds the watched paths in a fresh container from the image the run used (the manifest's, while it still
exists locally; else the task's current build, and it says which). It restarts the container if the task's
grading does, and runs every grader with full detail, through the same network, services and browser setup as
normal grading. Files are restored; processes are not. That is exact for the rooms that restart before grading
(the servers) and worth knowing elsewhere.

It writes `regrade/at-<seq>/` (`grades.json`, `regrade.json`, the graders' `trace.jsonl`). Cost: one sandbox start
plus the task's grading time (about 3 s on git-merge-conflict, 19 s on calc-web's browser checks). `--keep` keeps
the container for inspection.

**The whole run.** To see when each check first passed and what broke it:

```bash
hypercube timeline runs/<run_id>                       # every checkpoint
hypercube timeline runs/<run_id> --every 5 --parallel 2
```

It regrades every N-th checkpoint, then bisects each change between sampled points down to the exact checkpoint
(`--no-refine` skips that). Per check it prints when it first passed, when it last changed, and the command (with
its phase) that broke it. It writes `timeline.json`. Cost: one regrade per point graded.

## How sure a result is

To measure the spread between identical runs, repeat them, then compare:

```bash
hypercube run git-merge-conflict --agent command --agent-cmd '<command>' --repeat 5 --label my-agent
hypercube report --spread --label my-agent
hypercube compare my-agent my-other-agent
```

- `run --repeat N` (and a control-room launch's repeat count) runs each task N times, each in a fresh sandbox.
  `manifest.json` records `repeat: {index, of}`.
- `report --spread` gives per task the pass rate, every check's pass rate, and the spread (median, min to max,
  sd) of minutes, model calls and commands.
- `compare A B` sets two labels side by side per task and per check, with each side's run count. It flags any
  difference no bigger than the run-to-run spread (the larger sample sd of the two sides) as "within noise". With
  one run on a side it says it can't tell. Runs marked not comparable are left out unless
  `--include-not-comparable`.

### In the HTML report

In a report from `hypercube report --html`, a run that recorded any diagnostics gets, in its drill-down:

- the command budget as a ledger (the agent's own commands solid, the harness's tagged bookkeeping hatched,
  refused commands past a wall);
- the most repeated commands;
- phase bands on the clock and dividers in the replay;
- model calls by tag, and model time against command time;
- each failed check's rule, expected and actual values and last touch;
- with `timeline.json`, a trap record of every check across the checkpoints.

Repeated runs add a "How sure is it" section (pass rates, per-check pass rates, spread of minutes, model calls
and commands), and the comparison gains a per-check signal-or-noise table. Runs without these records render as
before.

## shell

The tools from here to [Flaky graders](#flaky-graders) are for whoever builds a harness or a grader. None of them
makes a score easier to get, and none writes a run that the archive would count.

> [!TIP]
> To try a local harness checkout without building a kit for every change, use `run --agent console
> --agent-dir PATH`. Such a run is a development run and is not comparable. See
> [developing a harness](agents-and-kits.md#developing-a-harness).

To rebuild a finished run's room and open bash in it (you do not need to have remembered `--keep`):

```bash
hypercube shell runs/<run_id>              # the files as the run left them
hypercube shell runs/<run_id> --at <seq>   # as they stood after a trace event
hypercube shell runs/<run_id> --n <n>      # or after a checkpoint (--checkpoint is the same)
```

The room is the run's own: the task image it recorded while that still exists, its resources and network, its
sidecar services, the fixtures. One line before the prompt says which state the files are in and how exact that
is:

- With `--at` or `--n` the files are the checkpoint at that point (needs `--checkpoints`).
- With neither, you get the run's end: its last checkpoint if there is one (compared by hash with the files the
  room now holds, and with the run's end-of-run hashes in `snapshots/after.json`), else the `after` snapshot,
  which is verified by hash against `after.json` after it is put back.
- A run whose record cannot reproduce the state is refused with exactly what is missing, and the exit code is not
  zero. That happens with no checkpoints and no `after` snapshot, with checkpointing that stopped at its size cap,
  or with an `after` snapshot that lacks files because they were over 1 MB or in a dependency folder.

Good to know:

- Only files come back. Processes the agent started are not running.
- Auditing is off in the shell (`HC_AUDIT_OFF=1`), so what you type is not recorded as the agent's.
- Nothing is written into the run folder: the room's trace and build logs go to a scratch folder that is removed
  on exit.
- The room is removed when bash exits unless you pass `--keep`, which prints its name.

## grade

To run a room's graders again and print the result table, tearing nothing down:

```bash
hypercube grade <container>                  # a kept room, as it stands now
hypercube grade runs/<run_id> --at <seq>     # a run folder: the same as regrade
```

A kept room is one left by `run --keep` or `shell --keep`. A run folder whose manifest names a `kept_container`
works too. It grades the room the way a run is graded: the reboot first when the task's grading restarts, the
graders copied in, every check, against a fresh `after` snapshot. So you can fix something in the room by hand,
run `grade` again, and see the table in seconds.

What the room may lack is said, not guessed:

- The integrity checks need the run's `before` snapshot (found through the room's label or its `hc-<run id>`
  name) and are listed as "not evaluated" without it.
- A judge check without `HC_JUDGE_URL`, or a browser check without Playwright, is skipped by the grader as always.

`--no-restart` skips the reboot so a shell open in the room is not killed. Checks that only prove something after
a reboot are then not faithful (the output says so).

The result is printed. With `--out DIR` it is saved there (`grades.json`, `trace.jsonl`, `grade.json` with
`"counted": false`) and never into a run folder. It has no `manifest.json`, so it is not a run the archive can
count.

## Flaky graders

To check that a grader gives the same answer every time, run it on a new or edited room before comparing anything
with that room:

```bash
hypercube validate git-merge-conflict --repeat 3
```

`validate` runs the do-nothing agent and the reference agent N times per room (default 1, which prints one line).
With N above 1 it reports, per room, whether every reference run passed at full score and every do-nothing run
failed. A table has one row per check with its outcome under each agent over the N runs (`passed 3 of 3`,
`failed 3 of 3`, or for a check whose result changed between identical runs, for example
`failed 3 of 4, passed 1`). A check that differs is a flaky grader: it is named, marked `FLAKY`, and the exit
code is 1 even when the room otherwise passes.

## The sandbox check

To try the sandbox's guarantees from inside two throwaway rooms (run it once on a new machine):

```bash
hypercube doctor --security
```

It prints PASS or FAIL with one line of evidence each, and exits 1 on any FAIL. Plain `hypercube doctor` checks
Docker, images and optional tools instead.

| Area | What is tried |
| --- | --- |
| Offline | a local control connection works while public addresses are unreachable and no public name resolves |
| Memory | `HostConfig.MemorySwap` equals `Memory`, and an allocation past the limit is killed (exit 137) and reported by `Sandbox.oom_killed()` |
| Processes | a fork loop is refused below the pid limit |
| Limits | the room, a service sidecar and the proxy each carry CPU, memory (swap capped) and pid limits |
| Proxy allow list | an allowed public name works (SKIP, with the reason, when this host cannot reach it itself: never a false PASS); a name not on the list is refused with a 403 and a `net.blocked` record; a connection that bypasses the proxy has no route |
| Proxy refusals | allowed names that resolve to loopback, private and link-local addresses are refused by the proxy's `refusal()`. These are tested live, with the names pointed at the addresses through the proxy container's hosts file (no real DNS), and `refusal()` is also unit-tested in [test_proxy.py](../tests/test_proxy.py) |

The audit log folder's permissions are printed as INFO (not pass or fail). It takes about 3 seconds with the
images built.

## Calibration

What watching costs. Watching an agent is not free, and the agent is the one who pays: the room's shell hook runs
on every command, and in console mode the file watcher, the log follower and the checkpoints run inside the room,
on its CPUs. `hypercube calibrate` measures how much, on your machine. Nothing it does is written to the runs
folder.

```bash
hypercube calibrate room --rounds 3   # a fixed workload, unwatched and watched; about a minute a round
hypercube calibrate recorder          # the model recorder against a direct line, on a stub server
hypercube calibrate recorder --upstream http://127.0.0.1:8080 --calls 20 --tokens 256   # your model server
hypercube calibrate runs              # what the watchers reported about themselves in console runs on disk
```

**room** runs [the calibration workload](../hypercube/calibration/calibrate/prompt.md) (40 short commands, a
shell loop, shell functions, Python CPU, file writes by commands and by the launcher itself, a pytest run) in a
room twice per round:

- once with nothing watching (no shell hook, no watchers, a plain `docker exec`);
- once exactly as console mode runs an agent's launcher (recorded terminal, hook, walls, watcher and
  checkpoints).

Rounds alternate which goes first. It prints each step's median time both ways, the difference, and the watchers'
own CPU, memory and checkpoint time. The workload times itself, so the harness's own bookkeeping before and after
is not in the figures. `--no-checkpoints` leaves checkpoints out, `--audit-scripts` watches as a run with that
flag does, `--keep` keeps the calibration runs' folders and says where.

**recorder** makes the same streamed chat call direct and through the recorder, in interleaved pairs, and prints
the median and 90th percentile of the difference to the first chunk and to the end of the reply. The stub answers
at once, so its figures are the recorder's cost at its largest relative to the model. The relay that carries a
room's calls out to the recorder is a separate hop and is not included.

**runs** reads, for every console run on disk, the file watcher's CPU (also as a share of the agent's time), its
scan time and memory, and the time spent copying checkpoints.

Each subcommand takes `--json`.

## Kit identity

A console run records which harness build it used, by content rather than by name. This matters because a kit (the
agent packaged as an image) is mounted by its tag, and a tag can point at a new build between two attempts: a
rebuild by hand, or `HC_KIT_SYNC_<KIT>`.

The manifest's `kit` holds:

- the tag;
- Docker's image id;
- `tree`, a hash of every path, mode bit, link and byte under `/opt/agent`, which is the same for two builds of
  the same files.

It is read in the room before the agent starts and kept per image id under `~/.cache/hypercube/kit-identity/`
(`HC_KIT_ID_CACHE` changes the folder), so a kit is read once per build. An `--agent-dir` run hashes its folder on
this machine instead. The archive's comparison says when an arm ran more than one build of its harness, or when
its attempts were watched under different observation profiles.

## Without a model

You can try every diagnostic with no model server. [stub_engine.py](../tests/stubs/stub_engine.py) is a scripted
OpenAI-compatible server and [stub_agent.py](../tests/stubs/stub_agent.py) a minimal agent that tags its calls and
prints status lines. From the repository root, with every flag on:

```bash
python3 tests/stubs/stub_engine.py --script tests/stubs/git-merge-conflict.json --port 8099 &
hypercube run git-merge-conflict --agent command --agent-cmd "python3 $PWD/tests/stubs/stub_agent.py" \
    --diagnose --model-log http://127.0.0.1:8099 --max-commands 12
hypercube timeline runs/<that run>   # history first passes at the merge commit, breaks at the squash
```

## For room authors

A check in `task.yaml` can carry two keys that make failure reports clearer:

| Key | What it is |
| --- | --- |
| `rule:` | the prompt's sentence the check enforces, quoted word for word |
| `reads:` | the paths the check reads, as globs; a folder covers everything under it |

`file`, `pytest` and `integrity` checks get `reads` from their own paths. See [rooms](rooms.md).

## Next

- [Results](results.md): every metric group, the reports and what each run folder holds.
- [Agents and kits](agents-and-kits.md): console mode and developing a harness.
- [Campaigns](campaigns.md): once it works, run a series that can be compared.

---

← [The control room](control-room.md) · [All the docs](README.md) · [Reference](reference.md) →
