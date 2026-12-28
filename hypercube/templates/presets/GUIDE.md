# Save and check a preset

A preset is a `hypercube campaign start` command saved under a name. It is one file in local/presets/ (or
HC_PRESETS_DIR), never tracked by git: <name>.json or <name>.yaml. Copy the file to another machine and it is a
preset there too.

Do the steps in order. After every command, do what its NEXT line says, and nothing else.

1. Save it: write the flags you would give `campaign start`, after `hypercube preset save <name>`:
   `hypercube preset save pi-local --agent-cmd 'pi -p "$(cat {prompt_file})"' --harness pi --model my-model`
   The name is letters, digits, dots and dashes. Never put a counter, a round or a date in it.
2. Check it: `hypercube preset check <name>`. Fix what the FAIL line names, the way the NEXT line says.
   Repeat until the last line says CHECKED.
3. Prove it: start the control room (`hypercube serve`) and run `hypercube preset check <name> --smoke`.
   The agent gets one attempt in the antechamber, room 0. The last line says PROVEN when it ran a command there.
4. Use it: `hypercube campaign start --preset <name>`. Anything you add overrides the preset:
   `hypercube campaign start --preset pi-local fix-failing-tests --repeat 3 --notes "what changed"`.

The gates, in order: shape (the launch is valid), agent, no-secrets, named (a harness and a model), kit (console
mode: the kit image is built), environment (the variables it names are set), model (its model server answers),
rooms; with --smoke, acts.

Rules that always hold:
- A key never goes in a preset. Put `NAME=value` in ~/.config/hypercube/control.env and name only NAME
  (`--agent-env NAME`, or `$NAME` in the command).
- A file you paste in is never rewritten. Its check is kept in local/presets/.checked/.
- Editing the file makes its check stale: check it again.

A whole preset file, local/presets/pi-local.json (the JSON `hypercube preset show pi-local` prints):

```json
{
 "subject": {"harness": "pi", "model": "my-model", "setup": []},
 "tasks": ["all"],
 "repeat": 3,
 "agent": {"adapter": "console", "command": "pi-room {prompt_file}", "kit": "pi"},
 "diagnostics": {"model_log": "http://127.0.0.1:8080"},
 "notes": "pi in the room against my own model server"
}
```

An installed agent (`hypercube agent list`) can stand in for the adapter, command and kit:
`"agent": {"ref": "pi", "args": {"thinking": "high"}}`. The gate `agent` fails until that agent is installed
(`hypercube agent install pi --model-server <url>`), and a campaign refuses it the same way.

Other commands: `hypercube preset list` (every preset and its state), `hypercube preset show <name>`,
`hypercube preset delete <name>`.
