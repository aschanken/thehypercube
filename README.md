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
hypercube report              # a results table across runs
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

Each task folder holds `task.yaml` (the spec, validated against `hypercube/schema/task.schema.json`),
`prompt.md` (what the agent sees), `env/` (the image), optional `fixtures/` and `services/`, and two
folders the agent never sees: `grader/` and `solution/`. Graders and the reference solution are copied
into the sandbox only after the agent has stopped.

## Running an agent

- `--agent openai-tools`: a built-in tool-calling loop (bash, read_file, write_file, finish) for any
  OpenAI-compatible endpoint: LM Studio, llama.cpp, Ollama, vLLM. Use `--endpoint`, `--model`,
  `--api-key` (or `HC_AGENT_API_KEY`) and `--max-steps`.
- `--agent command --agent-cmd '<template>'`: runs any agent CLI on the host. The agent reaches the
  sandbox through three shims on its PATH, `hc-exec`, `hc-read` and `hc-write`, which talk to a
  token-protected bridge on 127.0.0.1. Template placeholders: `{prompt_file}`, `{prompt}`, `{workdir}`,
  `{bin}`. A sandbox preamble explaining the shims is prepended unless you pass `--raw-prompt`. Example:
  `--agent-cmd 'claude -p "$(cat {prompt_file})" --allowedTools Bash'`.
- `--agent noop` and `--agent reference` are what `validate` uses.

`--repeat N` runs each task N times, `--label` tags runs for the report, `--timeout` overrides a task's
limit in minutes, and `--keep` leaves the containers up for inspection.

## The sandbox

- One `--internal` Docker network per run. Tasks are offline by default; `network.mode: proxy` gives an
  allowlisting proxy as the only way out, and every request is logged.
- Optional service sidecars (a local PyPI index, for example), CPU, memory and pid limits, a time limit
  and a command budget.
- After the agent stops the sandbox is closed to it; the grader may restart the container first to
  check that the work survives a reboot.

## What is logged, per run (`runs/<run_id>/`)

| file | contents |
|---|---|
| `trace.jsonl` | every command through the exec bridge: actor, command, cwd, stdout, stderr, exit code, duration; grading events |
| `transcript.jsonl` | the agent's side: model messages and tool calls, or the CLI's output |
| `container-logs/audit.log` | every bash command the agent ran inside the sandbox, from a DEBUG-trap hook, subshells included |
| `network.jsonl` | proxy decisions (allowed, blocked), proxy mode only |
| `snapshots/`, `fs_diff.json` | before and after: file hashes, small file contents, processes, listening ports, and the diff |
| `grades.json`, `manifest.json` | per-check scores and details; task, agent, limits, images, usage, timings |

Scoring: required checks gate the pass, weighted checks make the score, penalty checks scale it down,
and each task sets a pass threshold.

## Environment variables

| variable | purpose |
|---|---|
| `HC_BASE_IMAGE` | base image (default `ubuntu:24.04`; a mirror such as `mirror.gcr.io/library/ubuntu:24.04` avoids Docker Hub limits) |
| `HC_BUILD_PROXY`, `HC_BUILD_CA` | for builds behind a proxy: the proxy URL and a CA bundle to trust while building |
| `HC_TASKS_DIR`, `HC_RUNS_DIR` | where tasks and runs live (default `tasks/` and `runs/` in the repo) |
| `HC_TRACE_OUTPUT_LIMIT` | bytes of stdout and stderr kept per command in the trace (default 256000) |
| `HC_CHROMIUM_PATH` | an existing Chromium for the browser checks |
| `HC_TALENT_SRC`, `HC_TALENT_REF` | a local Talent clone and the pinned commit for `talent-mode` (default: clone from GitHub) |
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

## Adding a task

Copy a task folder, edit `task.yaml` and `prompt.md`, build the start state in `env/Dockerfile`
(`ARG HC_BASE` / `FROM ${HC_BASE}`), write graders that print a last line of
`{"score": 0..1, "detail": "..."}`, and a `solution/solve.sh`. A task is done when
`hypercube validate <id>` says OK.
