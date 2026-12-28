[TheHypercube](../README.md) / Docs

# The documentation

TheHypercube tests AI agents by shutting them in rooms: sealed sandboxes with something broken inside, graded by
checks the agent never sees. The [front page](../README.md) is the short version. These pages are the whole of it.

![Five stops: install, kit, preset, campaign, report](img/path.webp)

## Start here

| page | read it to |
|---|---|
| [Getting started](getting-started.md) | install the suite, check the install, start the control room and run your first campaign |
| [Concepts](concepts.md) | learn the words, what happens in one attempt, what the sandbox guarantees and how scoring works |

## Do something

| page | read it to |
|---|---|
| [Rooms](rooms.md) | see what each stock room asks, or build, prove and install a room of your own |
| [Agents and kits](agents-and-kits.md) | put your agent in a room: the three ways, kits, agent files, console mode in full |
| [Presets](presets.md) | save a launch under a name and check that it will work |
| [Campaigns and experiments](campaigns.md) | run a series, run a paired A/B experiment, pause, call time, and keep series comparable |
| [Reading results](results.md) | read a report, compare two series, read one attempt, and find every file and metric |
| [The control room](control-room.md) | use the web interface: every page, the HTTP API, the event streams, reports and the Warden |

## Go deeper

| page | read it to |
|---|---|
| [Harness diagnostics](diagnostics.md) | debug a harness: checkpoints, regrading at any point, context and cache analysis, calibration |
| [Reference](reference.md) | look up a command, an environment variable, a settings file or a folder |
| [Skills](skills.md) | drive the suite from another project's agent, or have an agent build rooms |
| [Development](development.md) | work on the code: layout, tests, pictures, and the rules for changes |

## Formats, for people and for models

| page | what it is |
|---|---|
| [Making a room file](making-a-room-file.md) | the room file format, written so that a language model can produce one |
| [The report template](report-template.md) | the spec format of the report page |
| [The guide to comparable series](../hypercube/control/static/guide.md) | the control room's own Guide page |
| [The control room's design language](design/control-room-design.md) | how the interface is meant to look and move |

## I want to...

| I want to | go to |
|---|---|
| test an agent CLI against a local model | [Agents and kits: the line to the model](agents-and-kits.md#the-line-to-the-model) |
| find out whether a change to my harness helped | [Campaigns: A/B experiments](campaigns.md#ab-experiments) |
| know why an attempt failed | [Reading results: reading one attempt](results.md#reading-one-attempt) |
| see what a failure class means | [Concepts: failure classes](concepts.md#failure-classes) |
| write my own room | [Rooms: adding a room of your own](rooms.md#adding-a-room-of-your-own) |
| stop a campaign safely before a restart | [Campaigns: pausing](campaigns.md#pausing) |
| recover when my model server dies mid-campaign | [Campaigns: losing the model](campaigns.md#losing-the-model) |
| find a setting | [Reference: environment variables](reference.md#environment-variables) |
| call the control room from a script | [The control room: HTTP API](control-room.md#http-api) |
