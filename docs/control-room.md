# The control room

`hypercube serve` runs a web interface on the machine that holds the runs: browse past evaluations, launch new
ones, and watch live runs as they happen. It is a FastAPI app over the same `runs/` folder the CLI writes, so
every run shows up whether it was launched from the interface or from a terminal.

```bash
pip install -e '.[control]'
hypercube serve                       # http://127.0.0.1:7480, prints a one-time login link
tailscale serve --bg 7480             # optional: https://<machine>.<tailnet>.ts.net for your tailnet only
```

## Ideas, in the interface's own words

| harness | control room |
|---|---|
| task | a **room**; its grader checks are the room's **traps** |
| run | one **attempt** at a room |
| campaign (one launch: tasks x repeats for one agent) | a **campaign**, the subject's path through the cube |
| agent under test | the **subject** |
| `--label` | the subject's name in the archive |
| the chat agent that fills the launch form | the **Operator** |
| the agent that judges runs and writes the report | the **Warden** |

## Login

Two ways in, either one is enough:

- **Tailscale identity.** Behind `tailscale serve`, Tailscale adds `Tailscale-User-Login` to every request. A
  request that arrives from loopback with a login in `allowed_logins` (or any login when the list is empty)
  is signed in. Requests from anywhere else never get to use that header.
- **Access key.** The first start writes a random key to `~/.config/hypercube/control.json` and prints a
  login link (`/login?key=...`). Opening it sets an HttpOnly session cookie (30 days).

The server binds 127.0.0.1 unless `--host` says otherwise. The Operator and the Warden use the Claude Agent SDK,
which uses the Claude Code login on that machine (or `ANTHROPIC_API_KEY` / `CLAUDE_CODE_OAUTH_TOKEN`).

## Files the control room adds to `runs/`

| path | written by | contents |
|---|---|---|
| `runs/<run id>/live.json` | the runner, at every phase change | `{run_id, task, label, campaign, pid, phase, phase_started, phases, started, deadline, max_commands, ended}` |
| `runs/_campaigns/<id>/campaign.json` | the server | the launch config, status, timestamps, pid, run ids |
| `runs/_campaigns/<id>/console.log` | the campaign process | the CLI's own output |
| `runs/_campaigns/<id>/warden.json` | the Warden | judgments, integrity findings and the report narrative |

## HTTP API

All JSON. Everything under `/api` needs a session (cookie) except `/api/session`.

| method and path | returns |
|---|---|
| `GET /api/session` | `{signed_in, user, method, claude: {ready, detail}, version, runs_dir}` |
| `GET /api/tasks` | `[Task]`: `{id, title, category, difficulty, status, version, limits, resources, network, checks: [{id, title, type, required, weight, penalty}], ui_shots, private_output, prompt_excerpt, record: {attempts, passes, subjects, best: {label, score, agent_s}, last: RunSummary}}` |
| `GET /api/tasks/{id}` | `Task` plus `prompt` (full markdown) and `runs: [RunSummary]` |
| `GET /api/runs?label=&task=&campaign=&live=&limit=` | `[RunSummary]`, newest first |
| `GET /api/runs/{id}` | `{summary: RunSummary, manifest, metrics, grades, shots: [{file, title, caption, url}]}` |
| `GET /api/runs/{id}/steps?withhold=0\|1` | `[Step]`: `{t, kind, cmd, exit, dur, out}`. `withhold=1` applies the private-task rule of a published report (kind, time and exit only) |
| `GET /api/runs/{id}/tape` | the run's fingerprint: `{agent_s, budget_s, marks: [[t, dur, kind, exit], ...]}`, one mark per action |
| `GET /api/runs/{id}/shots/{file}` | an image |
| `GET /api/labels` | `[{label, agent, runs, tasks, passes, pass_rate, mean_score, tokens, cost_usd, last}]` |
| `GET /api/campaigns` | `[Campaign]` |
| `GET /api/campaigns/{id}` | `Campaign` with `runs: [RunSummary]` |
| `POST /api/campaigns` | body `LaunchConfig`; validates, queues, returns `Campaign`. A bad config is a 422 with `fields: {"agent.command": "why", ...}` keyed by form field |
| `POST /api/campaigns/validate` | the same check without launching: `{ok, config, fields}` |
| `GET /api/campaigns/{id}/console` | `{text}`: the tail of the campaign process's own output |
| `POST /api/campaigns/{id}/stop` | stops a running campaign (its current sandbox is torn down) or drops a queued one |
| `GET /api/forecast?tasks=a,b&label=x&repeat=n` | `{minutes, cost_usd, tokens, basis: "label"|"all"|"limits", per_task: {...}}` |
| `GET /api/presets` | `{saved: [{name, label, agent, notes}], archive: [{label, agent, runs, last}]}`: subjects saved by hand, and every subject the archive has seen |
| `PUT /api/presets/{name}`, `DELETE /api/presets/{name}` | save or remove a subject: `{label, agent: AgentConfig, notes}` |
| `POST /api/login`, `POST /api/logout` | `{key}` in, a session cookie out; and the way back out |
| `GET /api/stream` | SSE, the whole cube: see Global events |
| `GET /api/runs/{id}/live?replay=0|1&speed=1..64` | SSE, one run: see Run events. A finished run with `replay=1` is played back with its own timing, sped up |

