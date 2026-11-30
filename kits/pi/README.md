# The pi kit

pi inside a room: `--agent console --agent-kit pi --agent-cmd 'pi-room {prompt_file}' --model-log <url>`
(a second argument sets the thinking level; the default is `xhigh`).

- `bin/pi-room` writes pi's configuration for the room's model and starts it headless.
- `lib/pi-room-run.mjs` runs pi in JSON mode and prints the prompt, thinking, replies, tool calls and their output
  to the terminal as they happen, so the console fills while the agent works. Tool output is cut to its first and
  last lines (the run's record keeps the commands; the model log keeps every call). It exits as pi does, and with
  1 when the last reply ended in an error, an abort or the output token limit.

## Building

```bash
HYPERCUBE=.venv/bin/hypercube kits/pi/build.sh          # hypercube/kit-pi:latest
HYPERCUBE=.venv/bin/hypercube kits/pi/build.sh pi-trial # another name, to try a change beside it
```

The runtime is not in the repo. `PI_KIT_SRC` (default `~/.cache/hypercube/kit-src/pi`) holds:

- `node/`: an official nodejs.org linux-x64 build (v26.13.1), plus `node/extra-lib/libatomic.so.1`, which the launcher
  puts on LD_LIBRARY_PATH;
- `pi/`: pi 1.6.0's install folder (`package.json`, `package-lock.json`, `node_modules/`), where
  `pi/node_modules/@earendil-works/pi-coding-agent` is the agent;
- `VERSION`: one line saying what was packaged.
