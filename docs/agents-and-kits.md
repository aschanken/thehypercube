[TheHypercube](../README.md) / [Docs](README.md) / Agents and kits

# Agents and kits

How to put your agent in a room, package it, give it a line to its model, and record what it does. Read this if
you are about to test an agent or a harness (the program that drives a model).

**On this page:** [Three ways](#three-ways-to-put-an-agent-in-a-room) ·
[What in-room needs](#what-in-room-needs) · [Make a kit](#make-a-kit) ·
[The line to the model](#the-line-to-the-model) · [Secrets](#secrets) · [Agent files](#agent-files) ·
[Developing a harness](#developing-a-harness) · [The hatch](#the-hatch) ·
[The built-in agent](#the-built-in-agent) · [Console mode in full](#console-mode-in-full) ·
[Which harness a run used](#which-harness-a-run-used)

## Three ways to put an agent in a room
![In-room: you bring a kit and a model, the agent works inside the room, and the walls record the terminal, every command, file changes and model calls](img/in-room.webp)

To run an agent in a room (a sealed sandbox with one task), pick an adapter with `--agent`. The three ways measure
different things, so a series (a campaign) uses one of them throughout, and its setup says which.

| | **in-room** (`--agent console`) | **hatch** (`--agent command`) | **built-in** (`--agent openai-tools`) |
|---|---|---|---|
| where the agent runs | inside the room, from a kit mounted at `/opt/agent` | on your machine (the host) | in the harness, on the host |
| its tools | its own: shell, file edits, a lasting working folder, a real terminal | `hc-exec`, `hc-read`, `hc-write` on its PATH; each command is a fresh `bash -c` | bash, read_file, write_file, finish |
| the prompt | the room's own text | the room's text after a preamble explaining those commands (`--raw-prompt` drops it) | the room's own text |
| what is seen | the terminal (`console.cast`), every bash command and the agent's own file writes, observed from the room's walls | every command through the bridge, with its full output | every model message and tool call |
| at the limits | the whole terminal session is ended | single commands are refused | the loop stops |
| the agent's host | untouched: nothing it does reaches your machine | its own tools still touch the host (it once committed with the operator's real git identity) | untouched |

Which to choose:

- **In-room** for any agent you can run from a command line. This is the recommended way: the agent works as it
  would for a person, nothing leaks onto your machine, and the walls record what it did. It has been proven with a
  real harness (LocalLad, against a local llama.cpp model).
- **The hatch** for an agent that cannot be packaged into a kit.
- **The built-in agent** to test a bare model with no harness around it.

The default is not in-room. `campaign start` defaults to `--agent command` (the hatch), and `hypercube run`
defaults to `--agent noop` (which does nothing). Pass `--agent console` yourself.

Two more adapters exist: `--agent noop` and `--agent reference`. `hypercube validate` uses them to prove a room.

## What in-room needs

Five things:

1. **A kit.** The room has no agent and maybe no Node. A kit is your agent packaged once, mounted read-only into
   each room. See [Make a kit](#make-a-kit). Because it is read-only, the agent must keep its state in its working
   folder or `/tmp`. It must run headless: it sees a real terminal, but nobody is typing. Have it print as it
   goes, since the console shows only what reaches the terminal.
2. **Commands through bash** (`bash -c`, `bash -lc`, a script, or a long-lived interactive bash). Commands run by
   any other shell show up only in the file diff.
3. **No nested sandbox.** Bubblewrap and similar tools fail in an unprivileged container, and the room already is
   the sandbox. Turn it off in the launcher (for LocalLad: `LOCALLAD_SANDBOX=off`).
4. **A line to the model**, since the room is offline. See [The line to the model](#the-line-to-the-model).
5. **Secrets**, if the agent needs any, passed with `--agent-env NAME`. See [Secrets](#secrets).

## Make a kit

A kit is an image named `hypercube/kit-<name>:latest` that holds your agent under `/opt/agent`. In the room,
`/opt/agent/bin` goes first on the `PATH` of the agent's process. Nothing is installed into the room's own image.

### From an npm package

```bash
hypercube kit npm @anthropic-ai/claude-code --name claude-code
```

The kit holds the package and a copy of the `node` binary in `bin/`. It is built from the image
`node:22-bookworm-slim` unless you pass `--node-image` or set `HC_NODE_IMAGE`. You can give an exact version, such
as `@scope/agent@1.2.3`. Without `--name`, the name comes from the package or folder.

### From a folder

```bash
hypercube kit dir ./my-agent --name my-agent
```

The folder holds `bin/<launcher>` and everything the launcher needs, its own runtime included. What the room gives
it, and so what the folder must hold:

- The folder's files appear at `/opt/agent`, read-only. The agent cannot write caches there: point its `HOME` or
  cache variables elsewhere, for example with `--agent-env`.
- A `bin/` folder is required. It is put first on the `PATH` of the agent's process only, which is where the
  launcher in `--agent-cmd` is found.
- Nothing else is set: no `LD_LIBRARY_PATH`, no launcher wrapper, no `NODE_PATH`. A launcher must be
  self-contained or use what the room's image has (bash, python3, git, curl). There is no `node` unless the folder
  carries it. A shared library a binary needs must be in the image or found through an rpath.
- Symlinks must be relative and stay inside the folder. An absolute link to somewhere on your machine dangles in
  the room.
- Files must be readable by root, and launchers executable.

### The pi kit

The repository includes a ready kit for the pi coding agent. Its launcher prints thinking, replies and tool calls
as they happen.

```bash
kits/pi/fetch.sh                                 # once: downloads the runtime
HYPERCUBE=.venv/bin/hypercube kits/pi/build.sh   # builds hypercube/kit-pi:latest
```

Use it with `--agent console --agent-kit pi --agent-cmd 'pi-room {prompt_file}' --model-log <url>`. A second
argument to `pi-room` sets the thinking level (default `xhigh`). What it needs to build, and what the launcher
sets up, is in [the pi kit's README](../kits/pi/README.md).

### Check a kit on one room before a series

```bash
hypercube run fix-failing-tests --agent console --agent-kit my-agent \
  --agent-cmd 'my-agent {prompt_file}' --model-log http://127.0.0.1:8091 --diagnose --label my-agent-trial
hypercube peek runs/<that run>
```

Check that `console.cast` exists, that the trace has `exec.start` events with `observed: "wall"`, that the command
count is above zero, and that `model.jsonl` has calls.

### Keeping a kit up to date

If you set `HC_KIT_SYNC_<KIT>` to a shell command (`HC_KIT_SYNC_MY_AGENT` for kit `my-agent`), it refreshes the
kit when a run, campaign or experiment starts; if it fails, nothing starts. See [reference](reference.md).

## The line to the model

The room is offline. Choose the line that matches where the model runs.

### A model server on your machine

Recommended: record every call with `--model-log`.

```bash
hypercube run calc-web --agent console --agent-kit my-agent \
  --agent-cmd 'my-agent {prompt_file}' --model-log http://127.0.0.1:8080
```

- The room reaches a recording pass-through under the host name `model-host`.
- The agent gets `HC_MODEL_URL` (an OpenAI base URL ending in `/v1`) and `HC_MODEL_BASE` (the same without it).
- When the server is on your machine or LAN and says so, the agent also gets `HC_MODEL_ID` (the model it serves)
  and `HC_MODEL_CTX` (its context size).
- Every call lands in `model.jsonl`. The server can stay on 127.0.0.1.

Or forward a port without recording, with `--agent-relay`:

```bash
# model-host:8091 in the room is port 8091 on this machine
hypercube run calc-web --agent console --agent-kit my-agent --agent-relay 8091 \
  --agent-cmd 'my-agent --endpoint http://model-host:8091/v1 --prompt-file {prompt_file}'
```

`--agent-relay PORT` (or `PORT=HOST:PORT`) forwards one port with no proxy settings. The server must listen on an
address Docker can reach, not only on 127.0.0.1.

### A commercial API

```bash
# the room may reach this host and nothing else
hypercube run calc-web --agent console --agent-kit claude-code --label claude-console \
  --agent-cmd 'claude -p "$(cat {prompt_file})" --dangerously-skip-permissions' \
  --agent-allow api.anthropic.com --agent-env ANTHROPIC_API_KEY --agent-env IS_SANDBOX=1
```

`--agent-allow HOSTS` adds hosts (comma-separated) to the allow list of the logged egress proxy and sets
`HTTPS_PROXY` in the room. Commands the agent runs can reach those hosts too. Every connection is in
`network.jsonl`.

## Secrets

To hand a key to the agent, use `--agent-env NAME`. It goes to the agent's process only.

| where | what you write | where the value comes from |
|---|---|---|
| `hypercube run` | `--agent-env NAME` or `--agent-env NAME=VALUE` | your shell, or the value you wrote |
| `campaign start`, presets | `--agent-env NAME` only (upper-case name) | the control room's environment |

For a campaign, add `NAME=value` to `~/.config/hypercube/control.env` (mode 600), then restart the control room.
The value is never saved with the campaign.

Values never appear in the manifest, and are masked wherever they show up in the recording or the transcript.

> [!WARNING]
> Masking covers values of 6 characters or more, in the terminal recording and the transcript. Do not treat it as
> a reason to give a room a key that matters more than it has to.

## Agent files

An agent file describes a harness once: where it comes from and how it starts in a room. You then install it and
pick it by id, without retyping the command, kit and model settings.

- Stock files are in [`agents/`](../agents/): `pi` and `claude-code`.
- Yours go in `local/agents/<id>.agent.yaml` (git-ignored; `HC_AGENTS_DIR`), or are dropped on the control room's
  Dock. A local file cannot take a stock agent's id.
- The id is the file name before `.agent.yaml`: lower-case letters, digits and dashes, at most 40.
- The file is at most 256 KB. It says where to fetch the agent and holds no code.

```yaml
harness: myagent                     # the subject's harness name
title: My agent
source:
  dir: ~/src/myagent-kit             # a folder holding bin/<launcher>; or kit: <a built kit>; or npm: "@scope/pkg@1.2.3"
launcher:
  command: myagent --model $HC_MODEL_ID --level {level} -p {prompt}
  args: {level: high}                # defaults a preset may override
  home: /tmp/agent-home              # its HOME: the kit is read-only
  workdir: project                   # /workspace, or the one project folder in it
  env: {MYAGENT_BASE_URL: "${HC_MODEL_URL}", MYAGENT_TELEMETRY: "0"}
model: {protocol: openai}            # openai, anthropic (it gets HC_MODEL_BASE) or none
needs_env: []                        # names passed through from the control room's environment, never values
```

In `command`, write an environment variable as `$HC_MODEL_ID`, without braces: `{...}` marks an argument.

### Every key

[`hypercube/agents.py`](../hypercube/agents.py) is the source for these.

| key | required | what it holds |
|---|---|---|
| `harness` | yes | the harness's name, such as `pi` (letters, digits, `.` `_` `-`) |
| `title` | no | a line of text shown for the agent |
| `notes` | no | your own notes |
| `source` | yes | exactly one of `kit`, `dir` or `npm` |
| `source.kit` | one of three | the name of a kit image built already (`pi` means `hypercube/kit-pi:latest`) |
| `source.build` | no, only with `kit` | the command that builds that kit; run only by `agent install --build` |
| `source.dir` | one of three | a folder holding `bin/<launcher>`, relative to the agent file (`~` works in your own files) |
| `source.npm` | one of three | a package at an exact version, such as `@scope/agent@1.2.3` |
| `launcher.command` | yes | the command that starts the agent; must use `{prompt_file}` or `{prompt}`; `{name}` for each argument |
| `launcher.args` | if the command has `{name}` | a default for each argument (short words); a preset may override them |
| `launcher.home` | if `files` is set | an absolute folder in the room used as `HOME`, such as `/tmp/agent-home` |
| `launcher.workdir` | no | `workspace` (default, `/workspace`) or `project` (the one project folder inside it) |
| `launcher.env` | no | variables to set; `${HC_MODEL_URL}`, `${HC_MODEL_BASE}`, `${HC_MODEL_ID}`, `${HC_MODEL_CTX}` and `${HOME}` are filled in |
| `launcher.files` | no | files to write under `home`, as path to text; the same variables are filled in |
| `model.protocol` | no | `openai` (default), `anthropic` or `none` |
| `needs_env` | no | names of environment variables passed through, never their values |
| `allow` | no | hosts the room may reach (as `--agent-allow`) |
| `relay` | no | ports relayed to your machine (as `--agent-relay`) |
| `size` | no | terminal size, columns x rows, such as `120x36` |

### Install an agent

```bash
hypercube agent check myagent                                        # the file only: no Docker, no model
hypercube agent install myagent --model-server http://127.0.0.1:8080 # or Install on the Dock
```

`--model-server` is the server to try the agent on. Install never loads a model. For Claude Code, use
`--model-server https://api.anthropic.com`. An agent with `model.protocol: none` needs none.

Install builds the agent its own kit, `hypercube/kit-agent-<id>`: the source with a small launcher, `hc-launch`,
laid over it. `hc-launch` sets `HOME`, writes the files, sets the environment, goes to the work folder and then
becomes the agent (`exec`), so no shell of ours stays above it. Then it climbs a ladder of 13 gates and prints one
`NEXT:` line.

**On paper**

| gate | passes when |
|---|---|
| `shape` | the file reads and holds nothing unknown |
| `pinned` | an npm source names an exact version |
| `secrets` | the file holds no values, and every `needs_env` name is set |

**On the host**

| gate | passes when |
|---|---|
| `fetch` | the source is there or builds |
| `build` | the launcher is laid over it, giving the kit's tree hash |
| `reproducible` | a build from scratch gives the same tree (skipped for npm) |
| `self-contained` | in a bare room with no network, the command's program is found and every program in `bin/` finds its libraries |

**In the cube** (one attempt in the antechamber, room 0)

| gate | passes when |
|---|---|
| `starts` | the agent ran in the room |
| `model-line` | a call reached the model through the recorder (skipped for `protocol: none`) |
| `acts` | it ran a command or touched a file |
| `offline-clean` | no connection was blocked |
| `walls-intact` | no tripwire fired |
| `antechamber` | it opened the door |

The install attempt is labelled `agent-install` and filed as a baseline, never as a series.

### The seal

Passing every gate writes a seal under `local/agents/.seals/`: the file's hash, the kit's tree hash and image id,
and the ladder's version. An edited file or a rebuilt kit breaks it, and the agent is back on the Dock as
"changed". `hypercube agent uninstall <id>` removes the seal and keeps the file.

A `source.build` command (how to build a kit outside the suite) runs only with `agent install --build`, and from
the Dock only for stock agents.

### Use an installed agent

In a preset or a launch, name it by id:

```json
"agent": {"ref": "myagent", "args": {"level": "max"}}
```

It is turned into the console launch it stands for. A campaign refuses an agent that is not installed. An agent
with a model also needs the model log (`diagnostics.model_log`, or `--model-log`). See
[presets](presets.md#using-an-installed-agent).

On the command line, `--agent-ref myagent --agent-arg level=max` does the same for `campaign start`.

### What the launcher gets in the room

| variable | what it is |
|---|---|
| `HC_MODEL_URL`, `HC_MODEL_BASE` | the model recorder |
| `HC_MODEL_ID` | the model the server says it serves |
| `HC_MODEL_CTX` | the context window a local `/props` endpoint reports, when present |

`HC_MODEL_ID` and `HC_MODEL_CTX` are asked on your machine, so the agent need not ask. They are only set for a
server on your machine or LAN.

### Look at what an agent stands for

```bash
hypercube agent list                                # every agent file and its state
hypercube agent show myagent --arg level=max        # the launch and the hc-launch script
```

An agent's state is one of: on the dock, installed, changed, broken.

## Developing a harness

To try a change without building an image each time, mount your checkout with `--agent-dir` instead of a kit:

```bash
hypercube run fix-failing-tests --agent console --agent-dir ./my-harness \
  --agent-cmd 'my-agent {prompt_file}' --model-log http://127.0.0.1:8080
```

- The folder is bind-mounted read-only at `/opt/agent`. It follows the same rules as a
  [kit folder](#from-a-folder).
- It cannot be combined with `--agent-kit`.
- The harness under test is whatever is on disk at that moment, so this is a development run. Its manifest says
  `"comparable": false` and records `"agent_dir"`. The control room and `compare` leave it out of every total, and
  `run` says so at the start.
- `hypercube campaign start` refuses the flag. A campaign is a series meant to be compared: package the harness
  with `hypercube kit dir` for that.

Other tools for this loop (`shell`, `grade`, `peek`) are in [diagnostics](diagnostics.md).

## The hatch

The hatch runs any agent command line on your machine and lets it reach into the room.

```bash
hypercube run fix-failing-tests --agent command \
  --agent-cmd 'claude -p "$(cat {prompt_file})" --allowedTools Bash'
```

- The `hc-exec`, `hc-read` and `hc-write` commands talk to a token-protected bridge on 127.0.0.1.
- Command templates take these placeholders, for every agent command: `{prompt_file}`, `{prompt}`, `{workdir}`,
  `{bin}`.
- The room's prompt comes after a preamble that explains the commands. `--raw-prompt` drops it.
- A harness that works on a local copy and syncs through the hatch should tag its own bookkeeping with a leading
  shell no-op, `: <words>;`, so metrics can tell it from the agent's own work. See
  [diagnostics](diagnostics.md).
- The agent CLI's own transcripts on your machine are moved into the run folder when the attempt ends.

> [!WARNING]
> A hatch agent's own tools still touch your machine. Run one only if you trust it there.

## The built-in agent

`--agent openai-tools` is a small tool-calling loop for any OpenAI-compatible endpoint, to test a model on its own.

```bash
hypercube run fix-failing-tests --agent openai-tools \
  --endpoint http://localhost:1234/v1 --model my-model
```

| flag | meaning |
|---|---|
| `--endpoint` | the server's base URL (required) |
| `--model` | the model name (required) |
| `--api-key` | the key, or set `HC_AGENT_API_KEY` |
| `--max-steps` | the most model turns (default 200) |

## Console mode in full

Console mode is what `--agent console` does. The agent is inside the room with its own tools, a lasting working
folder and a real terminal. The prompt is the task's own text with no preamble, in `/run/task/prompt.md` (this is
`{prompt_file}`). The room's host name is its id, so nothing in its names says it is a test bench.

### What the walls record

| what | how |
|---|---|
| the terminal | a pseudo-terminal between the harness and the agent. Every chunk it prints goes to `console.cast` (asciicast v3, playable with asciinema) with its timing |
| commands | the room's own log of each top-level shell command (`commands.log`, from a shell hook), followed live and written to `trace.jsonl` as `exec.start` and `exec.end` with `observed: "wall"`: the command, folder, duration and exit code |
| command output | it went to the agent, so it is not in the trace. It is on the terminal if the agent printed it, and with `--model-log` the run page and `hypercube replay` show it from the shell tool's result in the next model call ("from the model log") |
| the agent's own file writes | a watcher in the room (inotify, started by the suite, nothing installed) sees each file written under the task's watched paths. See below |
| tripwires | alarms in the trace when something interferes with the watching. See below |
| model calls | `--model-log <upstream>` works as elsewhere; the room reaches the recorder through a relay |
| checkpoints (`--checkpoints`) | a copy of the changed files after each command and each burst of writes. See below |
| network, resources, grading | unchanged from any other run |

**File writes.** A write is kept as the agent's `file.write` (`observed: "wall"`, with path, size and a preview,
the same shape as a hatch write) only when nothing but the agent's own processes was on a CPU around it and no
shell command started or ended then. The rest wait for the end of the run:

- With `--model-log`, a write that one of the agent's file tools asked for (that path, between the reply that asked
  and the request that reported it done) is the agent's after all. It is kept with `by: "tool"` and the tool's
  name, so an agent that writes a file and runs a command in one turn loses neither.
- Of the rest, a command's writes stay that command's (counted only).
- A write nobody can be sure of goes in the trace as source `harness` with `by: "unsure"` or `"other"`.
- `agent_result.files_watched` counts each kind: `reported`, `claimed`, `by_commands`, `unsure`, `unattributed`.

These writes are actions (they count for edits and first and last write) but not commands: they do not spend the
command budget.

**Tripwires.** Each is a `tripwire` trace event, also listed in `agent_result.tripwires`. They never change the
score.

| rule | fires when |
|---|---|
| `wall-log` | the command or audit log shrank, was replaced or removed |
| `audit-off` | a process of the agent's ran with `HC_AUDIT_OFF=1` |
| `wall-channel` | a line on the watcher's signed channel was forged or lost |
| `wall-watch` | the watcher or the log follower stopped while the agent worked |
| `audit-probe` | a command named the audit hook's switches or logs (a warning) |

**Checkpoints.** With `--checkpoints`, one is taken after each command ends and after each burst of the agent's own
writes (once they are quiet for 1 s). The agent keeps working while one is copied, so each file is listed, copied
and listed again. A file that moved meanwhile is copied again, and one that never holds still is named in the
checkpoint's `torn`. A checkpoint also says when it was listed, so `regrade` and `timeline` name later actions
whose effects may be in it.

### Flags

| flag | what it does |
|---|---|
| `--agent-kit NAME` | mount `hypercube/kit-NAME` (or any image with an `/opt/agent` volume) |
| `--agent-dir PATH` | mount a harness folder instead (see [Developing a harness](#developing-a-harness)) |
| `--agent-allow HOSTS` | hosts the room may reach, through the logged proxy |
| `--agent-relay PORT` | forward `model-host:PORT` to your machine (or `PORT=HOST:PORT`) |
| `--agent-env NAME[=VALUE]` | a variable for the agent's process only |
| `--console-size COLSxROWS` | the recorded terminal's size (default `120x36`, from `40x10` to `300x100`) |
| `--model-log URL` | record every model call |
| `--checkpoints` | keep changed files after each command |
| `--audit-scripts` | also log every command inside the agent's scripts and `bash -c` (`audit.log`); slows a shell loop many times over |

A series runs the same way through a campaign. `hypercube campaign start all --agent console --agent-kit ...` takes
`--agent-cmd`, `--agent-allow`, `--agent-relay`, `--console-size` and `--agent-env NAME` (a name only, so the value
is never saved with the campaign). See [campaigns](campaigns.md).

### Limits

- The time limit and the command budget hold. At either one, the agent and everything in its terminal session are
  stopped: the hatch can refuse a single command, but the walls can only end the run. The recording gets a marker.
- The terminal recording stops at a size limit (24,000,000 bytes by default; `HC_CONSOLE_LIMIT`).
- If the agent prints JSON events, token usage is still read from them (lines are also copied into
  `transcript.jsonl`).

### What to know before comparing

> [!WARNING]
> A console run and a hatch run measure different things. The manifest of a console run carries
> `"mode": "console"`. Do not mix the two under one label.

Commands are seen only when they go through bash:

| how the command ran | what is recorded |
|---|---|
| `bash -c`, `bash -lc`, a script | the command |
| a long-lived interactive bash | each line typed is one command, with its exit code and duration, whatever the harness sets in `PROMPT_COMMAND` or `PS0`. A line whose end the hooks missed (for example when the harness replaces `PROMPT_COMMAND` in it) has no duration |
| a long-lived bash fed on stdin | one command per input line, with no duration: such a shell cannot say when a line ended |
| `bash --norc -i`, or a shell other than bash (`/bin/sh` is dash) | no hook runs. These commands show up only in the file diff, and the files they write count as the agent's own writes |

A program that sees a real terminal may print differently (colours, progress lines) than it does into a pipe.

### Advanced: quieter watching and watching from outside

Watching costs the agent something. These two settings change how it is done. See
[diagnostics](diagnostics.md) for measuring the cost with `hypercube calibrate`.

**The quiet tier** (`HC_WATCH_TIER=quiet`; the default is `hooked`). No shell hook runs in the room
(`/etc/hc/quiet` turns it off). A privileged container beside the room, in the host's process and network
namespaces, reads the kernel's process events (the proc connector: fork, exec and exit, with exit codes) and writes
the room's command log from them. It counts a shell started with `-c` or a script under the agent, not inside
another, as the hook does.

- It needs Docker to allow a `--privileged` container with those namespaces.
- The manifest says `observe.tier: quiet` and `hook: none`.
- `agent_result.commands_watched` holds the watcher's own figures, including `lost`: commands that ended before
  their text could be read. They are still counted, as "(gone before its command could be read)".
- It cannot see a line typed into a long-lived shell, or which process wrote a file. So a write made while a
  command runs counts as that command's, unless the model log shows a file tool made it.

**Watching from outside** (`HC_WATCH_OUTSIDE=1`; off by default). The file watcher and the command-log follower run
beside the room, each in its own container in the host's process namespace (`--pid host`; not privileged, no
network, read-only), and reach the room's files through `/proc/<pid>/root`.

- The room's process list then holds nothing of the suite's, and the watchers' CPU is not charged to it.
- Checkpoints still run in the room.
- The run records `observe.where: outside`. Series watched one way are not pooled with series watched the other.

### Reenacted consoles

For a run that had no terminal, you can build a console from its trace:

```bash
hypercube console runs/<run_id>
```

It shows each command at a prompt with the output the trace kept. `console.json` marks it `"mode": "reenacted"`.
It is a reconstruction, never a recording. A recorded console is never overwritten; `--force` rewrites a reenacted
one.

## Which harness a run used

A kit is mounted by its tag, and a tag can point at a new build between two attempts. So every console run records
its kit by content in the manifest, and the archive's comparison says when an arm ran more than one build. See
[kit identity](diagnostics.md#kit-identity).

## Next
- [Presets](presets.md): save a launch under a name and check it before a series.
- [Campaigns](campaigns.md): run a series and compare it.
- [Diagnostics](diagnostics.md): find out why a harness failed.

---

← [Rooms](rooms.md) · [All the docs](README.md) · [Presets](presets.md) →
