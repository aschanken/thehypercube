[TheHypercube](../README.md) / [Docs](README.md) / Reading results

# Reading results

This page covers where results live and how to read them: reports, comparisons, single attempts, tables across
runs, and what is recorded. Read it once you have at least one run or campaign.

**On this page:** [Where to look first](#where-to-look-first) · [The Warden's report](#the-wardens-report) ·
[Comparing two series](#comparing-two-series) · [Reading one attempt](#reading-one-attempt) ·
[Across runs](#across-runs) · [How to read a result](#how-to-read-a-result) ·
[What is logged](#what-is-logged) · [The metrics](#the-metrics) · [HTML reports](#html-reports) ·
[What reports hide](#what-reports-hide) · [Costs](#costs)

## Where to look first

An **attempt** (run) is one agent in one room, once. A **series** (campaign) is one launch of many attempts. A
**trap** is one of a room's checks.

| question | where to look |
|---|---|
| How did this campaign go? | [the Warden's report](#the-wardens-report) |
| Is series B better than series A? | [the archive's Compare](#comparing-two-series), or `hypercube ab report` for an [experiment](campaigns.md#ab-experiments) |
| Why did this attempt fail? | [`hypercube peek`](#reading-one-attempt), or the run page |
| How do all my agents do on all rooms? | [`hypercube report --by agent`](#across-runs) |
| Can I get the numbers into a spreadsheet? | [`hypercube export`](#across-runs) |

## The Warden's report

When a campaign ends, the **Warden** (a Claude agent) reads every attempt, judges what the graders could not,
and sets the subject against every other subject's latest attempts in the same rooms. Then it files a report.

1. Open it from the campaign page.
2. To send it to someone, press **Export one file**. You get one self-contained HTML file.

![The Warden's report for a campaign](img/report.webp)

*The Warden's report, on sample data.*

Good to know:

- Reports never contain made-up figures. A missing number is said to be missing.
- A judge-type check that the graders skipped is scored by the Warden beside the graded score. The graded score is
  never overwritten.
- The Warden needs Claude: the machine's Claude Code sign-in or an API key. Without either, the campaign still
  runs, and the report holds the harness's own figures without the Warden's reading.
- `--no-report` on `campaign start` turns the report off.
- A report can cover one campaign or everything one subject has done. The archive can write a subject's report
  on demand.
- `HC_WARDEN_MODEL` and `HC_WARDEN_EFFORT` change the Warden's model and effort.
- An optional "thinking reader", off by default, has a cheap model flag things in the agent's thinking. You
  switch it on in the launch bay. It needs a run with a model log.

The report's contents, its API and the reader are described in
[reports and the Warden](control-room.md#reports-and-the-warden).

## Comparing two series

In the archive (`#/archive` in the control room):

1. Press the **A** button on one series and the **B** button on another. Several series in one side are pooled
   into one arm.
2. Press **Compare**.

![The archive showing subjects by room](img/archive.webp)

*The archive, on sample data.*

The result says, for each headline figure, whether the difference is **signal** or **noise** (within the
run-to-run spread of identical attempts), and which traps flipped. It only compares rooms both sides ran, and it
warns when the sides differ in ways that matter (sandbox revision, mode, class, harness build).

- A figure measured on each attempt is noise when the difference is no bigger than the spread between repeated
  attempts. With no room tried twice there is no spread, and no verdict.
- "Rooms clean" and "rooms passed at least once" use an exact McNemar test over rooms, and need at least six
  shared rooms for a verdict.
- Stopped, lost, unfinished and not-comparable attempts are left out of every figure.

To share a comparison, copy the address:

```
#/archive?a=<series>&b=<series>&cmp=1
```

A series id is its campaign id. Several ids joined by commas are pooled into one arm.

See [comparing series](control-room.md#comparing-series-get-apicompare) for the exact rules. The archive also
has other views (floor plans, a matrix, campaigns, attempts) described in
[subjects and series](control-room.md#subjects-and-series). A run page also ranks its attempt against others of
the same kind, [local or commercial](control-room.md#local-or-commercial-and-the-field), in the same room.

## Reading one attempt

Each attempt has its own folder, `runs/<run_id>/`.

```bash
hypercube peek runs/<run_id>      # budget by tag, repeats, phases, why each failed check failed
hypercube metrics runs/<run_id>   # every metric, readable
hypercube replay runs/<run_id>    # step through its commands
```

| command | useful flags |
|---|---|
| `peek` | `--output` adds the failed graders' full output |
| `metrics` | `--recompute` works the metrics out again from the run folder |
| `replay` | `--no-output` shows the commands without what they printed |

`peek` and `metrics` take several run folders at once. To go further (why a harness misbehaved), see
[diagnostics](diagnostics.md).

The **run page** in the control room shows any attempt live or replayed (up to 64x), with its console, commands,
file changes, model calls, grader checks, resources, and the files and pictures it left (the Output tab). A
room's dossier collects every attempt at that room.

![A run page with the clock, the tape, the feed and the traps](img/live-run.webp)

*A run page, on sample data.*

For which files a room counts as its product, and when pictures are taken, see
[output and pictures](control-room.md#output-and-pictures).

## Across runs

From a terminal:

```bash
hypercube report --by agent                  # one row per agent or label
hypercube report --label pi-haiku            # one row per task for one label
hypercube compare pi-haiku claude-sonnet     # two labels side by side, task by task and check by check
hypercube report --spread --label pi-haiku   # how sure each result is
hypercube export runs.csv                    # every metric of every run, one row each (or runs.jsonl)
```

`--label` on `hypercube run` names a configuration (harness plus model plus settings), and reports group by it.

| command | what you get |
|---|---|
| `report --by agent` | pass rate, pass@k, pass^k, score ± sd, time, actions, failure rate, tests, think share, tokens, cost, failure classes |
| `report` | a table of the same, one row per label and task. `--format text\|md\|json\|csv` |
| `compare A B` | each label's pass rate, score, minutes, commands and per-check pass rates, with run counts. `--format text\|json` |
| `report --spread` | per task: pass rate, every check's pass rate, and the spread (median, min to max, sd) of minutes, model calls and commands |
| `export FILE` | one row per run, for pandas or a spreadsheet. The file name ends in `.csv` or `.jsonl` |

`pass@k` means at least one of the k attempts passed. `pass^k` means all of them did.

Useful flags:

- `--runs DIR` reads another runs folder (`report`, `compare`, `export`).
- `--baselines` includes the `noop` and `reference` runs in `report`. `export` always includes them.
- `--recompute` rebuilds each run's metrics first (`report`, `export`).

### How sure a result is

`hypercube run --repeat N` (and a control room launch's repeat count) runs each task N times, each in a fresh
sandbox, and records `repeat: {index, of}` in `manifest.json`. Then:

- `hypercube report --spread [--label L]` shows how much those attempts vary.
- `hypercube compare A B` flags any difference no bigger than the run-to-run spread (the larger sample sd of the
  two sides) as "within noise". With one run on a side it says it cannot tell.
- `compare` leaves out runs marked not comparable unless you add `--include-not-comparable`.

## How to read a result

- **Pass**: every required check passed.
- **Score**: the weighted checks, scaled down by penalty checks. Each room sets its own pass threshold.
- **Failure class**: every failed attempt has one: `timeout`, `agent_error`, `command_budget`, `no_action`,
  `loop`, `required_check`, `gave_up_early`, `partial`, `infra` (the harness's fault, not the agent's), `oom`
  (out of memory), or `called` (you [called time](campaigns.md#calling-time)). See
  [failure classes](concepts.md#failure-classes).
- **Never scored**: an attempt stopped by a lost model or a pause is not a failure.
- **One attempt** per room says whether something works, not how reliably. `compare` and the archive say "within
  noise" when a difference is no bigger than the spread between identical runs.

## What is logged

Everything about an attempt is in `runs/<run_id>/`.

| file | contents |
|---|---|
| `trace.jsonl` | every command through the exec bridge: actor, command, cwd, stdout, stderr, exit code, duration; grading events |
| `transcript.jsonl` | the agent's side: model messages and tool calls, or the CLI's output |
| `container-logs/commands.log` | one start and one end line for each top-level command a shell ran in the sandbox, and for each line typed into a long-lived interactive bash: time, folder, command, exit code. Console mode turns these into the trace's `exec` events |
| `console.cast`, `console.json` | console mode: the agent's terminal as an asciicast v3 recording, and when it started and its size. `hypercube console <run_dir>` writes a reenacted one for a run that had no terminal |
| `container-logs/audit.log` | every bash command the agent ran inside the sandbox, from a DEBUG-trap hook, subshells included. In console mode only with `--audit-scripts` |
| `network.jsonl` | proxy decisions (allowed, blocked), proxy mode only |
| `snapshots/`, `fs_diff.json` | before and after: file hashes, small file contents, processes, listening ports, and the diff |
| `grades.json`, `manifest.json` | per-check scores and details. Task, agent, limits, images, usage, timings, `oom_killed`, `sandbox_rev` and, for console runs, `observe` and `kit` (below) |
| `shots/`, `shots/shots.json` | screenshots taken at grading time for rooms with a UI (`calc-web`, `talent-mode`, `sys-dashboard`), for the report's gallery. Never scored |
| `resources.jsonl` | samples every 3 s while the agent works: sandbox and sidecar CPU, memory, pids, network and disk I/O, and the CPU and memory of the agent's process tree on your machine |
| `host-traces/` | hatch agents: what the agent's CLI kept on your machine for this attempt, moved here when it ends (below) |
| `metrics.json` | [the metrics](#the-metrics), worked out from the files above |

A few fields in `manifest.json`:

- `usage` is the agent's own token count. If it reported none, it is the sum over `model.jsonl` (a run with
  `--model-log`), marked `"from": "model_log"`.
- `sandbox_rev` is the revision of the room's limits the run used. A manifest without it is revision 1, from
  before swap was capped.
- `observe` is how the room watched a console agent: a tier, a version that changes whenever the watching
  changes, and `hook` (`light`, `deep` or `none`).
- `kit` is the harness identified by its content. See [diagnostics](diagnostics.md).

**Screenshots of web pages.** A room that does not list its own shots is photographed too when the agent leaves a
new web page listening at the end (up to three, marked `auto`). Nothing is drawn or imagined.

**Host traces.** Claude Code (and pi's Claude bridge, which drives it) writes a transcript of each session to
`~/.claude/projects/<working folder>/`, and the bridge keeps session files in
`~/.pi/agent/claude-bridge/sessions/`. Only this attempt's own are moved, so its data lives in the run folder
alone.

Some runs hold more, such as `model.jsonl` with `--model-log` or `checkpoints/` with `--checkpoints`: see
[diagnostics](diagnostics.md). The control room adds its own files under `runs/`, listed in
[files it adds](control-room.md#files-the-control-room-adds-to-runs).

## The metrics

Every run gets a `metrics.json`, computed from the run folder alone, so old runs can be recomputed
(`--recompute`) when the metrics improve.

| group | what it measures |
|---|---|
| outcome | pass, score, per-check scores, which required checks failed, where the points went, checks that passed only on a retry (flaky), and the failure class |
| time | agent time against the budget; time to first action, first and last edit, first test and first passing test; time inside commands versus between them (the model working); gaps over 30 s (long generations or stalls); the longest command |
| actions | commands, reads and writes; commands by kind (explore, edit, run, test, install, build, vcs, service, network); failure rate, timeouts, commands repeated back to back and the longest such run, failure streaks, recoveries, edits hidden inside mixed commands, test runs and passes, output volume |
| model | requests; input, output and cache tokens; cache hit rate; cost; latency p50 and p95; tool calls by name and tool errors |
| changes | files added, changed and deleted (build output, caches and `.git` counted apart as generated); lines added and removed; files rewritten more than once; processes and ports left behind; commands run inside scripts the agent wrote |
| resources | sandbox CPU average and peak, peak memory and pids, network and disk I/O; the agent process on your machine: CPU seconds, peak memory, process count |
| network | requests allowed and blocked, by host (rooms with a proxy) |
| efficiency | score per minute, per action, and per 1k tokens both with and without cache reads (cache reads dominate long loops); fresh tokens per action; cost per point |

Two notes:

- A test run passes or fails by the runner's own summary, so a piped `pytest | tail` that hides failures does not
  count as a pass.
- The model figures come from the built-in adapter, or are parsed from a CLI agent's own JSON output (Claude
  Code `stream-json`, pi `--mode json` and similar).

The harness diagnostics add more, such as commands by tag and time in model calls: see
[diagnostics](diagnostics.md).

## HTML reports

To put results on one interactive page:

```bash
hypercube report --html report.html --label pi-haiku --baselines
```

It holds per-task results, the agents side by side, and a drill-down for every run with its grader checks and a
replay of its commands.

| flag | meaning |
|---|---|
| `--label L` | the subject. Default: the label with the most tasks. Every other label appears beside it |
| `--versus a,b` | compare only against these labels (`''` for none) |
| `--baselines` | add the reference solution and the do-nothing agent |
| `--title TEXT` | the page's title |
| `--no-redact` | do not mask email addresses and `HC_REDACT` strings |

The page is a general report template: see [the report template](report-template.md). This is a different page
from the [Warden's report](#the-wardens-report).

A run that recorded [diagnostics](diagnostics.md) gets more in its drill-down:

- the command budget as a ledger (the agent's own commands solid, the harness's tagged bookkeeping hatched,
  refused commands past a wall);
- the most repeated commands;
- phase bands on the clock and dividers in the replay;
- model calls by tag, and model time against command time;
- each failed check's rule, expected and actual values, and the last command that touched its files;
- with a `timeline.json`, a trap record of every check across the checkpoints.

Tasks run more than once add a "How sure is it" section (pass rates, per-check pass rates, spread of minutes,
model calls and commands), and the comparison gains a per-check signal-or-noise table. Runs without these records
render as before.

## What reports hide

`hypercube report --html` masks email addresses (an agent may commit with its operator's real address) and any
strings listed in `HC_REDACT` (comma-separated). `--no-redact` turns that off.

A room whose sandbox holds someone's own code sets this in its `task.yaml` (`talent-mode` does):

```yaml
report:
  private_output: true
```

The report then shows only the kind, timing and exit code of its actions, never the commands or what they
printed.

The control room applies the same masking to everything it sends, and the Warden reads only masked data. The
private-room rule is about what gets published: the live view and run pages show commands in full on your own
machine.

> [!WARNING]
> Masking covers email addresses and the strings you list. Check a report for personal data before you send it
> anywhere.

## Costs

Costs come from the agent when it reports them. Otherwise set `HC_PRICES`: a JSON object, or a path to a file
holding one, that maps part of a model name to `[input, output, cache read, cache write]` in dollars per million
tokens.

```bash
export HC_PRICES='{"my-model": [1.0, 5.0, 0.1, 1.25]}'   # made-up prices
hypercube report --by agent --recompute                  # recompute so existing runs pick up the prices
```

## Next
- [Campaigns and experiments](campaigns.md): run a series that compares cleanly.
- [Diagnostics](diagnostics.md): find out when and why a check passed or broke.
- [Concepts](concepts.md): scoring and failure classes in full.
- [The control room](control-room.md): every page and the HTTP API.

---

← [Campaigns and experiments](campaigns.md) · [All the docs](README.md) · [The control room](control-room.md) →
