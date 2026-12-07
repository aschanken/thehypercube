# The pi kit

pi inside a room: `--agent console --agent-kit pi --agent-cmd 'pi-room {prompt_file}' --model-log <url>`
(a second argument sets the thinking level; the default is `xhigh`).

- `bin/pi-room` writes pi's configuration for the room's model, enables Pi's built-in `ls`, `grep`, and `find` tools, configures llama.cpp `thinking_budget_tokens` (`PI_ROOM_THINK_BUDGET`, default `8192`), reads context size from `PI_ROOM_CTX` / `HC_MODEL_CTX` (default `98304`) and `PI_ROOM_MAX_TOKENS` (default `32768`), installs `lib/APPEND_SYSTEM.md` (general incremental-deliverable and cgroup-awareness rules; `PI_ROOM_NO_PROMPT_HYGIENE=1` to omit), loads `lib/pi-room-guard.mjs` (default `300`s `bash` timeout via `PI_ROOM_BASH_TIMEOUT`, `0` to disable; low-effort compaction via `PI_ROOM_COMPACT_THINKING`, `0` to disable; appends elapsed wall-clock and cgroup CPU/RAM quota annotations to `bash`/`write`/`edit` tool results via `PI_ROOM_TELEMETRY=1`, `0` to disable), and starts it headless.
- `lib/pi-room-run.mjs` runs pi in JSON mode and prints the prompt, thinking, replies, tool calls and their output
  to the terminal as they happen, so the console fills while the agent works. Tool output is cut to its first and
  last lines (the run's record keeps the commands; the model log keeps every call). It exits as pi does, and with
  1 when the last reply ended in an error, an abort or the output token limit.

## Building

From the repository's folder, on linux x86_64 with `curl`, Docker and `libatomic1` installed:

```bash
kits/pi/fetch.sh                                        # once: the runtime, about 330 MB unpacked
HYPERCUBE=.venv/bin/hypercube kits/pi/build.sh          # hypercube/kit-pi:latest
HYPERCUBE=.venv/bin/hypercube kits/pi/build.sh pi-trial # another name, to try a change beside it
```

The runtime is not in the repository. `fetch.sh` puts it in `PI_KIT_SRC` (default
`~/.cache/hypercube/kit-src/pi`) and never writes over one that is there:

- `node/`: the official nodejs.org linux-x64 build, its checksum pinned in `fetch.sh`, plus this machine's
  `libatomic.so.1` in `node/extra-lib/`, which the launcher puts on `LD_LIBRARY_PATH`, alongside pinned static musl `rg`
  (`16.0.0`) and `fd` (`v10.5.2`) binaries fetched by `fetch.sh`;
- `pi/`: pi, installed with `npm ci --ignore-scripts` from `runtime/package-lock.json`;
- `VERSION`: one line saying what was fetched.

To move to a newer pi, replace `runtime/package.json` and `runtime/package-lock.json` (every package in the lockfile
needs its `integrity`), remove the old runtime, fetch and build.
