<p align="center">
  <img src="docs/img/hero.webp" alt="TheHypercube: an evaluation suite for agents. Shut an agent in a room, record everything it does, see if it gets out." width="100%">
</p>

# TheHypercube

TheHypercube tests AI agents by shutting them in rooms.

A **room** is a sealed Docker sandbox with something broken in it and a prompt that says what to fix. The agent
works. When it stops, hidden checks (the room's **traps**) decide whether it got out. Everything the agent did is
recorded, so any result can be traced back to the commands, file changes and model calls behind it.

Use it to answer three questions about an agent, a model, or the harness that drives one:

- **How does it do?** Send it through the rooms and read the report.
- **Is this one better than that one?** Compare two series, room by room, and see what is signal and what is noise.
- **Did my change help?** Run both versions side by side as a paired experiment.

<p align="center">
  <a href="docs/getting-started.md"><b>Get started</b></a> ·
  <a href="docs/concepts.md">Concepts</a> ·
  <a href="docs/rooms.md">Rooms</a> ·
  <a href="docs/agents-and-kits.md">Agents and kits</a> ·
  <a href="docs/presets.md">Presets</a> ·
  <a href="docs/campaigns.md">Campaigns</a> ·
  <a href="docs/results.md">Results</a> ·
  <a href="docs/README.md"><b>All the docs</b></a>
</p>

![The control room's home page: a structure of numbered rooms, the campaign that is running, and the queue](docs/img/cube.webp)
*The control room. Each cube is a room: lit when an agent got out, red when none has, amber while one is inside.
Every capture of the interface on this page shows sample data.*

## How it works

![One attempt in five steps: build, seal, subject inside, traps fire, verdict](docs/img/how-it-works.webp)

One agent in one room, once, is an **attempt**. A **campaign** is a series of attempts: one agent, a list of rooms,
a number of tries at each. Campaigns are what you compare.

There are three parts, and each builds on the one before:

| part | command | what it does |
|---|---|---|
| the rooms | `hypercube run` | builds a room, puts an agent in it, grades what it left, and keeps the whole record |
| campaigns | `hypercube campaign start` | queues a series of attempts and runs them one at a time, so series compare fairly |
| the control room | `hypercube serve` | a web page to launch campaigns, watch attempts live, replay them, compare series and read reports |

More in [Concepts](docs/concepts.md).

## What you need

- **Linux with Docker** running, and your user in the `docker` group.
- **Python 3.10** or newer.
- **An agent to test, and its model**: a local server (llama.cpp, Ollama, LM Studio, vLLM) or a commercial API.
  TheHypercube never starts a model server for you.
- Optional: **Playwright with Chromium**, for the rooms that are checked in a real browser.
- Optional: **a Claude Code sign-in or an Anthropic API key**, for the two Claude helpers in the control room
  (the Operator, which fills in a launch from a description, and the Warden, which writes the report). Everything
  else works without one.

## From a fresh clone to a report

![Five stops: install, kit, preset, campaign, report](docs/img/path.webp)

### 1. Install

```bash
git clone https://github.com/aschanken/thehypercube && cd thehypercube
python3 -m venv .venv && . .venv/bin/activate
pip install -e '.[control,browser,dev]'
playwright install chromium        # for the browser checks

hypercube doctor                   # is Docker ready, and what state is each room in?
hypercube validate                 # prove every room: doing nothing fails, the reference solution passes
```

The first `validate` builds every room's image, so it takes a while. Then start the control room, which campaigns
are queued through:

```bash
hypercube serve                    # http://127.0.0.1:7480, and it prints a sign-in link
```

Stuck, or want it to run as a service? See [Getting started](docs/getting-started.md).

### 2. Make a kit

A **kit** is your agent, packaged once, so it can be mounted read-only inside any room. The agent then works in the
room on a recorded terminal with its own tools, and nothing it does touches your machine. This is the recommended
way to run an agent, called **in-room**.

```bash
hypercube kit npm @anthropic-ai/claude-code --name claude-code    # from an npm package
hypercube kit dir ./my-agent --name my-agent                      # or from a folder with bin/<launcher>
```

![In-room: you bring a kit and a model, the agent works inside the room, and the walls record the terminal, every command, file changes and model calls](docs/img/in-room.webp)

The room is offline, so the agent needs one line out to its model:

| your model is | add to the launch |
|---|---|
| a server on this machine | `--model-log http://127.0.0.1:<port>`: every call is recorded, and the agent finds the model at `$HC_MODEL_URL` |
| a commercial API | `--agent-allow <host>`: that host is opened and nothing else, with `--agent-env <NAME>` for the key |

A kit for the [pi](kits/pi/README.md) coding agent comes with the repository. Agents that cannot be packaged can
still be tested from outside the room. All of it is in [Agents and kits](docs/agents-and-kits.md).

### 3. Save a preset

A **preset** is a launch saved under a name: who goes in, how, and on what terms. Save it once and you never retype
it. This one puts Claude Code in the rooms on a commercial API:

```bash
hypercube preset save claude-sonnet \
  --harness claude --model sonnet --setup in-room \
  --agent console --agent-kit claude-code \
  --agent-cmd 'claude -p "$(cat {prompt_file})" --model sonnet --dangerously-skip-permissions' \
  --agent-allow api.anthropic.com --agent-env ANTHROPIC_API_KEY --agent-env IS_SANDBOX \
  --repeat 3

hypercube preset check claude-sonnet --smoke    # check it on paper, then send the agent into room 0 once
```

`--harness`, `--model` and `--setup` name the **subject**: the program, the model, and anything else that differs.
Secrets are passed by name only. Their values live in the control room's environment
(`~/.config/hypercube/control.env`; here `ANTHROPIC_API_KEY=<your key>` and `IS_SANDBOX=1`), never in the preset.
`preset check` tells you what to fix, one `NEXT:` line at a time, until it says `PROVEN`.

More in [Presets](docs/presets.md).

### 4. Run a campaign

```bash
hypercube campaign start --preset claude-sonnet --notes "baseline"
hypercube campaign status <id>
```

That sends the agent through every stock room, three attempts each, one at a time. It prints the campaign's id and
its page in the control room, where you can watch each attempt as it happens. Name rooms after the preset to run
only those (`fix-failing-tests calc-web`). You can also start a campaign from the control room's Launch bay.

![A finished campaign: the path through its rooms, each cleared or sealed, with time, commands and cost](docs/img/campaign.webp)

To test a change, run both versions as a paired experiment with `hypercube ab start`: the two take turns in each
room, so whatever the machine was doing falls on both alike. Campaigns can be paused, stopped, and resumed after a
restart. More in [Campaigns](docs/campaigns.md).

### 5. Read the results

When a campaign ends, the Warden reads every attempt and files a report. The Archive lines up every series, and
compares any two.

![The Warden's report on a campaign: the verdict, each room's score and the totals](docs/img/report.webp)

From a terminal:

```bash
hypercube peek runs/<run_id>       # one attempt, the way a developer reads it
hypercube replay runs/<run_id>     # step through its commands
hypercube compare <A> <B>          # two subjects side by side, with differences inside the noise flagged
```

More in [Reading results](docs/results.md).

## The rooms

Eighteen rooms come with the suite, plus an antechamber (room 0) that only proves an agent can start and act.
Each has a fixed start state, a prompt, and checks the agent never sees.

| kind | rooms |
|---|---|
| build | `calc-web` · `talent-mode` · `ci-pipeline-fix` · `sys-dashboard` · `build-a-room` |
| debug | `dep-conflict` · `fix-failing-tests` · `git-merge-conflict` |
| ops | `nginx-proxy` |
| data | `gemma4-dataset` · `db-migration` |
| forensics | `log-forensics` |
| algorithm | `euler-partitions` · `euler-sudoku` · `euler-monopoly` |
| puzzle | `escape-waking-cell` · `escape-clockwork-wing` · `escape-folding-vault` |

You can add rooms of your own. `hypercube room new` starts one from a working template, and `hypercube room check`
proves it: an agent that does nothing must fail, the reference solution must pass, and every believable wrong
answer must fail. What each room asks, and how to build one, is in [Rooms](docs/rooms.md).

## The control room

<table>
  <tr>
    <td width="50%"><img src="docs/img/launch-bay.webp" alt="The launch bay: presets, how the agent runs, the command, a forecast and the seal that launches"><br><b>Launch bay.</b> Start a campaign from a preset, an earlier launch, a form, or a description in plain words.</td>
    <td width="50%"><img src="docs/img/live-run.webp" alt="A run page: the clock, counters, a timeline of the agent's actions, and the traps"><br><b>Run page.</b> Watch an attempt live or replay it: the clock, every action on a timeline, and the traps.</td>
  </tr>
  <tr>
    <td><img src="docs/img/archive.webp" alt="The archive: one card per subject with a square for each room"><br><b>Archive.</b> Every subject and series, room by room. Pick two and compare them.</td>
    <td><img src="docs/img/dock.webp" alt="The Dock: a hatch to drop a room, preset or agent file on"><br><b>Dock.</b> Drop in a room, a preset or an agent as a file. It is checked before it is used.</td>
  </tr>
</table>

Every page, the HTTP API and the event streams are in [The control room](docs/control-room.md).

> [!WARNING]
> Never publish the control room to the internet. Whoever can reach it can run commands on your machine through
> an agent command. To use it from your other devices, see
> [Getting started](docs/getting-started.md#reach-it-from-other-devices).

## Documentation

| start here | |
|---|---|
| [Getting started](docs/getting-started.md) | install, check the install, start the control room, your first campaign |
| [Concepts](docs/concepts.md) | the words, what happens in one attempt, what the sandbox guarantees, how scoring works |

| do something | |
|---|---|
| [Rooms](docs/rooms.md) | the stock rooms, and adding your own |
| [Agents and kits](docs/agents-and-kits.md) | the ways to put an agent in a room, kits, agent files |
| [Presets](docs/presets.md) | saving a launch and checking that it will work |
| [Campaigns](docs/campaigns.md) | running a series, A/B experiments, pausing, and how to keep series comparable |
| [Reading results](docs/results.md) | reports, comparisons, what is recorded, every metric |
| [The control room](docs/control-room.md) | the web interface in full, with its API |

| go deeper | |
|---|---|
| [Diagnostics](docs/diagnostics.md) | tools for debugging a harness: checkpoints, regrading, context and cache analysis |
| [Reference](docs/reference.md) | every command, environment variable, settings file and folder |
| [Skills](docs/skills.md) | drive the suite from another project's agent, or have an agent build rooms |
| [Development](docs/development.md) | the code layout, tests, and the rules for changes |

## Contributing

This repository receives one commit per release. Bug reports and pull requests are welcome here: a pull
request is carried into the development repository and ships in the next release, with you as its author.
See [Development](docs/development.md).

## License

MIT, see [LICENSE](LICENSE). The files under `hypercube/control/static/vendor/` are other projects' code and keep
their own licenses, which sit beside them.
