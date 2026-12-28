[TheHypercube](../README.md) / [Docs](README.md) / Presets

# Presets

A preset is a launch saved under a name, so you do not retype it. This page covers making one, checking that it
will work, and using it from the command line, the launch bay and the Dock.

**On this page:** [What a preset is](#what-a-preset-is) · [Make a preset](#make-a-preset) ·
[What a preset file holds](#what-a-preset-file-holds) · [The gates](#the-gates) ·
[Using an installed agent](#using-an-installed-agent) · [The launch bay](#the-launch-bay) ·
[The Dock](#presets-on-the-dock) · [Live presets](#live-presets)

## What a preset is

A preset holds what `hypercube campaign start` (a [campaign](concepts.md) is a series of attempts) would take: the
subject, the rooms, the number of attempts, the agent and the terms. There are three kinds.

| kind | where it lives | made by |
|---|---|---|
| **preset file** | `local/presets/<name>.json` or `.yaml` (git-ignored; `HC_PRESETS_DIR`) | `hypercube preset save`, or copying or dropping a file in |
| **saved in the launch bay** | `~/.config/hypercube/presets.json` (`HC_CONTROL_PRESETS`) | "Save as preset" in the control room |
| **live preset** | `~/.config/hypercube/live-presets.json` (`HC_LIVE_PRESETS`) | you, by hand; see [Live presets](#live-presets) |

If a preset file and a launch-bay preset have the same name, the file wins and its row says so. A file that cannot
be read is listed as broken, with a one-line reason.

```bash
hypercube preset list                 # every preset, its kind and its state
hypercube preset show <name>          # the launch, as a preset file holds it
hypercube preset delete <name>        # remove a preset file or a launch-bay preset
hypercube preset guide                # a short guide with an example
```

`preset list --json` gives the same as JSON.

## Make a preset

Do these in order. After each command, do what its `NEXT:` line says.

1. **Save it.** Write the flags you would give `campaign start` after `hypercube preset save <name>`.

   ```bash
   hypercube preset save pi-local --agent console --agent-kit pi --agent-cmd 'pi-room {prompt_file}' \
     --harness pi --model my-model --model-log http://127.0.0.1:8080 --repeat 3
   ```

   The name is letters, digits, dots, dashes and underscores. Never put a counter, a round or a date in it: the
   campaign is the series. Without `--agent console` the preset uses the [hatch](agents-and-kits.md#the-hatch).

2. **Check it.** Fix what the `FAIL` line names, and repeat until the last line says `CHECKED`.

   ```bash
   hypercube preset check pi-local
   ```

3. **Prove it.** Start the control room, then give the agent one attempt in the antechamber (room 0). The last
   line says `PROVEN` when the agent ran a command or touched a file there.

   ```bash
   hypercube serve                                  # in another terminal
   hypercube preset check pi-local --smoke
   ```

4. **Use it.** Anything you add on the line overrides the preset.

   ```bash
   hypercube campaign start --preset pi-local
   hypercube campaign start --preset pi-local fix-failing-tests --repeat 3 --notes "what changed"
   ```

`campaign start` prints a note if the preset was never checked, or changed since. `preset save --preset <other>`
starts a new preset from an existing one.

Saving over a preset file of the same name replaces it. Saving is refused if a launch-bay preset has the name, and
when the launch itself has errors.

The smoke attempt is labelled `preset-check` (a reserved label) and filed as a baseline, never as a series. It uses
the room's own limits and gets no Warden report. `preset check` also takes `--json` and `--url` (default
`http://127.0.0.1:7480`, or `HC_CONTROL_URL`).

## What a preset file holds

A preset file is exactly what `POST /api/campaigns` accepts. JSON or YAML, at most 64 KB. Example with made-up
values, saved as `local/presets/my-agent.json`:

```json
{
  "subject": {"harness": "my-harness", "model": "my-model", "setup": ["in-room"]},
  "tasks": ["fix-failing-tests", "calc-web"],
  "repeat": 3,
  "parallel": 1,
  "order": "listed",
  "agent": {
    "adapter": "console",
    "command": "my-agent {prompt_file}",
    "kit": "my-agent",
    "allow": [],
    "relay": [],
    "env": [],
    "size": "120x36"
  },
  "limits": {"timeout_minutes": 30, "max_commands": 200},
  "resources": {"cpus": 2, "memory": "4g"},
  "diagnostics": {"checkpoints": true, "grader_detail": true, "model_log": "http://127.0.0.1:8080"},
  "warden": {"enabled": true},
  "notes": "my agent in the room against my own model server"
}
```

| field | what it holds |
|---|---|
| `subject` | `harness`, `model` and `setup` (a list of what else differs). Give both harness and model, or neither if the command names them |
| `label` | an older single name, optional when `subject` is given |
| `tasks` | room ids, `all` (stock rooms) or `added` (your proven rooms) |
| `repeat` | attempts per room, 1 to 20 (default 1) |
| `parallel` | rooms at once, 1 to 4 (default 1) |
| `order` | `listed` (default) or `shuffled` |
| `agent` | how the agent runs; see the table below |
| `limits` | `timeout_minutes` (0.5 to 720) and `max_commands` (1 to 100000), over each room's own |
| `resources` | `cpus` (0.25 to 64) and `memory` (a Docker size such as `4g`) |
| `diagnostics` | `checkpoints`, `phases`, `grader_detail`, `audit_scripts` (true or false) and `model_log` (a server URL) |
| `model_server` | the server to watch for losing the model: a URL, or `off` |
| `model_restart` | a command that restarts the model server (up to 1000 characters) |
| `keep` | keep the containers afterwards |
| `warden` | `{"enabled": false}` to skip the report (default on) |
| `reader` | `{"enabled": true}` to turn on the thinking reader (default off); see [control room](control-room.md) |
| `notes` | what this series changes (up to 2000 characters) |

The `agent` object depends on its `adapter`:

| `adapter` | other fields |
|---|---|
| `console` | `command`, `kit`, `allow`, `relay`, `env` (names only), `size` |
| `command` | `command`, `raw_prompt` |
| `openai-tools` | `endpoint`, `model`, `api_key_env` (the name of a variable), `max_steps` (default 200) |
| `noop`, `reference` | none |

See [agents and kits](agents-and-kits.md) for what these mean.

> [!WARNING]
> Never put a key in a preset. Put `NAME=value` in `~/.config/hypercube/control.env` and name only `NAME`, in
> `agent.env`, `api_key_env`, or as `$NAME` in a command.

## The gates

`preset check` runs these in order and prints one `NEXT:` line. A gate that does not apply is skipped.

| gate | what it checks |
|---|---|
| `shape` | the launch is valid: the same checks the control room makes on a new campaign |
| `agent` | an agent named by `ref` exists and is installed |
| `no-secrets` | no key or token is written into the preset |
| `named` | there is a harness and a model (given or read from the command), and no counter, round or date in the label or setup |
| `kit` | for a console preset with a kit: Docker answers and the kit image is built |
| `environment` | every variable it names is set here or in `control.env` |
| `model` | the model server it names on your machine or LAN answers (it notes a model name the server does not list) |
| `rooms` | every room exists, and added rooms are proven; naming none passes, to be chosen at launch |
| `acts` (`--smoke` only) | the agent ran a command or touched a file in the antechamber, with no harness or infrastructure error. Solving the room is not required |

A preset file you paste in is never rewritten: its check is kept in `local/presets/.checked/`. Editing a preset
makes its check stale.

| state | meaning |
|---|---|
| broken | the file cannot be read |
| unchecked | never checked, or the last check failed |
| stale | checked, then changed |
| checked | every gate on paper passes |
| proven | and it acted in the antechamber |

## Using an installed agent

An [installed agent](agents-and-kits.md#agent-files) can stand in for the adapter, command and kit:

```json
{
  "subject": {"harness": "pi", "model": "my-model"},
  "tasks": ["all"],
  "agent": {"ref": "pi", "args": {"thinking": "high"}},
  "diagnostics": {"model_log": "http://127.0.0.1:8080"}
}
```

- `agent` takes `ref` and `args` only.
- An agent that calls a model must reach it through the recorder, so give `diagnostics.model_log`.
- The `agent` gate fails until the agent is installed (`hypercube agent install pi --model-server <url>`), and a
  campaign refuses it the same way.
- From the command line: `preset save <name> --agent-ref pi --agent-arg thinking=high --model-log <url> ...`. The
  harness comes from the agent file.

## The launch bay

The launch bay is the control room's page for starting a campaign. Its top rack has two tabs.

![The launch bay: the preset rack, how the campaign runs, the command, the forecast and the seal](img/launch-bay.webp)

*The launch bay, shown with sample data.*

- **Presets**: launches saved by name, with live presets first. Choosing one lays it into the form. Each shows its
  state; a broken preset file cannot be loaded and links to the Dock. A preset that holds only a subject changes
  the subject and leaves the rooms and terms alone.
- **History**: what was really launched, newest first, with identical terms counted once. Choosing one lays its
  terms into the form again, so you can change one thing and launch.

"Save as preset" keeps everything but the note: subject, model line, rooms and terms. A loaded preset can be
updated, saved as new, renamed or deleted. A launch-bay preset name is letters, digits, spaces and `. , - _ + ( )`,
up to 64. No key is ever kept.

To open the page with something loaded, use `#/launch?preset=<name>` or `#/launch?clone=<campaign id>`. For the
API calls behind it, see the [control room's HTTP API](control-room.md#http-api).

## Presets on the Dock

The Dock is the control room's page where files arrive. Drop a preset file there, paste its text or choose one, and
it goes into the presets folder. Its gates on paper run at once. A name that is taken asks before replacing.

The Dock lists preset files and launch-bay presets together:

| button | what it does |
|---|---|
| **Check** | runs the gates on paper |
| **Prove it** | also sends the preset's agent into the antechamber once |
| **Load** | opens it in the launch bay |

More in [control room, the Dock](control-room.md#the-dock-dock).

## Live presets

A live preset is an in-room launch that the launch bay offers on whatever model your server has loaded at that
moment. They are yours, not the repository's. Start from
[the example file](examples/live-presets.json):

```bash
mkdir -p ~/.config/hypercube && cp docs/examples/live-presets.json ~/.config/hypercube/
```

```json
{
 "presets": [
  {
   "name": "pi on the local model",
   "harness": "pi",
   "kit": "pi",
   "command": "pi-room {prompt_file}",
   "model_server": "http://127.0.0.1:8080"
  }
 ]
}
```

Each entry of `presets`:

| field | required | meaning |
|---|---|---|
| `name` | yes | the preset's name, up to 64 characters |
| `harness` | yes | the subject's harness |
| `kit` | yes | the console kit |
| `command` | yes | the command that starts the agent |
| `model_server` | yes | the model server the recording pass-through calls, such as a llama.cpp server |
| `setup` | no | default `in-room` |
| `diagnostics` | no | `checkpoints`, `phases`, `grader_detail`, `audit_scripts`, each true or false |
| `follow` | no | the address of an application's settings, used to find the model server |

`follow` points at a document shaped like `{"settings": {"endpoint": {"baseUrl": ...}}}`, served by an application
whose local endpoint should be used instead of `model_server`. If it does not answer like that, or the endpoint's
`preset` is `cloud`, `model_server` is used.

- The model's name is read from the server each time the presets are listed, so the series is filed under the right
  model. The launch bay asks again when you load one.
- The file is read each time the presets are listed, so a change needs no restart.
- A bad entry is skipped, and the control room's log says why.
- A live launch runs 3 attempts per room with a 120x36 terminal; you choose the rooms.
- They are used from the launch bay. `hypercube preset list` shows them, but `campaign start --preset`,
  `preset check` and `preset delete` do not take them. To remove one, edit the file.
- Set `HC_KIT_SYNC_<KIT>` to refresh the kit when a series starts; see [reference](reference.md).

## Next
- [Campaigns](campaigns.md): start and compare series.
- [Agents and kits](agents-and-kits.md): build the kit a preset uses.
- [Control room](control-room.md): the launch bay, the Dock and the API.

---

← [Agents and kits](agents-and-kits.md) · [All the docs](README.md) · [Campaigns and experiments](campaigns.md) →
