[TheHypercube](../README.md) / [Docs](README.md) / Campaigns and experiments

# Campaigns and experiments

A campaign is one launch: one subject, a list of rooms, and a number of attempts per room. Read this page if you
want to evaluate an agent or a model, compare two of them, or test whether a change helped.

**On this page:** [When to use a campaign](#when-to-use-a-campaign) · [Start a campaign](#start-a-campaign) ·
[Naming the subject](#naming-the-subject) · [The flags](#the-flags) · [The queue](#the-queue) ·
[Watching and stopping](#watching-and-stopping-a-campaign) · [A/B experiments](#ab-experiments) ·
[Pausing](#pausing) · [Calling time](#calling-time) · [Losing the model](#losing-the-model) ·
[Best practices](#best-practices)

## When to use a campaign

Use a campaign whenever the question is "how does X do", "is X better than Y" or "did the change help". Use a
bare `hypercube run` only to try one room by hand.

A campaign gives you what loose runs do not:

- **One page for the series**: progress room by room, a stop button and the console.
- **A report when it ends**: the Warden (a Claude agent) reads every attempt, judges what the graders could not,
  and files the report. See [results](results.md#the-wardens-report).
- **A clean comparison**: the archive compares campaigns of one subject with each other, and subjects with each
  other, room by room. Loose runs with the same label are lumped together and cannot be told apart as series.
- **One at a time**: campaigns queue, so two series never fight over the machine and skew each other's timings.

Three words to know:

- A **room** is one sealed sandbox with a problem in it (a task).
- An **attempt** (run) is one agent in one room, once.
- A **subject** is what you are evaluating. A **series** is one campaign's results for it.

See [concepts](concepts.md) for the rest.

## Start a campaign

Campaigns are queued through the control room, so start it first with `hypercube serve`
(see [getting started](getting-started.md)). Then:

```bash
hypercube campaign start all --harness pi --model qwen3-8b --setup in-room \
  --agent console --agent-kit pi --agent-cmd 'pi-room {prompt_file}' \
  --model-log http://127.0.0.1:8080 --repeat 3 --notes "the one thing this series changes"
```

It prints the campaign's id and the address of its page.

What each part means:

| part | meaning |
|---|---|
| `all` | every stock room. Name rooms to run a few (`calc-web nginx-proxy`). `added` is every proven room of your own. Name rooms to mix the two |
| `--harness pi --model qwen3-8b --setup in-room` | the subject: see [naming the subject](#naming-the-subject) |
| `--agent console` | the agent runs inside the room on a recorded terminal. This is the recommended way |
| `--agent-kit pi` | the agent, packaged once: see [kits](agents-and-kits.md) |
| `--agent-cmd 'pi-room {prompt_file}'` | the command that starts the agent. `{prompt_file}` is the room's prompt |
| `--model-log http://127.0.0.1:8080` | your model server. Every model call goes through a recorder to it |
| `--repeat 3` | three attempts per room |
| `--notes` | what this series changes. It is shown beside the series everywhere |

Sandboxes are offline. A model on your machine is reached with `--model-log` or `--agent-relay`, and a commercial
API with `--agent-allow`:

```bash
# a model server on this machine, port 8091, forwarded into the room
hypercube campaign start all --harness locallad --model bonsai-2.5 --setup in-room \
  --agent console --agent-kit locallad --agent-relay 8091 \
  --agent-cmd 'lad --endpoint http://model-host:8091/v1 --prompt-file {prompt_file}' --repeat 3
```

An agent CLI can also run on your machine and reach into the room (the default, `--agent command`):

```bash
hypercube campaign start all --harness locallad --model bonsai-2.5 --setup remote \
  --agent-cmd './run-locallad.sh {prompt_file}' --repeat 3
```

An in-room series and a hatch (on your machine) series measure different things. Give them different setups and
compare like with like. See [the three ways an agent meets a room](agents-and-kits.md).

You can also start from a saved [preset](presets.md):

```bash
hypercube campaign start --preset my-agent
```

Rooms and flags given on the command line override the preset's. A campaign refuses a room of your own whose seal
(its proof that it works) is missing or broken. See [rooms](rooms.md).

### Other ways to start one

**From the control room.** Open the launch bay (`#/launch`). Load a preset or an earlier launch, describe the
series to the Operator (a Claude agent that fills in the form), or fill the form yourself. Then press launch.

**Over HTTP**, from anything that can reach the control room. Everything under `/api` needs a signed-in session
(see [sign-in](control-room.md#login)).

```bash
BASE=http://127.0.0.1:7480
curl -s -X POST $BASE/api/campaigns -H 'content-type: application/json' -d '{
  "subject": {"harness": "pi", "model": "sonnet", "setup": []}, "tasks": ["all"], "repeat": 3,
  "agent": {"adapter": "command", "command": "pi -p \"$(cat {prompt_file})\" --model sonnet"},
  "notes": "after the prompt change"
}'
```

The answer carries the campaign's `id`. `GET /api/campaigns/<id>` follows it, and
`POST /api/campaigns/validate` checks a config without starting anything.

> [!NOTE]
> If you are a Claude session asked to evaluate or compare something with TheHypercube, start a campaign (the
> command or the HTTP call), not a loop of `hypercube run`. Report the campaign id and its page
> (`<control room address>/#/campaign/<id>`) back to the person.

## Naming the subject

A subject has three parts:

| part | what it is | examples |
|---|---|---|
| harness | the program that drives the model | `pi`, `claude`, `locallad` |
| model | what is being tested | `haiku`, `bonsai-2.5` |
| setup | anything else that differs. Usually empty. `--setup` can be repeated | `in-room`, `low effort`, `remote` |

From the command line, `campaign start` needs either `--label`, or both `--harness` and `--model`. A preset that
already names its subject counts. `--label` is the older single name. Prefer the three parts.

The control room can read the harness and model from the agent command when it names them. That applies to the
launch page, the HTTP API and the arms of an [experiment](#ab-experiments).

Naming rules:

1. Name the subject by its three parts, never by one mashed label.
2. Never put a counter, a round or a date in a name (`-2`, `r2`, `-nov`). The campaign is the series, and it
   numbers itself.
3. Change one thing per series, and say what in `--notes`.

## The flags

These are the flags of `hypercube campaign start`. Rooms are positional arguments: room ids, or `all` (the
default).

**What to run**

| flag | meaning |
|---|---|
| `--repeat N` | attempts per room, default 1. The control room accepts 1 to 20 |
| `--parallel N` | rooms at once, 1 to 4, default 1 |
| `--shuffle` | run the rooms in a random order |
| `--preset NAME` | start from a saved preset. Rooms and flags given here override it |

**The subject**

| flag | meaning |
|---|---|
| `--harness NAME` | the program that drives the model |
| `--model NAME` | the model being tested |
| `--setup NOTE` | what else is different, for example `'low effort'`. Repeatable |
| `--label NAME` | a nickname for the subject. Optional when `--harness` and `--model` are given |
| `--notes TEXT` | what this series changes |

**The agent**

| flag | meaning |
|---|---|
| `--agent KIND` | `command` (default), `console`, `openai-tools`, `noop` or `reference` |
| `--agent-cmd TEMPLATE` | the command for `command` or `console` |
| `--raw-prompt` | `command` agents: send the room's prompt without the sandbox preamble |
| `--agent-ref ID` | an installed agent (`hypercube agent list`) instead of `--agent`, `--agent-cmd` and `--agent-kit`. Its harness is the subject's |
| `--agent-arg NAME=VALUE` | with `--agent-ref`: one of its arguments. Repeatable |
| `--agent-kit NAME` | console: the agent's kit, built with `hypercube kit` |
| `--agent-allow HOSTS` | console: hosts the agent's model calls may reach, comma-separated |
| `--agent-relay PORT` | console: forward `model-host:PORT` in the room to that port on this machine |
| `--agent-env NAME` | console: a variable from the control room's environment, for the agent process only. A name, never `NAME=VALUE` |
| `--console-size COLSxROWS` | console: the recorded terminal's size, default `120x36` |
| `--endpoint URL` | `openai-tools`: the OpenAI-compatible base URL |
| `--max-steps N` | `openai-tools`: the most steps the loop may take |
| `--agent-dir PATH` | refused for campaigns. A folder on disk can change between attempts. Build a kit with `hypercube kit dir` |

The value of a variable named with `--agent-env` must be in the control room's environment:
`~/.config/hypercube/control.env`, as `NAME=value`. Restart the control room after you change it.

**Limits**

| flag | meaning |
|---|---|
| `--timeout MINUTES` | override each room's time limit |
| `--max-commands N` | override each room's command budget |

**Diagnostics and the model server** (all explained in [diagnostics](diagnostics.md))

| flag | meaning |
|---|---|
| `--diagnose` | turn on `--checkpoints`, `--phases` and `--grader-detail` |
| `--checkpoints` | keep the graded paths after each command, for `regrade` and `timeline` |
| `--phases` | label events with the agent's latest status line |
| `--grader-detail` | keep each failed check's expected, actual and output |
| `--audit-scripts` | console: log every command inside the agent's scripts and `bash -c` too. It slows a shell loop many times over |
| `--model-log UPSTREAM_URL` | record every model call through a pass-through proxy to this server |
| `--model-server URL` | the model server to watch, `off` to not watch. See [losing the model](#losing-the-model) |
| `--model-restart CMD` | a command that restarts the model server |

**Other**

| flag | meaning |
|---|---|
| `--wait` | block until the campaign ends, then print the result |
| `--no-report` | do not have the Warden write a report |
| `--url URL` | the control room's address. Default `http://127.0.0.1:7480`, or `HC_CONTROL_URL` |

## The queue

Campaigns queue. One uses the machine at a time, so two series never skew each other's timings. The order is:

1. A paused campaign resumes first.
2. Then queued campaigns you moved to the front, the latest move first.
3. Then the rest, oldest first.

To move a queued campaign to the front, use **Run next** (the arrow in the queue on the cube page), or
`POST /api/campaigns/<id>/next`. The cross beside it drops it from the queue.

## Watching and stopping a campaign

```bash
hypercube campaign list          # every campaign, newest first
hypercube campaign status <id>   # one campaign and its run ids
```

The campaign's page (`#/campaign/<id>`) shows progress room by room, a stop button, the console of the attempt
under way, and the report when it is filed. With `--wait`, the command exits with code 0 only if the campaign
ends `done`.

![A finished campaign's page showing the path through its rooms](img/campaign.webp)

*A finished campaign's page, on sample data.*

To stop a campaign, use **Stop** on its page (or on the cube page), or call
`POST /api/campaigns/<id>/stop`. There is no `campaign stop` command. Tell whoever started it.

> [!WARNING]
> Stopping ends the series. The agents are stopped, the sandboxes are destroyed and nothing under way is graded.
> Those runs are recorded as `stopped` and are not counted anywhere. A process that has not exited after 45
> seconds is killed and its containers removed. To come back later instead, [pause](#pausing).

A campaign whose process dies is marked `failed` when it cannot be picked up again (see [pausing](#pausing)).

## A/B experiments

To test whether B is better than A (a pull request against main, one prompt against another), run one paired
experiment, not two campaigns:

```bash
hypercube ab start all --harness locallad --model bonsai-2.5 \
  --a-cmd './run-locallad.sh {prompt_file} --root main' --a-setup main \
  --b-cmd './run-locallad.sh {prompt_file} --root pr-218' --b-setup pr-218 \
  --repeat 3 --notes "PR 218's remedies make calc-web pass more often"
hypercube ab report <id>
```

Put the hypothesis in `--notes`, which is required: what B changes against A and what you expect.

### Per-arm flags

The two arms share everything that is not given per arm:

| flag | meaning |
|---|---|
| `--a-cmd`, `--b-cmd` | the arm's command template. Default `--agent-cmd` |
| `--a-setup`, `--b-setup` | what tells the arm apart. Added to `--setup` |
| `--a-notes`, `--b-notes` | the arm's own series note |
| `--a-harness`, `--b-harness` | the arm's harness. Default `--harness` |
| `--a-model`, `--b-model` | the arm's model. Default `--model` |

Give each arm its own setup word. Arms that would be filed as the same subject are refused, because the archive
could not tell them apart.

`ab start` takes most of the `campaign start` flags for the shared settings, with these differences:

- `--repeat` is attempts per room and arm, default 3.
- `--order listed|shuffled` and `--seed N` set the schedule (below). There is no `--shuffle`.
- There is no `--label`, `--preset`, `--agent-ref`, `--agent-arg` or `--agent-dir`.
- `--wait` blocks until the end, then prints the paired report.

### How the attempts interleave

Each arm is an ordinary campaign with its own report. The experiment owns both, in
`runs/_experiments/<id>/experiment.json`, with a schedule that interleaves them:

- For each room and attempt, the two arms run back to back.
- A goes first on odd attempts and B first on even ones.
- `--order listed` (the default) goes room by room. `--order shuffled` puts the room-and-attempt pairs in a
  seeded random order.

So whatever the machine was doing (heat, caches, a drifting model server) falls on both arms alike. Two
campaigns run one after the other would put all of that on one arm.

One process runs both arms one attempt at a time. `--parallel` lets attempts overlap. If the experiment is held,
paused, interrupted or waiting for a lost model, both arms wait together and carry on at the next unfinished
entry. Stopping either arm stops both.

### Reading the report

`hypercube ab report <id>` prints, for each arm, the attempts, passes and mean score, then the archive's
[Compare](results.md#comparing-two-series) verdicts, then what pairing adds:

- Attempt *i* of A is paired with attempt *i* of B in the same room.
- Paired pass or fail gets an exact two-sided McNemar test (a sign test on the pairs that disagree).
- The score difference gets a paired bootstrap interval (10,000 resamples of the pairs, seed 1, percentile 95%).

Neither gives a verdict under 6 pairs. That is the fewest with which every pair going one way reaches p < 0.05,
and the output says so instead.

### Other commands

```bash
hypercube ab list          # every experiment, newest first
hypercube ab status <id>   # one experiment and its schedule
hypercube ab stop <id>     # stop both arms
```

## Pausing

To shut down the control room or the machine and carry on later, hold the cube first:

```bash
hypercube pause          # the attempt under way finishes and is graded, nothing new starts
hypercube pause --wait   # the same, and return only when it is safe to shut down
hypercube resume         # release the hold
```

The **Hold** control in the control room does the same. The hold survives a restart. After `resume`, the
campaign carries on from its next unfinished attempt.

`hypercube pause --now` cuts off the attempt under way instead. It runs again from the start and is never scored.

> [!NOTE]
> Do not release a hold that someone else set.

Restarting only the control room never needs a pause: campaigns are separate processes and are picked up again.

If the machine goes down without a pause, the campaign picks itself up once Docker is back, and its lost
attempts run again. If its process ends three times in a row without grading anything new, the campaign is marked
`failed` instead. More in [the control room's pausing section](control-room.md#pausing).

## Calling time

To end one live attempt early but still grade it:

```bash
hypercube call <run id>
```

The **Call time** button in the control room does the same. It works only while the agent is working. The agent
stops as if its clock had run out, the attempt is graded as it stands, and the campaign carries on.

- The attempt's failure class is `called` if it did not pass.
- It is marked not comparable, because it ran on a shorter clock than its terms.
- `hypercube call` writes a `call-time` file in the run's folder, so it needs no control room. `--runs` names
  the runs folder (default `HC_RUNS_DIR` or `runs/`).

More in [the control room's calling time section](control-room.md#calling-time).

## Losing the model

When the agent's model runs on your own machine or network, the harness watches that server while the agent
works. A crash or restart then does not count against the agent.

What it watches, unless you say otherwise: the `--model-log` upstream, the `--endpoint`, a local URL in the
agent command, or a relay port. `--model-server URL` names another one, and `--model-server off` turns watching
off. A paid API is not watched.

What happens when the server stops answering:

1. The attempt is cut off and recorded as stopped with `inference_lost`. It is never graded, and no new attempt
   starts.
2. The campaign is paused. It asks the server every 15 seconds.
3. When the server answers, the campaign carries on by itself and runs the lost attempts again.

`--model-restart '<command>'` also lets it restart the server, for example
`--model-restart 'llamactl restart <profile>'`. The control room runs the command after 20 seconds of silence,
at most twice per campaign and 5 minutes apart. After that the campaign waits for you to bring the model back.

The full behaviour, including what you see in the interface, is in
[losing the model](control-room.md#losing-the-model).

## Best practices

### Before you evaluate

- Run `hypercube validate` after installing, after pulling a new version and after editing a room. On a new or
  edited grader add `--repeat 3`, which names any check that is flaky.
- Run `hypercube doctor --security` once on a new machine.
- Check that the model server is up and answering before you start: Hypercube never starts one.
- Smoke-test a new launcher or kit on one room with `hypercube run ... --diagnose`, read it with
  `hypercube peek`, and only then start a series.
- Expect the first run after an update to rebuild room images, which is slow and skews its timings. A throwaway
  `validate` first keeps that out of a series.

### Naming and comparing series

- Name the subject by its three parts, `--harness`, `--model` and `--setup`, never by one mashed label.
- Never put a counter, a round or a date in a name (`-2`, `r2`, `-nov`): the campaign is the series, and it
  numbers itself.
- Change one thing per series, and say what in `--notes`. The notes are shown beside the series everywhere.
- Run the same rooms: `all` is the safe choice. Series that ran different rooms compare only on the rooms both
  ran.
- Keep the mode in the setup (`in-room`, `mirror`): in-room and hatch runs measure different things, so compare
  like with like.
- Use `--repeat 3` or more when the difference you are looking for is small. One attempt per room tells you
  whether something works, not how reliably.
- Leave `--parallel` at 1 when timings or resource figures matter (they usually do).
- To test a change, run an [A/B experiment](#ab-experiments) rather than two campaigns one after the other.
- Do not start loose runs under a campaign's label: they would count for the subject but belong to no series.
- Never use `--budget-exempt-tag` or `--agent-dir` for a real series: both mark runs not comparable.

### Running

- Prefer in-room for agent CLIs. With a local model, use `--model-log` so every call is recorded and the server
  can stay on loopback. With a commercial API, open only its host with `--agent-allow`.
- Pass secrets with `--agent-env NAME`, never inside `--agent-cmd`: the command is saved with the campaign and
  shown in the interface.
- For a local model server that can crash, pass `--model-restart '<command>'` so a campaign can recover by
  itself.
- Hold the cube before shutting the machine down, and do not release a hold someone else set.
- Stop a campaign from its page or `POST /api/campaigns/<id>/stop`, and tell whoever started it.

### Debugging a harness

- `--diagnose` (checkpoints, phases, grader detail) and `--model-log` on a trial run answer most questions. Then
  use `peek`, `context` (where the model's context went and where its prompt cache broke), `timeline` (when each
  check first passed and what broke it) and `regrade`. See [diagnostics](diagnostics.md).
- Tag your harness's own bookkeeping commands with a leading `: <words>;` so they are not counted as the agent's
  work.
- Print status lines as JSON on stdout (`{"type":"busy","text":"chunk 3/4: review"}`) and flush, so `--phases`
  can label every event.
- `hypercube shell <run_dir>` reopens a finished room. `hypercube grade <container>` re-checks a hand fix in
  seconds.

### Sharing results

- Hand someone the campaign page or an exported report, not a copied number.
- Reports mask email addresses and anything in `HC_REDACT`. Rooms marked `private_output` (talent-mode) never
  show their commands or output in a report. Check a report for personal data before you send it anywhere.
- Never serve the control room on the open internet, and never put real personal data in a room.

The longer guide to comparable series is also built into the control room:
[`guide.md`](../hypercube/control/static/guide.md).

## Next
- [Reading results](results.md): what to look at when a campaign ends.
- [Presets](presets.md): save a launch and start it again with one flag.
- [Agents and kits](agents-and-kits.md): package an agent so it can run in-room.
- [Diagnostics](diagnostics.md): find out why an attempt went the way it did.

---

← [Presets](presets.md) · [All the docs](README.md) · [Reading results](results.md) →