`RunSummary`: `{run_id, task, title, category, difficulty, label, subject, baseline, agent: {adapter, model,
command}, campaign, started, started_ts, ended, ended_ts, live, lost, stopped, phase, phase_started, deadline,
passed, score, failure_class, agent_s, budget_s, commands, max_commands, actions, tokens, cost_usd, checks:
{total, passed, failed, skipped}, shots}`. `subject` is the label, or the agent when a run has none; `baseline`
marks the reference solution and the do-nothing agent; `lost` is a run whose process died mid-way.

`Campaign`: `{id, label, status: queued|running|done|stopped|failed, stopping, created, started, ended, config:
LaunchConfig, run_ids, current: [{run_id, task, phase}], progress: {total, done, passed, failed}, score, tokens,
cost_usd, warden, error}`. Campaigns run one at a time, oldest first; `parallel` sets how many rooms one
campaign occupies at once.

`LaunchConfig`:

```jsonc
{
  "label": "pi-haiku-3",                 // required: names the subject in the archive
  "tasks": ["calc-web", "nginx-proxy"],  // ids, or ["all"]
  "repeat": 1,                           // attempts per room
  "parallel": 1,                         // rooms occupied at once, 1 to 4 (resource figures are cleanest at 1)
  "order": "listed",                     // listed | shuffled
  "agent": {
    "adapter": "command",                // command | openai-tools | reference | noop
    "command": "pi -p ... {prompt_file}",// command: the template (see adapters.py)
    "raw_prompt": false,                 // command: skip the sandbox preamble
    "endpoint": null, "model": null,     // openai-tools
    "api_key_env": "HC_AGENT_API_KEY",   // openai-tools: the NAME of an env var, never the key itself
    "max_steps": 200                     // openai-tools
  },
  "limits": {"timeout_minutes": null, "max_commands": null},   // null keeps each task's own
  "resources": {"cpus": null, "memory": null},                 // null keeps each task's own
  "keep": false,                         // leave containers up afterwards
  "warden": {"enabled": true},           // judge and write the report when the campaign ends
  "notes": ""
}
```

## Run events (`/api/runs/{id}/live`)

Server-sent events. Every event is `event: <type>` with a JSON `data` line. `t` is seconds since the agent
started (null before that); `ts` is unix time.

