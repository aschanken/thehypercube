[TheHypercube](../README.md) / [Docs](README.md) / Concepts

# Concepts

This page explains how TheHypercube works: its parts, its words, what happens in one attempt, and how the attempt
is judged. Read it before you compare results.

**On this page:** [The idea](#the-idea) · [The three layers](#the-three-layers) · [The words](#the-words) ·
[One attempt, step by step](#one-attempt-step-by-step) ·
[What the sandbox guarantees](#what-the-sandbox-guarantees) · [How an attempt is scored](#how-an-attempt-is-scored) ·
[Failure classes](#failure-classes) · [Attempts that are never scored](#attempts-that-are-never-scored)

## The idea

TheHypercube is an evaluation suite for task-oriented agents and the programs that drive them. Each task is a
**room**: a sealed Docker sandbox with a known broken start state, a prompt, and hidden checks, the room's
**traps**, that decide whether the agent fixed it. Everything the agent does in a room is logged, so you can trace
a result back to the commands, file changes, model calls and network requests that produced it.

## The three layers

| layer | command | what it does |
|---|---|---|
| The rooms and the harness | `hypercube run` | builds a room, puts an agent in it, grades the end state and writes everything to `runs/<run_id>/` |
| Campaigns | `hypercube campaign start` | runs a series of attempts for one agent across many rooms, queued and one at a time, so two series can be compared fairly |
| The control room | `hypercube serve` | a web interface to launch campaigns, watch and replay attempts, compare series and read the Warden's reports |

## The words

| word | meaning |
|---|---|
| **room** (task) | one sealed sandbox with a problem in it: `tasks/<id>/` |
| **trap** (check) | one grader check. Required checks gate the pass, weighted checks make the score, penalty checks scale it down |
| **attempt** (run) | one agent in one room, once. Its whole record is `runs/<run_id>/` |
| **subject** | what is being evaluated, named by three parts: *harness* (the program driving the model, such as `pi`, `claude` or `locallad`), *model* (such as `haiku` or `bonsai-2.5`) and *setup* (anything else that differs, such as `in-room` or `low effort`; usually empty) |
| **campaign** (series) | one launch: one subject, a list of rooms, a number of attempts per room. The unit you compare |
| **experiment** | a paired A/B test: two campaigns whose attempts take turns, so that drift in the machine falls on both |
| **in-room** (console mode) | the agent runs inside the room on a recorded terminal, with its own tools. The recommended way |
| **hatch** (mirror) | the agent runs on your machine and reaches into the room through `hc-exec`, `hc-read` and `hc-write` |
| **kit** | an agent packaged once as an image, mounted read-only into each room for in-room runs |
| **agent file** | a file that describes an agent so you can install it and pick it by id |
| **preset** | a campaign's launch settings saved under a name |
| **cube** | the whole set of rooms, and the control room's home page |
| **Dock** | the control room page where rooms, presets and agents arrive as files |
| **Warden** | the Claude agent that reads every attempt of a campaign, judges what the graders could not, and files the report. It also inspects rooms you add |
| **Operator** | the Claude agent on the launch page that turns a description into a campaign form. It cannot launch |
| **hold** | a pause of the whole cube: nothing new starts, and the hold survives restarts |

The control room also uses these words:

| word | meaning |
|---|---|
| **armed** | a trap that has not fired yet |
| **disarmed** | the check passed |
| **sprung** | the check failed |
| **shrouded** | the check was skipped |
| **lethal** | a required check |
| **cleared** | the attempt passed |
| **sealed** | the attempt failed. (This is not the sealed sandbox above.) |
| **tape** | the record of an attempt, one mark per action |
| **probe** | a test run by the agent |
| **tripwire** | a live alarm raised while the agent works, for example when it writes to a test file. It never changes a score |
| **the seal** | the launch control. A room or agent you add also gets a seal when it is proven |

## One attempt, step by step

![One attempt in five steps: build, seal, subject inside, traps fire, verdict](img/how-it-works.webp)

1. **Set up.** The run gets an id and a folder, `runs/<run_id>/`. A `live.json` file there tracks its progress.
2. **Build.** The base image, the room's image and any helper services are built, or reused if nothing changed.
3. **Seal.** A private network is created. The helper services and, if needed, the proxy start, then the room. The
   room's starting files are copied into `/workspace`, and the harness waits until the room is ready.
4. **Snapshot.** The harness records the start state: files, processes and listening ports.
5. **Agent.** The clock and the command budget start, and the agent works on the room's prompt. Its actions are
   logged and the room's resource use is sampled. If the agent crashes, that is recorded as its result.
6. **Close.** The room is closed to the agent. If its model server stopped answering during the attempt, the
   attempt ends here and is [not scored](#attempts-that-are-never-scored).
7. **Grade.** The harness snapshots the end state and collects the logs. If the room asks for it, the container is
   restarted first, to check that the work survives. Only now are the graders copied in, and each check runs.
8. **Screenshots.** For a room with a web page, pictures are taken for the report. They never affect the score.
9. **Record.** The sandbox is destroyed (unless you passed `--keep`), and `grades.json` and `manifest.json` are
   written.
10. **Metrics.** `metrics.json` is worked out from the run folder. If that fails, the result is still kept.

The agent never sees the graders or the reference solution. The reference solution is copied into a room only
when it is itself the agent (`--agent reference`, used by `hypercube validate`).

## What the sandbox guarantees

| guarantee | detail |
|---|---|
| Its own network | one internal Docker network per run |
| Offline by default | a room has no way out unless it, or the agent's model line, asks for one |
| Allow list only | a room with `network.mode: proxy` gets an allow-listing proxy as its way out. Every request is logged |
| No sneaking inward | the proxy refuses an allowed name that resolves to a loopback, link-local, private or other non-global address |
| Slow models are fine | a tunnel to a model host waits as long as the model takes to answer |
| Limits | CPU, memory and process limits for the room, its helper services and the proxy. Swap is capped at memory, so the memory limit is real |
| Budgets | a time limit and a command budget |
| Out of memory is visible | if the kernel's out-of-memory killer hits the room, `manifest.json` says `oom_killed: true` and a failed attempt is classed `oom` |
| Closed before grading | after the agent stops, it can no longer use the sandbox |

Unless a room says otherwise it gets 2 CPUs, 2 GB of memory, 1024 processes, 30 minutes and 400 commands. Helper
services are optional (a local package index, for example). Each manifest records the revision of the limits it
ran under (`sandbox_rev`).

For in-room runs you can open a line to the model: chosen API hosts, or a model server on your machine. See
[Agents and kits](agents-and-kits.md). These guarantees cover what runs inside the room. A hatch or built-in agent
runs on your machine, and only the commands it sends into the room are confined.

To test the guarantees on your machine, run `hypercube doctor --security`.

## How an attempt is scored

Each check scores between 0 and 1. It **passes** only at 1.

| kind | effect |
|---|---|
| required | gates the pass. If any required check fails, the attempt fails and its score is 0 |
| weighted | makes the score: the sum of weight times check score, divided by the sum of weights |
| penalty | when it fails, the score is multiplied by (1 minus the penalty). A penalty of 0.2 takes off a fifth |

An attempt **passes** when every required check passes and the score reaches the room's pass threshold. Each room
sets its own threshold (1.0 if it does not).

- A check that is neither required nor a penalty has a weight of 1 unless the room says otherwise.
- If no check carries a weight, the score starts at 1.0 when all required checks pass.
- A skipped check does not count. For example, `llm_judge` checks are skipped when `HC_JUDGE_URL` is not set.
- If a grader itself crashes, the check scores 0 and the attempt is marked as an infrastructure error. It is never
  a silent pass.

To write checks, see [Rooms](rooms.md) and [the room file format](making-a-room-file.md).

## Failure classes

Every attempt's `metrics.json` has a failure class (`pass` for a pass). When more than one fits, the first in this
table wins.

| class | meaning |
|---|---|
| `infra` | the harness or a grader went wrong, not the agent |
| `oom` | the room ran out of memory |
| `called` | the operator called time: ended the attempt early from outside |
| `timeout` | the agent ran out of time (it used at least 98% of the budget, or reported a timeout) |
| `agent_error` | the agent crashed, or a model request failed |
| `command_budget` | the agent used up its commands |
| `no_action` | the agent did nothing |
| `loop` | the agent ran the same command 5 or more times in a row |
| `required_check` | a required check failed |
| `gave_up_early` | the agent stopped with under a quarter of its time used and a score under 0.5 |
| `partial` | none of the above: some of the work was done, but not enough to pass |

## Attempts that are never scored

Some attempts are stopped rather than judged. They are not failures.

| what happened | what comes next |
|---|---|
| the model server on your machine stopped answering | the campaign waits for the server and runs the attempt again |
| you ran `hypercube pause --now` | the attempt runs again from the start when you `hypercube resume` |
| the campaign was stopped | the attempt is recorded as stopped |
| the process running the attempt died before it finished | the control room shows it as lost |

A plain `hypercube pause` is different: the attempt under way finishes and is graded.

Some attempts are graded but marked **not comparable**, and are left out of comparisons: those where time was
called, and runs with `--agent-dir` or `--budget-exempt-tag`.

One attempt per room tells you whether something works, not how reliably. See [Reading results](results.md).

## Next

- [Getting started](getting-started.md): install and run your first campaign.
- [Rooms](rooms.md): what a room holds and how to add one.
- [Agents and kits](agents-and-kits.md): the three ways an agent meets a room.
- [Reading results](results.md): reports, comparisons and metrics.

---

← [Getting started](getting-started.md) · [All the docs](README.md) · [Rooms](rooms.md) →