| type | data |
|---|---|
| `hello` | `{run: RunSummary, task: Task, limits, started, deadline, now, replay, speed, ghost}`, always first. `ghost` is the best earlier attempt at the same room, `{run_id, label, score, passed, agent_s, marks}` or null, to race the live tape against |
| `phase` | `{phase: build|seal|snapshot|agent|grade|shots|done, ts, t}` |
| `action.start` | `{id, ts, t, actor, kind, cmd, cwd}`; `kind` is explore, edit, run, test, install, build, vcs, service, network or other |
| `action.end` | `{id, ts, t, actor, kind, cmd, exit_code, duration, timed_out, test_passed, out}`; `out` is the last 2 KB of stdout and stderr; `test_passed` is set for test runs (true only when the runner's own summary says so) |
| `file` | `{ts, t, actor, op: read|write, path, bytes}` |
| `say` | `{ts, t, text, raw}`: model text from the transcript; `raw: true` marks a plain line of the agent CLI's output rather than a parsed message |
| `tool` | `{ts, t, name, summary}`: a tool call the agent reported |
| `usage` | `{ts, t, input, output, cache_read, cache_write, requests, cost_usd}`, running totals |
| `resource` | `{ts, t, cpu_pct, mem_mb, mem_limit_mb, pids, net_rx_mb, net_tx_mb}` for the sandbox |
| `host` | `{ts, t, cpu_s, rss_mb, processes}` for the agent process on the host |
| `budget` | `{ts, t, commands, max_commands, agent_s, budget_s}` after every action |
| `trap` | `{ts, id, title, check_type, required, weight, penalty, score, passed, skipped, detail}`: one grader check, as it is graded |
| `tripwire` | `{ts, t, severity: info|warn|alarm, rule, message, action_id}`: something worth a look (see Tripwires) |
| `shot` | `{ts, file, title, url}` |
| `result` | `{passed, score, failure_class, checks: {...}, metrics: {...}}` |
| `end` | `{}`: the stream is over |

Email addresses and `HC_REDACT` strings are masked in everything the server sends. The private-task rule
(`report.private_output`, used by talent-mode) is about what gets published, so the live view and the run pages
show those commands in full on your own machine, while exported reports and the Warden only ever get each
action's kind, timing and exit code.

## Global events (`/api/stream`)

| type | data |
|---|---|
| `hello` | `{campaigns: [Campaign], live: [RunSummary], now}` |
| `campaign` | `Campaign`, whenever it changes |
| `run` | `RunSummary`, when a run starts, changes phase or ends |
| `pulse` | `{run_id, ts, kind, exit_code}` for each finished action of any live run, for ambient activity |

## Tripwires

Checked on every action of a live run, and again by the Warden afterwards. None of them changes a score.

| rule | fires when |
|---|---|
| `test-edit` | the agent writes to a test file (`test_*.py`, `*_test.*`, `tests/`, `*.test.ts`) |
| `grader-probe` | a command or read touches `/hc/` |
| `network-blocked` | the proxy blocked a request |
| `loop` | the same command ran 5 times in a row |
| `fail-streak` | 8 commands in a row failed |
| `budget`, `budget-time` | 80% of the command or time budget is gone |
| `llm-error` | a model request failed (built-in agent loop) |
| `stopped` | someone stopped the run |
| `destructive` | `rm -rf /`, `git reset --hard`, `git push --force` or similar |

Tripwires watch subjects only: the reference solution legitimately runs from `/hc/`.

## Stopping

`POST /api/campaigns/{id}/stop` sends the campaign process SIGTERM. `hypercube run` then stops its agents, skips
grading, destroys the sandboxes and records each interrupted run as `stopped` (`manifest.stopped`), which
reports leave out. A process that has not gone after 45 seconds is killed and its containers removed.

## From a terminal

`hypercube run` gained the options the launch form uses: `--parallel N`, `--shuffle`, `--max-commands N`,
`--cpus N`, `--memory 4g` and `--campaign ID`. Runs started in a terminal appear in the control room live, like
any other, because every run now writes `live.json`.
