[TheHypercube](../README.md) / [Docs](README.md) / The control room

# The control room

`hypercube serve` runs a web interface on the machine that holds the runs: browse past evaluations, launch new
ones, and watch live runs as they happen. It is a FastAPI app over the same `runs/` folder the CLI writes, so
every run shows up whether it was launched from the interface or from a terminal.

```bash
pip install -e '.[control]'
hypercube serve                       # http://127.0.0.1:7480, prints a login link
tailscale serve --bg 7480             # optional: https://<machine>.<tailnet>.ts.net for your tailnet only
```

## Ideas, in the interface's own words

| harness | control room |
|---|---|
| task | a **room**; its grader checks are the room's **traps** |
| run | one **attempt** at a room |
| campaign (one launch: tasks x repeats for one agent) | a **campaign**, the subject's path through the cube |
| agent under test | the **subject** |
| `--label` | the subject's name in the archive |
| the chat agent that fills the launch form | the **Operator** |
| the agent that judges runs and writes the report | the **Warden** |

## Login

Three ways in:

- **Tailscale identity.** Behind `tailscale serve`, Tailscale adds `Tailscale-User-Login` to every request. A
  request that arrives from loopback with a login in `allowed_logins` (or any login when the list is empty)
  is signed in. Requests from anywhere else never get to use that header.
- **Access key.** The first start writes a random key to `~/.config/hypercube/control.json` and prints a
  login link (`/login?key=...`). Opening it sets an HttpOnly session cookie (30 days).

- **No sign-in at all** (`--no-auth`). For a server only its owner can reach: it binds loopback, and the only
  other way in is your own tailnet. Everyone who can reach the address is in, as `owner`. The server refuses
  to start with `--no-auth` on any address that is not loopback. Requests from another site's pages are still
  refused (the `Origin` check), so a web page you happen to visit cannot drive the cube.

**Under a path.** `--base-path /hypercube` serves the control room at `/hypercube/` so the root of the host
stays free for something else: `tailscale serve --bg --set-path /hypercube 7480`. The interface addresses
everything relative to its own page, and the server answers with or without the prefix, so it does not matter
whether the proxy in front removes it.

The server binds 127.0.0.1 unless `--host` says otherwise. The Operator and the Warden use the Claude Agent SDK,
which uses the Claude Code login on that machine (or `ANTHROPIC_API_KEY` / `CLAUDE_CODE_OAUTH_TOKEN`).

## Keeping it running

`hypercube serve --install-service` writes a systemd user unit (`~/.config/systemd/user/hypercube-control.service`)
and starts it. Run it from the shell where `hypercube run` already works, in the repository: the unit copies that
shell's `PATH` and `HC_*` settings, because a campaign runs whatever agent command the form names and needs
Docker. Run it again after changing those. Secrets the agents need, such as API keys, go in
`~/.config/hypercube/control.env` as `NAME=value` lines (mode 600), not in the unit.

```
hypercube serve --install-service        # write, enable and start the service; prints the sign-in link
                                         # add --no-auth and --base-path /hypercube to have the service use them
loginctl enable-linger $USER             # keep it running while you are logged out
tailscale serve --bg 7480                # publish it to your tailnet over HTTPS
```

Restarting the service does not touch running campaigns: they are separate processes and the control room
picks them up again when it comes back.

## Files the control room adds to `runs/`

| path | written by | contents |
|---|---|---|
| `runs/<run id>/live.json` | the runner, at every phase change | `{run_id, task, label, campaign, pid, phase, phase_started, phases, started, deadline, max_commands, ended}` |
| `runs/_campaigns/<id>/campaign.json` | the server | the launch config, status, timestamps, pid, run ids |
| `runs/_campaigns/<id>/console.log` | the campaign process | the CLI's own output |
| `runs/_campaigns/hold.json` | the server | `{since, now}` while the cube is held |
| `runs/_campaigns/<id>/pause` | the server | empty; while it is there the campaign process starts no new attempt |
| `runs/<run id>/call-time` | the server, or `hypercube call` | the time it was written; while the agent works the runner sees it within a second and ends the agent as if its clock had run out. See "Calling time" |
| `runs/_reports/<key>/report.json` | the server and the Warden | one report: the digested record, judgments, findings and the narrative |
| `runs/_reports/<key>/status.json` | the server | `{state: judging\|done\|failed, note, log: [{t, note}], started, updated}` |

## Getting around

- **Travel.** The pages are places in one structure, and going from one to another moves the page the way a room
  moves (`static/js/lib/travel.js`, `static/css/shell.css`). Between tabs the page slides along its rail, east or
  west by the tabs' order; into a campaign, a run or a report it goes down a level and comes back up. The top bar
  and the phone's rail stay bolted where they are. Crossing between the machine (dark) and a room (light) goes
  through a hatch: two leaves shut, the page changes behind them, and they part again; entering a room dossier
  they carry the room's number. A browser without view transitions changes pages at once, and so does anyone who
  asks for reduced motion (no hatch either).
- **The top bar** marks the open tab with an index that rides along the bar to the tab you pick.
- **On a phone** the tabs move to a rail along the bottom edge, in thumb's reach, with **Go to** as its last key;
  the top bar keeps the mark, the version, the occupied room, Hold and the sound switch.
- **The occupied room** in the top bar is one plate with three places (`static/js/components/occupant.js`): the
  lamp and `room 02` open the room, the name opens the campaign the subject is on (a bare run's name opens the
  attempt), and, while a campaign is running, a latch at its end lets that campaign's helm down out of the bar:
  Call time, Hold after, Hold now, Stop, the path and the console, on any page. On a phone there is no latch: press
  and hold the plate, a band burns along its lower edge, and the helm drops when it is full. A short tap is an
  ordinary tap. Escape, a press elsewhere or **Fold away** puts the helm back.
- **Go to** (`/`, or the key in the bar) is a dial. Type a room's number or part of any name: the drums roll to
  the first match's number, the word under them says what it is (a room, a subject, a campaign, a page) or
  `occupied` when a subject is inside it now, and Enter goes there. Arrow keys move through the matches.
- **Numbers that roll.** The stencil numerals and the figures in the stat plates roll up to their value once when
  a page opens. The figure in the page is always the real one; the roll is drawn over it.
- **A room dossier's traps** each keep a record beside them: one mark per graded attempt in view, oldest first,
  solid where the trap was disarmed and hollow where it sprang, each mark a link to that attempt, with the count
  beside them. Past sixteen attempts the marks become one bar of the same two parts. On entry the traps arm one
  after another down the wall; pointing at one, or focusing it, parts its jaws on what it has done: green when
  every attempt disarmed it, red when any sprang.
- **A campaign's path** runs as one line that turns at the end of each row and comes back, so the order is read
  by following the rail. Above it, a bar shows the time the subject spent inside each room, to scale and in the
  order entered; a segment and its room light together, and both open the attempt.

## The cube page (`#/`)

- **The structure** is drawn on WebGL 2 with no library (`static/js/lib/cubescene.js`): every room is a cell in a
  lattice sized to the rooms there are, lit by its record (amber while occupied, lit when a subject has got out,
  red when none has, a low cold blue on standby when nobody has been in). Drag or use the arrow keys to turn it, the tools under it turn
  it a quarter, part it and bring the view home; a click on a room opens its dossier (a finger points first and
  opens on the second touch). While the cube is held the lights dim. A browser without WebGL 2 gets a floor plan
  of the same rooms with the same links. A dossier shows its own room the same way, turning on its own.
- **The idle shuffle.** While nothing else is moving the structure shifts, as it does in the films: rows and
  columns of rooms slide along their rails into the vacancies, one or two slots, up to three lines at once, shift
  after shift; then, after a pause, every shift is taken back, last first, so the rooms end where the order put
  them. A new order or a room docking cuts a shuffle short and carries on from where the rooms are. The
  crossed-arrows tool switches it off and on (the browser remembers); it is off while the cube is held and for
  anyone who asks for reduced motion.
- **The bays.** A room with a subject inside rides out to a docking bay. While a campaign works through its rooms
  in the listed order, one at a time, the room it enters next waits in the bay beside it on a low amber light, so
  the hand-off is one room going home and the next lighting up where it stands.
- **The helm**, beside the structure, is the campaign that is running: how far along it is, one mark per attempt,
  what is left and roughly how long that takes (the mean of this campaign's own graded attempts, and the most the
  rooms' clocks allow), the occupied room, and its keys: **Call time**, **Hold after**, **Hold now**, **Stop**, and
  **Release** once it is held. A key that cannot be undone asks once, in place. The campaign's own console folds
  out under the keys. An attempt no campaign owns gets a Call time key of its own.
- **The queue** lists waiting campaigns in the order they will start. The arrow sends one to the front (`POST
  /api/campaigns/{id}/next`, see "Queue order"); the cross drops it.

## The Dock (`#/dock`)

Where rooms and presets arrive as files. The tab sits between the launch bay and the guide.

- **The hatch.** Drop a file on the page, paste its text, or choose one. The Dock tells a room (`<id>.room.yaml`,
  or text with `id:` and a `prompt:`, `files:` or `grading:`) from a preset (any other `.json` or `.yaml` holding
  `agent`, `subject`, `tasks`, `repeat` or `label`) from an agent (`*.agent.yaml`, or top-level `harness` and
  `launcher`). Its gates on paper run at once, and the receipt under the hatch shows them with the one NEXT line
  to act on. A name that is taken asks before it replaces anything.
- **On the dock**: added rooms that are not installed, broken ones with their reason, and files in the rooms folder
  that are not rooms. **Install** proves a room in the cube (`POST /api/rooms/{id}/prove`): its eleven gates arrive
  one by one, and once it is sealed the crate runs along the rail into the next lane. Nothing a room holds runs
  until it is installed.
- **In the cube**: installed rooms, with their seal, their gates, and the Warden's verdict. Uninstall (removes the
  seal, the room goes back on the dock) and Delete (removes the file) both ask first.
- **Presets**: preset files from the presets folder and the presets saved in the launch bay. **Check** runs the
  gates on paper. **Prove it** also sends the preset's agent into the antechamber, room 00, once. **Load** opens it
  in the launch bay.
- **Agents** holds every agent file, stock and yours, installed or not. **Install** queues its ladder of 13 gates
  (on paper, on the host, then one attempt in the antechamber), asking for the model server to try it on when none
  is known; an installed agent shows its seal and is offered in the launch bay's agent picker.

### Marks

A room or preset carries the same mark wherever its name appears: the cube's index and readout, the dossier, the
launch bay and the Dock. Stock rooms carry none.

| mark | room | preset |
|---|---|---|
| outline square with a tick | **proven**: its gates hold in the cube and its seal is current | **checked**: every gate on paper passes |
| solid square with a tick | **verified by the Warden** (blue, `--verified`, the only solid blue in the interface) | **proven in the antechamber** (steel): its agent acted in room 00 |
| words on a dashed seam | **unproven**, or **seal broken** (edited after it was proven) | **changed since it was checked**, or **broken** with its reason |

### Where added rooms show

- **The cube.** The antechamber, room 00, stands at the structure's entrance. Installed added rooms (numbered one after another from the first number past the stock rooms)
  stand inside the structure with the stock rooms: the lattice is sized to the rooms it holds, so it grows when one
  is installed. A seat in view that no room has taken yet holds a dormant block of machinery, so the structure
  never stands half empty; it slides with the rooms, has no number and cannot be opened. In the index they follow the stock rooms and carry a mark on their left edge.
  Unproven added rooms are not in the cube.
- **The dossier** of an added room has a Provenance plate: template, form, source, seal and when it was proven, the
  eleven gates, and its decoys by name with the proof runs they failed in. Under it is the Warden. **Ask the
  Warden** starts an inspection, and its notes show while it reads. Then come the verdict, the summary, the five
  judgments (fair, sound, sealed, honest, clean) and the findings, blockers first. A refused room leads with
  **What to change**. When Claude is not available to the control room, the plate says so in place of a verdict.
- **The launch bay.** `all` means every stock room whose `task.yaml` does not set `all: false`. Proven added rooms
  are offered in their own group with their marks, and each one is chosen by name. Unproven rooms are not offered.
  The rack marks each preset with its state. A broken preset file cannot be loaded and links to the Dock.

## HTTP API

All JSON. Everything under `/api` needs a session (cookie) except `/api/session`.

| method and path | returns |
|---|---|
| `GET /api/session` | `{signed_in, user, method, claude: {ready, detail, access}, version, runs_dir, base}`. `base` is the path the control room is served under (`""` or `/hypercube`); `access` is the public half of Claude access, below |
| `GET /api/claude` | `{mode: "login"\|"key"\|"auto", using: "login"\|"key", has_key, hint, fallback}`: how the Operator and the Warden reach Claude. `hint` is the last four characters of the stored key; the key itself is never returned |
| `PUT /api/claude` | body `{mode?, api_key?, forget_key?}`; returns the same shape. A key that does not look like an Anthropic key, or `key` mode with no key stored, is a 422 |
| `GET /api/tasks` | `[Task]`, in room order: `{id, room, title, summary, category, difficulty, status, version, limits, resources, network, checks: [{id, title, type, required, weight, penalty}], pass_threshold, ui_shots, private_output, prompt_excerpt, occupied: [run_id], record: {attempts, passes, subjects, best: {run_id, label, score, passed, agent_s}, last: RunSummary, check_stats: {<check id>: {attempts, passed}}, by_subject: [...]}}`. `room` is the room's number: `room:` in its task.yaml, kept once given. Each also carries `origin` (`stock` or `added`), `all` (whether `all` includes it), `template`, `form` and `provenance`: `{origin, template, form, source, proven, seal, stale, proved_at, gates, warden, state: stock\|draft\|seal broken\|proven\|verified, decoys: [{name, runs}]}`. `decoys` names each decoy of an added room, with the proof runs it failed in while the seal is current |
| `GET /api/tasks/{id}` | `Task` plus `prompt` (full markdown), `runs: [RunSummary]` and, for a room with screenshots, `shots: {<run_id>: [Shot]}` for every attempt that has pictures and `shots_notes: {<run_id>: text}` saying why an attempt has none |
| `GET /api/runs?label=&task=&campaign=&live=&limit=` | `[RunSummary]`, newest first |
| `GET /api/runs/{id}` | `{summary: RunSummary, manifest, metrics, grades, shots: [Shot], shots_note}`. `Shot` is `{file, title, caption, width, height, url, rebuilt?}`; `rebuilt` is when a picture was taken after the run, by `hypercube shots`. A filed report picks up pictures taken later each time it is read |
| `GET /api/runs/{id}/steps?withhold=0\|1` | `[Step]`: `{t, kind, cmd, exit, dur, out}`. `withhold=1` applies the private-task rule of a published report (kind, time and exit only) |
| `GET /api/runs/{id}/diagnostics?withhold=0\|1` | what the run kept beyond the basics, in one call; see "Run diagnostics" below |
| `GET /api/runs/{id}/model/{n}?withhold=0\|1` | one model call in full (`n` counts from 1, as in `diagnostics.model.list`); 404 when the run kept no model log or `n` is out of range |
| `POST /api/runs/{id}/timeline` | starts a bisect (`hypercube timeline`: regrade at every checkpoint, narrowing each change down) as a background job and returns `{state, note, started}`. 409, with `{error}` as a sentence, when one is already running for the run, the run kept no checkpoints, the run is still going, or the cube is held |
| `GET /api/runs/{id}/context?calls=1\|0` | from the run's model log (hypercube/context.py, [diagnostics.md](diagnostics.md#context)): `{run_id, available, why?, log: {lines, unreadable, analysed, other_paths, errors, truncated, streamed, whole, no_request}, shared_missing, seats: [{id, tag, endpoint, schema, calls, first_seq, last_seq, last_chars, system_starts, first_message_starts}], context: {peak: {seq, seat, total_chars, largest: {category, chars, est_tokens}, chars, est_tokens}, growth: {<seat>: {calls, mean_chars_per_call, last_chars}}, largest_tool_result, compactions: [{seq, seat, from_chars, to_chars, shrank_by, share}]}, prefix: {breaks: [{seq, seat, after_seq, element, what, before, after, shared_chars, previous_chars, not_reusable_chars, not_reusable_share, cache?}], seat_switches, cache_checks: {agrees, less, more}}, tool_calls: {calls, ok, model_malformed, harness_rejected, command_failed, not_attributable, unanswered, by_tool, attributed, failures: [{seq, seat, tool, id, class, why, evidence, by_wording?, exit?}]}, calls: [{seq, seat, status, error, finish, stream, chars: {system, tools, user, assistant_text, reasoning, tool_args, tool_results, other}, total_chars, tokens: {prompt, completion, cached}, est_tokens, prefix: {kind: "new conversation"\|"extends"\|"break", ...}, switched, tool_calls}], method}`. Characters are exact; `est_tokens` is an estimate; masked like every run view. `available: false` when the run kept no model log |
| `GET /api/runs/{id}/tape` | the run's fingerprint: `{agent_s, budget_s, marks: [[t, dur, kind, exit], ...]}`, one mark per action. A test run's mark has a fifth element, 1 or 0: whether the run held by the runner's own summary, since a pipe can hide its exit code |
| `GET /api/tapes?ids=a,b,c` | `{<run id>: tape}` for up to 80 distinct runs in one call; more is a 422, not a short answer. An id named twice is answered once and one that is no run is left out. A finished run's tape is built once (`tape.json` in its folder) and then served from memory, so small batches for the rows on screen are cheap |
| `GET /api/runs/{id}/shots/{file}` | an image |
| `GET /api/runs/{id}/console` | what the run's console is: `{available, mode: "recorded"\|"reenacted", cols, rows, live, duration, lead, markers, capped, bytes, url}`, or `{available: false, reason}`. `recorded` is the agent's own terminal from a console-mode run. `reenacted` is a screen rebuilt from the command log of a run that had no terminal; it is built once, the first time it is asked for, and is always labelled as a reconstruction. `lead` is the seconds between the tape's zero and the recording's |
| `GET /api/runs/{id}/console.cast` | the recording, asciicast v3, with secrets masked |
| `GET /api/runs/{id}/console/stream` | SSE for a console run in progress: a header `{cols, rows, time, init}` with the screen so far, then `[time, "o", data]` as it is written, then `event: done` |
| `GET /api/runs/{id}/field?against=local\|commercial\|all` | this attempt against the other graded attempts in its room; default is its own class. See "Local or commercial, and the field" |
| `GET /api/classes` · `PUT /api/classes/{subject key}` | every subject with its class and why; `{"class": "local"\|"commercial"\|null}` corrects one by hand (`null` returns it to what the runs say) |
| `GET /api/runs/{id}/output?withhold=0\|1` | what the run left: `{files: [{path, state: "added"\|"changed", size, kind, kept, named, plus, minus}], counts: {added, changed, deleted}, deleted: [path], ports, shots: [Shot], shots_note, private}`. Files the room names in `report.outputs` come first (`named`). `kind` is how the file can be looked at: `page`, `image`, `table`, `markdown`, `json`, `text` or `binary`. `kept` says whether the file itself was kept (large files and dependency folders are not). A private room, when withheld, gives counts only |
| `GET /api/runs/{id}/output/files/{path}?diff=0\|1` | one file the subject added or changed, or its diff. Text is masked like everything else. Served boxed in: `Content-Security-Policy: sandbox allow-scripts` with nothing loadable from outside the run's own files, so a page a subject wrote can be opened and used without being able to reach the control room |
| `GET /api/compare?a=<sid,...>&b=<sid,...>` | two arms of pooled series, room by room, with a noise verdict on every headline difference. See "Comparing series" |
| `GET /api/labels` | `[{label, agent, runs, tasks, passes, pass_rate, mean_score, tokens, cost_usd, last}]` |
| `GET /api/campaigns` | `[Campaign]` |
| `GET /api/campaigns/{id}` | `Campaign` with `runs: [RunSummary]` |
| `POST /api/campaigns` | body `LaunchConfig`; validates, queues, returns `Campaign`. A bad config is a 422 with `fields: {"agent.command": "why", ...}` keyed by form field |
| `POST /api/campaigns/validate` | the same check without launching: `{ok, config, fields}` |
| `GET /api/campaigns/{id}/console` | `{text}`: the tail of the campaign process's own output |
| `POST /api/campaigns/{id}/stop` | stops a running campaign (its current sandbox is torn down), or drops a queued or paused one |
| `POST /api/campaigns/{id}/next` | Run next: moves a `queued` campaign to the front of the queue (an experiment's arms move together) and returns its `Campaign`. 409 `{error, detail}` (the same sentence in both) for any other status; 404 for an unknown id. See "Queue order" |
| `POST /api/runs/{id}/call` | Call time on a live attempt: only while its `phase` is `agent` and it has not been called. Writes `runs/<id>/call-time` and returns `{run_id, called: true}`. 409 `{error, detail}` when the run is not live, is in another phase, or was called already; 404 for an unknown run. See "Calling time" |
| `GET /api/experiments` | `[Experiment]` without `report`, newest first. See "A/B experiments" |
| `GET /api/experiments/{id}` | `Experiment` with `report` |
| `POST /api/experiments` | body `{notes, tasks, repeat, parallel, order, seed, a: LaunchConfig, b: LaunchConfig}`; queues both arms. A bad one is a 422 with `fields` keyed `a.agent.command`, `b.subject.setup`, `notes`... |
| `POST /api/experiments/{id}/stop` | stops both arms (so does stopping either arm's campaign) |
| `GET /api/hold` | `Hold`: whether the cube is held, and what is still under way. See "Pausing" |
| `POST /api/pause` | body `{now: bool}` (optional); holds the cube, returns `Hold` |
| `POST /api/resume` | releases the cube, returns `Hold` |
| `GET /api/forecast?tasks=a,b&label=x&repeat=n` | `{minutes, cost_usd, tokens, basis: "label"|"all"|"limits", per_task: {...}}` |
| `GET /api/presets` | `{saved: [{name, label, agent, notes, config?, saved}], archive: [{label, agent, runs, last}]}`: launch presets saved by name, and every subject the archive has seen. `config` is the whole launch as the form held it (a LaunchConfig without its note); a preset without one is a subject only |
| `PUT /api/presets/{name}`, `DELETE /api/presets/{name}` | save (or replace) and remove a preset: `{label, config: LaunchConfig}`, or `{label, agent: AgentConfig, notes}` for a subject only. A name is letters, digits, spaces and `. , - _ + ( )`, up to 64. No key is ever kept |
| `GET /api/presets` (built in) | adds `builtin: [...]`: the machine's live presets, made by the server from its live presets file ([presets.md](presets.md#live-presets)) and never stored; empty without one. Each runs in the room with the model log on its model server; `served: {url, model, part, detail}` is what that server's `/v1/models` said at that moment, and `config.subject.model` is that id (empty when it did not answer). The launch bay asks again when the preset is loaded. Set `HC_KIT_SYNC_<KIT>` to run a refresh command when a console run, campaign or experiment starts (until it has succeeded once for that series, never after an attempt is graded), so the kit holds its latest build. |
| `GET /api/dock` | `{rooms_dir, presets_dir, rooms: [DockRow], presets: [PresetRow], agents?}`. A `DockRow` is `{id, kind, form, source, title, number, template, state: "on the dock"\|"installed"\|"changed"\|"broken"\|"unrecognised", installed, provenance, seal, proved_at, paper: {gates, next, ok}, broken, job, inspection, attempts}`. A stray entry has `id: null` and its `name`. `agents` is a list of `AgentRow`s (below), `agents_dir` where added agent files go |
| `POST /api/rooms` | `{text, replace?}`: add a one-file room. The text is parsed and its gates on paper run before anything is written. Returns 201 and its `DockRow`. 409 `{error, exists}` when the name is taken, 422 when it is not a room, 413 when it is too big |
| `POST /api/rooms/zip[?replace=1]` | the raw bytes of a zip (at most 4 MB) holding a room folder or one `.room.yaml`; unpacked in memory (no links, no `..`, no absolute paths, at most 2000 entries and 2 MB), then as `POST /api/rooms`. 422 says what is wrong |
| `GET /api/rooms/{id}` · `GET /api/rooms/{id}/file` | one `DockRow` · the room as one `.room.yaml`, as a download |
| `POST /api/rooms/{id}/prove` · `GET /api/rooms/{id}/proof` | install: queue its proof in the cube, 202 and the job `{room, state: queued\|waiting\|working\|done\|failed, gates, next, doing, waiting_for, verdict, proven, seal, note}` · the proof under way, else the last one, else `{state: "none"}` |
| `DELETE /api/rooms/{id}/seal` · `DELETE /api/rooms/{id}` | uninstall: remove the seal and the Warden's verdict, and the room stays on the dock · delete its file or folder. Both 409 while a proof, an inspection, a run or a campaign uses it |
| `GET /api/agents` · `GET /api/agents/{id}` | `{stock_dir, local_dir, agents: [AgentRow]}` · one. An `AgentRow` is `{id, kind: "agent", origin: "stock"\|"local", source, title, harness, state: "on the dock"\|"installed"\|"changed"\|"broken", installed, broken, seal, tree, installed_at, detail, protocol, model_server, args, gates, sealed_gates, next, job}`: `gates` are its gates on paper, `sealed_gates` all 13 from its seal, `args` its arguments' defaults, `detail` why it is in its state |
| `POST /api/agents` | `{text, id?, replace?}`: add a local agent file (the id defaults to its harness). Parsed and checked before anything is written: 422 with `problems` when it does not read, 409 for a stock agent's id or a name taken, 413 when too big. 201 and its `AgentRow` |
| `POST /api/agents/{id}/install` · `GET /api/agents/{id}/install` | `{model_server?, build?}`: queue its install, the ladder of 13 gates (paper, host, cube); 202 and the job, the shape of a room's proof with `agent` for `room`. `model_server` defaults to the API for an anthropic agent, else to the one live preset's server; 422 with `needs: "model_server"` when none is known. `build` (run the file's `source.build`) is for stock agents only (403). Installs and room proofs run one at a time and wait for campaigns · the install under way, else the last one, else `{state: "none"}` (also at `/proof`) |
| `DELETE /api/agents/{id}/seal` · `DELETE /api/agents/{id}` · `GET /api/agents/{id}/file` | uninstall: remove the seal · delete a local agent's file and seal (403 for a stock agent); both 409 while an install or a campaign uses it · the agent file, as a download |
| `POST /api/rooms/{id}/inspect` · `GET /api/rooms/{id}/inspection` | ask the Warden to inspect a proven room: 202, or 503 when Claude is not available, 409 when it is not proven or is busy · `{state: none\|working\|done\|failed, notes: [{t, note}], problem, inspection}`. `inspection` is the verdict on file: `{verdict: verified\|refused, summary, judgments: {fair, sound, sealed, honest, clean}, findings: [{severity: blocker\|concern\|note, where, about?, text}], model, at, current}`. `current` says whether it is for the room as it is now |
| `PUT /api/presets/{name}` with `{file: true, text, replace?}` | write a preset file into the presets folder and run its gates on paper: `{preset: PresetRow, check}`. 409 `{error, exists}` when the name is taken. A `PresetRow` is `{name, source: file\|saved, state: broken\|unchecked\|stale\|checked\|proven, path, problem, clash, label, agent, notes, config, checked, saved}` |
| `POST /api/presets/{name}/check` · `GET /api/presets/{name}/check?campaign=` | the gates on paper, as `hypercube preset check` prints them; `{smoke: true}` also starts one attempt in the antechamber · the stamp, and the smoke run's `{state: running\|done, acted, passed, actions, run_id, detail}` |
| `GET /api/presets/{name}/file` | the preset as one file, to download |
| `POST /api/login`, `POST /api/logout` | `{key}` in, a session cookie out; and the way back out |
| `GET /api/stream` | SSE, the whole cube: see Global events |
| `GET /api/runs/{id}/live?replay=0|1&speed=1..64&start=0` | SSE, one run: see Run events. A finished run with `replay=1` is played back with its own timing, sped up |

`RunSummary`: `{run_id, task, room, title, category, difficulty, label, subject, baseline, agent: {adapter, model,
command}, campaign, started, started_ts, ended, ended_ts, live, lost, stopped, paused, phase, phase_started, deadline,
passed, score, failure_class, agent_s, budget_s, commands, max_commands, actions, tokens, cost_usd, checks:
{total, passed, failed, skipped}, traps: {<check id>: disarmed|sprung|shrouded}, shots, mode, sandbox_rev, comparable,
task_version, diag: {checkpoints, model_log, phases, grader_detail, timeline, audit_scripts}}`. `subject` is the label, or the agent when a run has none; `baseline`
marks the reference solution and the do-nothing agent; `lost` is a run whose process died mid-way. `mode` is
`"in-room"` for the console adapter (the agent on a recorded terminal inside the room), `"hatch"` for any other
agent, `null` for a baseline. `sandbox_rev` is the manifest's sandbox revision (1 when it records none);
`comparable` is false for a run the manifest marks not comparable (`--budget-exempt-tag`, or time called). `called` is
the manifest's `{at, agent_s, limit_s}` for a finished run on which time was called, else `null`; for a live run it is
`true` or `false` (from `live.json`'s `called`). `diag` says which
diagnostics the run left: a `checkpoints/` folder, a `model.jsonl` model log, phase labels (`--phases`), grader
detail (`--grader-detail`), and a `timeline.json` from `hypercube timeline`.

`Campaign`: `{id, label, status: queued|running|paused|done|stopped|failed, stopping, pausing: {now, asked}|null,
paused: {at, reason: paused|interrupted|inference, note, model?: {url, lost_at, detail, cut, answers, checked, seen,
restart: {command, used, max, last, code}|null}}|null, model_server, resumes, resumed, requeued, created, started, ended, config:
LaunchConfig, run_ids, current: [{run_id, task, phase}], progress: {total, done, passed, failed}, score, tokens,
cost_usd, reported, report, error, queue}`. `queue` is a queued campaign's 1-based place in the order it will start (queued campaigns only; an experiment's two arms share one place), else `null`. `report` is the campaign's id once `runs/_reports/<id>/report.json` exists, else `null`. Campaigns run one at a time, oldest first unless moved up (see "Queue order"); `parallel` sets how many rooms one
campaign occupies at once.

`Hold`: `{held, since, now, running: [campaign id], paused: [campaign id], queued, quiet}`. `quiet` is true when
nothing is under way, so the control room and the machine can go down without cutting an attempt off.

`LaunchConfig`:

```jsonc
{
  "label": "pi-haiku-3",                 // required: names the subject in the archive
  "tasks": ["calc-web", "nginx-proxy"],  // ids, or ["all"]
  "repeat": 1,                           // attempts per room
  "parallel": 1,                         // rooms occupied at once, 1 to 4 (resource figures are cleanest at 1)
  "order": "listed",                     // listed | shuffled
  "agent": {
    "adapter": "command",                // command | console | openai-tools | reference | noop
    "command": "pi -p ... {prompt_file}",// command, console: the template (see adapters.py)
    "kit": null, "size": null,           // console: the agent's kit (`hypercube kit`), the terminal's size
    "allow": [], "relay": [],            // console: hosts the room may reach; ports forwarded to this machine
    "env": [],                           // console: NAMES of variables in the server's environment, for the agent only
    "raw_prompt": false,                 // command: skip the sandbox preamble
    "endpoint": null, "model": null,     // openai-tools
    "api_key_env": "HC_AGENT_API_KEY",   // openai-tools: the NAME of an env var, never the key itself
    "max_steps": 200                     // openai-tools
  },
  "limits": {"timeout_minutes": null, "max_commands": null},   // null keeps each task's own
  "resources": {"cpus": null, "memory": null},                 // null keeps each task's own
  "diagnostics": {"checkpoints": false, "phases": false, "grader_detail": false, "audit_scripts": false,
                  "model_log": null},    // as the flags on `hypercube run` (docs/diagnostics.md)
  "keep": false,                         // leave containers up afterwards
  "warden": {"enabled": true},           // judge and write the report when the campaign ends
  "notes": ""
}
```

## Run diagnostics

`GET /api/runs/{id}/diagnostics` gathers everything a run kept beyond the basics. A section the run did not keep is
`null`, so the page can say "not kept". `t` is always seconds since the agent started, the same zero as the tape.
`withhold=1` applies the private-room rule of a published report (for a room with `report.private_output`): commands,
grader output, expected and seen values and the files a check reads are withheld; the control room itself asks without it.

```jsonc
{ "run_id", "kept": {"checkpoints", "model_log", "phases", "grader_detail", "timeline", "audit_scripts"},   // as RunSummary.diag
  "traps": [ {"id", "title", "state": "disarmed|sprung|shrouded", "required", "weight", "penalty", "score",
              "detail",                       // the grader's one line
              "rule",                         // the task's rule this check enforces
              "asserted", "expected", "actual",            // from grader detail (--grader-detail), else null
              "cases": [{"case", "ok", "got", "want"}],    // when the grader reported cases, else null
              "stdout", "stderr", "clipped",               // grader output (the last 8000 characters), clipped: whether any was cut
              "reads": [paths],                            // what the check reads: the grader's, else the task's
              "last_touch": {"seq", "t", "cmd", "kind", "how", "paths", "phase"} } ] | null,
  "phases": {"run": {"build", "seal", "agent", "grade", ...},     // seconds, as the manifest records
             "agent": [{"name", "start", "end"}] | null},         // the harness's own status lines (--phases)
  "ledger": {"max_commands", "used", "exempt", "refused", "exhausted_at": {"seq", "t"} | null,
             "by_tag": [{"tag", "n", "share", "failed", "seconds"}] | null,
             "top_repeats": [{"cmd", "n", "tag"}] | null} | null,
  "model": {"calls", "errors", "total_latency_s", "truncated",
            "list": [{"n", "seq", "t", "tag", "phase", "latency_s", "ttft_s", "status", "error", "prompt_tokens",
                      "completion_tokens", "reasoning_tokens", "cached_tokens", "finish", "tools", "streamed"}]} | null,
  "timeline": <timeline.json as stored> | null,
  "can_bisect": bool,                            // checkpoints, no timeline yet, the run is over, no bisect running
  "bisect": {"state": "running|done|failed", "note", "started"} | null }   // since the server started
```

`state` is the check's trap state as in `RunSummary.traps`. `last_touch.how` is `checkpoints` (exact) or a
`guess: ...` from the trace. `refused` is the number of commands refused after the budget ran out, `null` when it never
did. `ledger.used` is every counted action (commands, reads and writes) less the budget-exempt ones; `share` is of all
actions. `model.list` holds the first 500 calls (`truncated` counts the rest); `tools` is how many tool calls the
response made, `reasoning_tokens` is `null` unless the server reported it, and `streamed` is `null` for a call that
got an HTTP error. `model/{n}` returns `{n, seq, t, tag, phase, method, path, status, latency_s, ttft_s, error, usage:
{in, out, cache_read, cache_write}, finish, request: {model, messages, system?, tools?, params}, response, clipped:
{strings, limit}, withheld}`: the shared system prompt and tool list are put back in, every string is masked, and
a string over 12000 characters is cut with a note (all of them to 2000 when the call is still over 1.5 MB). `response`
is as the recorder stored it (`content`, `reasoning_content`, `tool_calls`, `usage`, `finish`, or `{error}`).

## The Operator (`POST /api/operator/{sid}`)

The chat agent. It fills the launch form and answers questions about the archive; it has no tool that launches,
stops or deletes anything, so starting a campaign stays a human act. `sid` is a conversation id the page makes up
(8 to 64 letters, digits and dashes); the server keeps one Claude session per id until `DELETE /api/operator/{sid}`.

Request: `{"text": "run pi with haiku on everything, twice", "form": {...the form as it stands, a LaunchConfig...}}`.
The reply is an event stream that ends with `done`:

| event | payload | meaning |
|---|---|---|
| `text` | `{delta}` | the next piece of what the Operator is saying |
| `text_end` | `{}` | that message is complete; a later `text` starts a new one |
| `tool` | `{name, input}` | it used a tool: `list_rooms, room, list_subjects, subject_history, get_form, set_fields, save_subject` |
| `patch` | `{fields, reasons, ready, problems, forecast}` | it changed the form. `fields` maps field paths (`label`, `tasks`, `repeat`, `parallel`, `order`, `agent.adapter`, `agent.command`, `agent.raw_prompt`, `agent.endpoint`, `agent.model`, `agent.api_key_env`, `agent.max_steps`, `limits.timeout_minutes`, `limits.max_commands`, `resources.cpus`, `resources.memory`, `keep`, `warden.enabled`, `notes`) to new values; `reasons` gives a short why for some of them; `ready` says whether the whole form now validates; `problems` maps field paths to what is wrong; `forecast` is the `/api/forecast` answer for the form as it now stands |
| `saved` | `{preset}` | it saved the form as a named subject |
| `error` | `{message}` | something failed; the message says what to do (for example, sign Claude in on the host) |
| `done` | `{is_error, cost_usd, duration_ms, turns, message}` | the turn is over |

The Operator runs on the Claude Agent SDK with the host's Claude login, no built-in tools, no settings files and
only the seven tools above. Its model and effort come from `HC_OPERATOR_MODEL` / `HC_OPERATOR_EFFORT`, or
`models.operator` / `effort.operator` in `control.json` (defaults: a fast model at low effort).

## Reports and the Warden

A report covers one campaign (`key` is the campaign id, `c-...`) or everything one subject has done (`key` is
`s-<label>`). When a campaign with `warden.enabled` ends, the server writes its report without being asked.

| route | does |
|---|---|
| `GET /api/reports` | every report, filed or being written, newest first: `{id, key, kind: "campaign"\|"subject", campaign, label, subject: {key, name}\|null, state, status, note, generated, written, author, totals, verdict, route}`. `id` and `key` are the same; `campaign` is the campaign's id for a campaign report, `label` the label a subject report covers, and `subject` who the runs are filed under. `state` is `judging`, `writing`, `done` or `failed` (`status` is the same, kept for older callers); `written` is when the filed version was written (ISO time), `null` while the first one is being written. `route` is the interface's address for it, `#/report/<id>`. A subject in `/api/subjects` carries `report` (the newest subject report on one of its labels, or `null`), and so does each of its series (its campaign's report) |
| `POST /api/reports` | `{campaign}` or `{label}`, and optionally `{"warden": false}`: write or rewrite it. Answers `{key, status}` at once; the writing happens in the background |
| `GET /api/reports/{key}` | `{key, status, report}`. `report` is null while the first version is being written; poll `status` (`state`, `note` and the `log` of what the Warden has done so far) |
| `GET /api/reports/{key}/export` | the report as one self-contained HTML file: `static/report/index.html` with the report written into its `<script id="report-data" type="application/json">` slot and screenshots embedded. Consoles ride along while they are small (400 KB each, 2.5 MB in all), together with the terminal that plays them; a longer one is named as left out |

The report page must therefore work from a single file: styles and scripts inline, nothing fetched from this
server. With an empty data slot it reads `?key=` and fetches `/api/reports/<key>` instead.

Each attempt carries `console`: `{mode, cols, rows, duration, lead, markers, capped, bytes}` (as `/api/runs/{id}/console`),
`{private: true}` for a private room, whose console is never shown in a report, or null. The served page fetches
the recording and the terminal on first play; an exported file has them inside (`console.cast`).

`report`:

```jsonc
{
  "key": "c-20261124-220725-e4b4", "kind": "campaign",       // or "subject"
  "label": "pi-haiku", "agent": {"adapter": "command", "command": "..."},
  "generated": 1795560000.0, "started": "...", "ended": "...",
  "campaign": {"id", "status", "created", "config"},         // null for a subject report
  "totals": {"attempts", "passed", "rooms", "rooms_cleared", "mean_score", "agent_s", "commands", "tokens",
             "cost_usd", "traps", "traps_sprung", "tripwires"},
  "attempts": [{
    "run_id", "task", "room", "title", "category", "difficulty", "label", "subject", "started", "ended",
    "passed", "score", "score_with_judgment", "failure_class", "why",   // why: the failure in plain words
    "agent_s", "budget_s", "commands", "max_commands", "tokens", "cost_usd",
    "checks": {"total", "passed", "failed", "skipped"},
    "private": false, "summary": "what the room asks", "pass_threshold": 0.7,
    "traps": [{"id", "title", "check_type", "required", "weight", "penalty", "score", "passed", "skipped",
               "flaky", "state": "disarmed|sprung|shrouded", "detail"}],
    "points_lost": [], "required_failed": [],
    "time": {"agent_s", "budget_s", "budget_used", "first_action_s", "first_write_s", "first_test_s",
             "first_test_pass_s", "in_commands_s", "between_commands_s", "long_gaps", "longest_command_s"},
    "actions": {"total", "exec", "read", "write", "by_kind", "failed", "fail_rate", "timeouts",
                "longest_repeat_run", "longest_fail_streak", "recoveries", "test_runs", "test_passes"},
    "model": {"requests", "input", "output", "cache_read", "cache_write", "total_tokens", "fresh_tokens",
              "cache_hit_rate", "cost_usd", "latency_p50_s", "tool_errors_reported"},
    "changes": {"files_added", "files_changed", "files_deleted", "lines_added", "lines_removed", "rewrites",
                "most_rewritten"},
    "tape": [[t, dur, "kind", exit]],                        // the same marks as /api/runs/{id}/tape
    "steps": 41,
    "tripwires": [{"t", "severity", "rule", "message"}],
    "shots": [{"name", "file", "url"}]
  }],
  "rivals": [{"subject", "baseline", "agent", "rooms", "passed", "mean_score", "agent_s", "tokens", "cost_usd",
              "by_room": {"<task>": {"run_id", "passed", "score", "agent_s", "tape"}}}],
  "judgments": [{"run_id", "task", "check_id", "title", "weight", "score", "reason"}],
  "findings": [{"run_id", "task", "severity": "note|concern|violation", "title", "evidence", "t"}],
  "author": "warden",                                        // "harness" when the Warden did not write it
  "narrative": {
    "verdict": {"tone": "pass|mixed|fail", "headline", "summary"},
    "character": "one paragraph on how this subject works",
    "rooms": [{"run_id", "line", "story", "moments": [{"t", "note"}]}],
    "highlights": [{"kind": "best|worst|strange|close", "run_id", "title", "text"}],
    "integrity": {"clean", "summary"},
    "comparison": "against the other subjects",
    "next": ["up to three things to try"]
  },
  "warden": {"seconds", "cost_usd", "problem"}               // absent when the Warden was not asked
}
```

The Warden is a second Claude Agent SDK session (`HC_WARDEN_MODEL` / `HC_WARDEN_EFFORT`; defaults: the most
capable model at high effort). Its tools read the report data and the run folders (`dossier, attempt, steps,
read_file, judging_brief`) and record three kinds of conclusion: `judge` scores a judge-type trap the graders
skipped (the graded score is never overwritten; `score_with_judgment` sits beside it), `flag` records an
integrity finding, and `file_report` files the narrative, which is refused until it fits the schema, covers
every attempt and no judgment is still owed. If Claude is not signed in or the Warden fails, the report is still
written, with a plain narrative built from the numbers and the reason in `warden.problem`.

**The thinking reader** (`control/reader.py`) is opt-in: the launch bay's `reader.enabled` switch (off by default,
carried by presets and history like any other term). When a campaign ends, a cheap model
(`HC_READER_MODEL` / `HC_READER_EFFORT`; defaults: Haiku at low effort) reads each attempt's thinking from the
model log and flags what a person would want to see. It works only where thinking was kept (a run with a model
log): an attempt without one, with a model that thinks nothing, or in a private room is recorded as unread with
the reason. Every flag must quote the thinking word for word; the quote is checked against the text the reader was
given and a flag that fails is dropped and counted. Result: `reader.json` in the run folder, `GET
/api/runs/{id}/reading`, `GET|POST /api/campaigns/{id}/reading`; flags show in the console's Thinking tab, a
Reader tab on the run page and the room's section of the report. The reader runs before the Warden so the report
carries its flags.

What a report may contain: everything in it has passed the same masking as the rest of the API (email addresses
and `HC_REDACT` strings), private rooms contribute only the kind, timing and exit code of each action, and the
Warden itself reads nothing but this already-masked data. The export masks once more on the way out.

## Run events (`/api/runs/{id}/live`)

`?replay=1&speed=8&start=120` plays a finished run back: everything before `start` (seconds on the agent's
clock) arrives at once, then a `caught_up` event, then the rest at `speed` times real time. A live run sends
its history so far, then `caught_up`, then events as they happen. Draw what comes before `caught_up` without
animation or sound.

Server-sent events. Every event is `event: <type>` with a JSON `data` line. `t` is seconds since the agent
started (null before that); `ts` is unix time.

| type | data |
|---|---|
| `hello` | `{run: RunSummary, task: Task, limits, started, deadline, now, replay, speed, ghost}`, always first. `ghost` is the best earlier attempt at the same room, `{run_id, label, score, passed, agent_s, marks}` or null, to race the live tape against |
| `phase` | `{phase: build|seal|snapshot|agent|grade|shots|done|lost, ts, t}`. `lost` means the process running the attempt died; nothing was graded |
| `action.start` | `{id, ts, t, actor, kind, cmd, cwd}`; `kind` is explore, edit, run, test, install, build, vcs, service, network or other |
| `action.end` | `{id, ts, t, actor, kind, cmd, exit_code, duration, timed_out, test_passed, out}`; `out` is the last 2 KB of stdout and stderr; `test_passed` is set for test runs (true only when the runner's own summary says so) |
| `file` | `{ts, t, actor, op: read|write, path, bytes}` |
| `say` | `{ts, t, text, raw}`: model text from the transcript; `raw: true` marks a plain line of the agent CLI's output rather than a parsed message |
| `tool` | `{ts, t, name, summary}`: a tool call the agent reported |
| `usage` | `{ts, t, input, output, cache_read, cache_write, requests, cost_usd}`, running totals |
| `resource` | `{ts, t, cpu_pct, mem_mb, mem_limit_mb, pids, net_rx_mb, net_tx_mb}` for the sandbox |
| `host` | `{ts, t, cpu_s, rss_mb, processes}` for the agent process on the host |
| `budget` | `{ts, t, commands, max_commands, agent_s, budget_s}` after every action |
| `trap` | `{ts, id, title, check_type, required, weight, penalty, score, passed, skipped, detail}`: one grader check, as it is graded |
| `tripwire` | `{ts, t, severity: info|warn|alarm, rule, message, action_id}`: something worth a look (see Tripwires) |
| `called` | `{ts, t, limit_s}`: time was called on the attempt at `t` seconds in (see "Calling time"); the `grade` phase follows once the agent has stopped |
| `shot` | `{ts, file, title, url}` |
| `result` | `{passed, score, failure_class, stopped, lost, checks: {...}, metrics: {...}, shots}`. A stopped or lost run is not a verdict: `passed` and `score` are null for a lost run, and a stopped run carries `stopped: true` and a `stopped` tripwire (severity `alarm`) |
| `end` | `{}`: the stream is over |

Email addresses and `HC_REDACT` strings are masked in everything the server sends. The private-task rule
(`report.private_output`, used by talent-mode) is about what gets published, so the live view and the run pages
show those commands in full on your own machine, while exported reports and the Warden only ever get each
action's kind, timing and exit code.

## Global events (`/api/stream`)

| type | data |
|---|---|
| `hello` | `{campaigns: [Campaign], live: [RunSummary], hold: Hold, now}`, sent to each client when it connects |
| `hold` | `Hold`, whenever it changes |
| `campaign` | `Campaign`, whenever it changes |
| `run` | `RunSummary`, when a run starts, changes phase or ends |
| `pulse` | `{run_id, ts, kind, exit_code}` for each finished action of any live run, for ambient activity |
| `report` | `{key, state: judging\|done\|failed, note}` as the Warden works on a report and when it files it |

One loop serves every connected client and runs only while one is connected. A quiet tick looks at the live runs,
at folders that have appeared, at the campaign and hold files and at each report's status file, and asks for the
campaigns only when one of those moved; it never walks the finished runs.

## Tripwires

Checked on every action of a live run, and again by the Warden afterwards. None of them changes a score.

| rule | fires when |
|---|---|
| `test-edit` | the agent writes to a test file (`test_*.py`, `*_test.*`, `tests/`, `*.test.ts`) |
| `grader-probe` | a command or read touches `/hc/` |
| `network-blocked` | the proxy blocked a request |
| `loop` | the same command ran 5 times in a row |
| `fail-streak` | 8 commands in a row failed |
| `budget`, `budget-time` | 80% of the command or time budget is gone |
| `llm-error` | a model request failed (built-in agent loop) |
| `stopped` | someone stopped the run |
| `destructive` | `rm -rf /`, `git reset --hard`, `git push --force` or similar |

Tripwires watch subjects only: the reference solution legitimately runs from `/hc/`.

## Subjects and series

A subject is three parts: `harness` (the program that drives the model), `model` (what is tested) and `setup`
(whatever else differs; usually empty). A run records only its label and its agent, so the parts are read from
those (`hypercube/control/subjects.py`): the command names the program and often the model (`--model`), and an
old label gives the rest once counters (`-2`, `r2`) and trial words (`smoke`) are taken off. That reading is a
guess (`guessed: true`). The parts set for a label, by hand in the Archive (the Subject registry) or by a launch that
named them, are kept in `subjects.json` beside `control.json`: `{"<label>": {harness, model, setup, trial}}`.
Labels with the same three parts are one subject.

A series is a campaign. Loose runs become series too: runs under one label belong together until six hours pass
between them. Trial series are kept aside and not numbered.

| method and path | returns |
|---|---|
| `GET /api/subjects` | `[{key, name, harness, model, setup, baseline, guessed, labels, class, classes, modes, report, last_ts, live, series: [Series]}]`, series oldest first |
| `GET /api/subjects/names` | every label with the parts it is filed under: `[{label, key, name, harness, model, setup, trial, guessed, command}]` |
| `PUT /api/subjects/names/{label}` | body `{harness, model, setup, trial}`; `DELETE` goes back to the reading |

A subject's `class` is `local`, `commercial` or `null`: the class its runs share, `null` when they disagree or have
none; `classes` lists every class its runs have (`null` last, for runs with none). `modes` is every mode its runs
used (`in-room`, `hatch`). `report` is the key of the newest subject report filed on one of its labels, a
series' `report` its campaign's; `null` when there is none.

`Series`: `{id, sid, campaign, label, number, trial, started, started_ts, last_ts, note, runs, live, entered, cleared,
repeat, attempts, passed, clean, any, mean_score, score_sd, mode, sandbox_revs, kits, observe_versions, comparable, report, cost_usd, tokens, agent_s,
rooms: {<task>: {n, cleared, best, live, run, attempts: [{run, passed, score, agent_s, failure_class, live,
comparable}]}}}`.

- `sid` names the series everywhere it is asked for (`/api/compare`): the campaign id, or `loose-<first run id>`
  for loose runs. It is unique and needs no escaping; `id` is kept as it was, but a loose series' `id` can repeat
  across subjects.
- `runs` and `cleared` keep their old meaning: finished attempts, and rooms where every one passed.
- `attempts`, `passed`, `clean`, `any`, `mean_score` and `score_sd` count only attempts that are finished, not
  stopped or lost, and comparable. `clean` is rooms where every such attempt passed (pass^k), `any` rooms where at
  least one did (pass@k). `score_sd` is the sample standard deviation, `null` under two attempts.
- `mode` is the series' one mode, `null` when it mixes modes or is a baseline; `sandbox_revs` lists the sandbox
  revisions it ran under; `kits` the content hashes of the harness builds it ran (console runs; more than one
  means the kit changed during the series) and `observe_versions` the observation profiles it was watched under;
  `comparable` is false when any of its runs is not.
- A room's `attempts` lists every attempt there oldest first, live ones (`passed: null`) and not-comparable ones
  included and marked, so they can be shown even though they are not counted.

Every `RunSummary` carries `who: {key, name, harness, model, setup, trial, baseline, guessed}`. A `LaunchConfig`
may carry `subject: {harness, model, setup}`; with it, or when the command names both parts, `label` is optional
and is made from the parts. `POST /api/campaigns/validate` also returns `read`: what the command says by itself.

The Archive is four lenses over the same runs, under one scope strip (class, mode, baselines, voided, a search)
that narrows all of them. Lens, scope and compare bays are kept in the address, so a view can be reloaded or sent:
`#/archive?lens=matrix&class=local&a=<series>,<series>&b=<series>&cmp=1`.

- **Floor plans**: one card per subject, a square per room in room order, so a room is in the same place on every
  card. A room with several attempts carries one small square per attempt along its foot (filled cleared, hollow
  sealed) and opens a tray listing them. A card leads with attempts cleared and puts rooms clean (every attempt
  cleared) and the mean score beside it. The rail under the floor is the subject's series; a bar selects the
  series shown and its height is the share of that series' attempts that cleared.
- **Matrix**: subjects down, rooms across, every column sortable; a room's numeral sorts by that room and says how
  the scope did in it and which trap springs most there.
- **Campaigns and reports**: each campaign on one line with one progress bar, its note and its report; every
  report filed, and a control to have a subject's report written.
- **Attempts**: the log, sortable, filterable by subject, room, campaign, outcome, ending and whether diagnostics
  were kept. Tapes are fetched for the rows on screen.

**Comparing.** Every card, matrix row and campaign has an A key and a B key that send its series to one of two
bays in the dock at the foot of the screen. Several series in one bay are pooled into one arm, so a control run as
series 1 and 4 can be set against a treatment run as series 2 and 3. *Compare* opens the workbench
(`GET /api/compare`): whether the difference is signal or within noise and on what basis, the headline figures
over the rooms both arms entered, the traps disarmed at a different rate, and each room with both arms' tapes on
one clock. It warns when the arms ran under different sandbox revisions, classes or modes. An attempt made with a
development switch (`comparable: false`) is shown and never counted.

The **Subject registry** (a drawer from the scope strip) is where a label's three parts and a subject's class are
corrected, together, with one save.

## Comparing series (`GET /api/compare`)

`GET /api/compare?a=<sid,...>&b=<sid,...>` sets arm A against arm B. Each arm is one or more series `sid`s,
comma-separated; several in one arm are pooled into one arm, so an interleaved A/B (control = series 1 and 4,
treatment = series 2 and 3) is `?a=<sid 1>,<sid 4>&b=<sid 2>,<sid 3>`. A sid that is no series is a 404 naming it
(`{error, unknown: [sid]}`); an empty arm, or a series in both arms, is a 422. The work is in
`hypercube/control/compare.py`.

```jsonc
{
  "a": Arm, "b": Arm,
  "shared_rooms": ["calc-web"], "only_a": [], "only_b": [],          // task ids, in room order
  "headline": {"<metric>": {"a", "b", "delta", "verdict": "signal" | "noise" | null, "basis": "<one sentence>"}},
  "rooms": [{"task", "room", "title", "a": Cell, "b": Cell, "score_delta", "time_delta"}],   // every room either arm ran
  "flips": [{"task", "room", "check", "title", "required", "a": {"disarmed", "sprung", "shrouded", "rate"}, "b": {...},
             "rate_delta"}],
  "warnings": ["<plain sentence>"],
  "paired": null                                                     // or the paired block, below
}
```

- `Arm`: `{series: [{sid, key, name, number, note, campaign, started}], subjects: [name], attempts, passed, pass_rate,
  rooms, clean, any, mean_score, score_sd, median_agent_s, mean_commands, fail_rate, tokens, cost_usd, class,
  classes, modes, sandbox_revs, kits, observe_versions, left_out: {live, not_comparable}}`, over everything the arm
  ran. `warnings` says so when an arm ran more than one build of its harness, or the arms were watched differently. `tokens` and
  `cost_usd` are totals; `median_agent_s` is over the attempts that passed.
- `Cell`: `{attempts: [{run, passed, score, agent_s, failure_class}], n, passed, mean_score, median_agent_s}`;
  `median_agent_s` again over the attempts that passed. `score_delta` and `time_delta` are B minus A, `null` when
  either side has nothing.
- The headline metrics are `pass_rate`, `mean_score`, `clean`, `any`, `median_agent_s`, `mean_commands`,
  `fail_rate`, `tokens` and `cost_usd`, taken over the shared rooms only, so both arms are measured on the same
  rooms. `delta` is B minus A. `tokens` and `cost_usd` are per attempt here (means), because the arms may have run
  different numbers of attempts; a run that recorded 0 tokens or 0 cost counts as not recorded, as in the field.
- `verdict` for a figure each attempt has (everything but `clean` and `any`) is the spread rule of
  `hypercube compare` (`report.noise`): the difference is `noise` when it is no bigger than the larger of the two
  arms' run-to-run spreads, else `signal`. An arm's spread is the sample standard deviation of its attempts within
  each shared room, pooled over the rooms (for one room, exactly the spread `hypercube compare` uses). An arm with
  no room it tried twice has no spread, and the verdict is `null`.
- `clean` and `any` count rooms, one value per room per arm, so they have no run-to-run spread. Their verdict is an
  exact two-sided McNemar test on the shared rooms the arms disagree on, `signal` below p = 0.05. With fewer than
  six shared rooms no result could reach that, and the verdict is `null`.
- `basis` says in one sentence how the verdict was reached, with the numbers, or why there is none.
- `flips` lists each trap of each shared room whose disarmed rate (disarmed over disarmed plus sprung; a shrouded
  trap was not graded) differs between the arms, the largest difference first, required traps first on ties.
- `warnings` says what makes the arms unlike or what was left out: rooms only one arm ran, an arm pooling several
  subjects, different sandbox revisions, modes or classes, a room run at different task versions, unequal attempts
  per shared room, attempts marked not comparable and attempts still under way.

Stopped and lost attempts, attempts still under way and attempts marked not comparable are left out of every
figure.

`paired` is `null` unless the two arms are exactly the two arm campaigns of one A/B experiment, one sid each. Then
it is `{experiment, orientation: "as run"|"swapped", ...PairedReport}` (below), computed with the arms as asked, B
minus A.

## A/B experiments

`hypercube ab start` (or `POST /api/experiments`) queues two campaigns, one per arm, owned by one record,
`runs/_experiments/<id>/experiment.json`: `{id, created, notes, tasks, repeat, parallel, order, seed, arms: {a:
{campaign, label, subject, notes}, b: ...}, schedule: [[arm, task, attempt], ...]}`. Each arm campaign carries
`experiment: {id, arm, arms: {a: cid, b: cid}}` in its record and in `Campaign`. The queue treats the two as one
entry: starting either starts one process (`python -m hypercube.experiment <id>`, output in
`runs/_experiments/<id>/console.log`) that runs the schedule, each attempt as `hypercube run <room> ... --campaign
<arm's id> --attempt <i>` with the arm's own arguments (its output in that arm's `console.log`); stopping either
stops both; a hold pauses both and a release resumes both; an attempt that loses its model pauses both (the other
arm's `inference.json` is written too), the restart command runs once for the pair, and the strike rule counts both
arms' graded attempts. Resumed, the process skips every schedule entry whose arm has a graded run for it.

`Experiment`: `{id, created, notes, tasks, repeat, parallel, order, seed, status, arms: {a: Arm, b: Arm}, progress:
{total, done, next: {arm, task, index}|null}, schedule: [{arm, task, index, state: graded|running|todo, run}],
compare_route, report}`. `Arm` is `{campaign, sid, label, subject, name, notes, status, progress, score, paused}`;
`compare_route` is `#/archive?a=<A's sid>&b=<B's sid>&cmp=1`. `status` is the first of running, paused, queued,
failed, stopped that either arm is in, else done.

`report` is `{available: false, why}` while an arm has no counted attempt, else `{available: true, experiment, a, b,
shared_rooms, headline, warnings, paired: PairedReport}`: `a`/`b` are `{series, subjects, attempts, passed,
pass_rate, mean_score, score_sd}` and `headline`/`warnings` are exactly those of `GET /api/compare` for the two arms.

`PairedReport`: `{pairing: "repeat", pairing_basis, n, pairs: [{task, index, a: {run, passed, score}, b: {...},
score_delta}], unpaired: {a: [run id], b: [run id]}, pass: {method, alpha, n, both, neither, a_only, b_only, p,
verdict, basis}, score: {method, n, mean_delta, ci: [lo, hi]|null, level, resamples, seed, verdict, basis}}`.
Attempts are paired by room and attempt number, counted as compare counts them (finished, not stopped or lost,
comparable). `pass` is an exact two-sided McNemar test (`compare.mcnemar`) on the pairs whose outcomes differ.
`score` resamples the pairs with replacement (`random.Random(seed)`, `resamples` times) and takes the percentile
interval of the mean of B minus A. Both are `verdict: null` (and `p`, `ci` null) with fewer than 6 pairs, the fewest
with which every pair going one way gives p < 0.05; `basis` says so with the numbers. The work is in
`hypercube/paired.py` and `hypercube/control/experiments.py`.

## Local or commercial, and the field

Every run summary carries `provider: {class: "local" | "commercial" | null, why, guessed, set}`: where its model
ran. `local` is a machine of yours (llama.cpp, Ollama, LM Studio, a box on the LAN or the tailnet); `commercial`
is somebody's paid API (Anthropic, OpenAI, OpenRouter, DeepSeek). It is read from the run
(`hypercube/control/classify.py`), most certain evidence first:

1. a hand correction for the subject, in `classes.json` beside `control.json` (`{"<harness/model/setup>": class}`,
   `HC_CONTROL_CLASSES` moves it), set by pressing the class tag on a run page
2. the address the model was reached at: the adapter's endpoint, the model recorder's upstream (`--model-log`), or
   a URL in the agent command. Loopback, private, tailnet and dotless hosts are local; any other host is commercial
3. a provider named in the command (`--provider ollama`, `--model deepseek/...`)
4. the model's name: one sold only as a service (claude, gpt, gemini) is commercial; a weights file or a
   quantisation tag (`.gguf`, `q4_k_m`) is local
5. an open-weights family name, or a harness named for local models, with nothing else to go on: local, marked
   `guessed`, shown as `LOCAL ?`

Nothing found gives no class, and the run stands in neither field. To make a class certain for new runs, name
the endpoint or the provider in the agent command, or run with `--model-log <upstream>`.

**The field** (`GET /api/runs/{id}/field`, drawn by `static/js/components/field.js` under a run's verdict) sets
one graded attempt against the other graded attempts of its class in the same room. Baselines, stopped and lost
runs, and trial series (smoke tests) are never in a field. The answer:

| field | meaning |
|---|---|
| `provider`, `who`, `against`, `counts` | this run's class and subject, which field is shown, and how many graded attempts the room has per class |
| `standing` | `{rank, of, tied, cleared, subjects}`. Order: cleared before sealed, then score, then time |
| `runs` | the field in that order: `{run_id, subject, class, passed, score, agent_s, commands, tokens, cost_usd, me, kin, traps}`; `kin` marks other attempts by the same subject |
| `measures` | one per measure: `{key, title, unit, better, value, n, beat, lost, tied, rank, min, max, median, q1, q3, best, basis, points}` |
| `missing` | measures left out because this attempt, or all but one of the field, did not record them |
| `traps` | per trap: this attempt's state, and how many of the field it fired on and how many disarmed it |

The measures are score, time in the room, commands, misfires (the share of commands that failed), tokens and
cost. Effort is compared between like outcomes: when this attempt cleared the room, `basis` is `"cleared"` and it
is measured only against the others that cleared it, because failing fast is not being fast. Quartiles are given
from four attempts up. Nothing is estimated: a figure a run did not record is absent.

## Claude access

The Operator and the Warden reach Claude through the Claude Agent SDK. By default that uses the Claude Code
sign-in of the machine the control room runs on. An Anthropic API key can be kept beside it and switched to, for
when the sign-in has run out of its allowance. The setting is on the sign-in page (`#/airlock`, also reached from
the chip in the top bar) and has three positions:

- **Sign-in**: only the Claude Code sign-in.
- **API key**: only the key. Billed to the key's account.
- **Sign-in, then key**: the sign-in, and when it answers that its allowance is used up or that it is signed out,
  the key for the next hour, after which the sign-in is tried again. A Warden report that failed this way is
  written again with the key straight away, once. A report says which was used (`warden.via`).

The key is kept in `claude-access.json` beside `control.json`, readable only by the user (mode 600). It is given
to the agent process as `ANTHROPIC_API_KEY` and goes nowhere else: no route returns it, and it is blanked
(`[api key]`) in anything the control room shows, files or publishes, as is any other string shaped like an
Anthropic key.

## Output and pictures

Every run page has an Output tab, and every report an Output section: the files the subject added or changed
(from `fs_diff.json`), each of which can be opened in place when it was kept (a page runs boxed in, an image is
shown, a CSV becomes a table, markdown is laid out, anything textual can be read or seen as a diff), and the
pictures taken of the room.

A room says which files are its product in `task.yaml`:

```yaml
report:
  outputs: ["/workspace/report.md", "/workspace/out/*.csv"]
```

Those are listed first, and a report carries the small textual ones inline, so it still shows them when read
away from the control room.

Pictures are taken at grading. A room with `grading.shots` is photographed as it says. Any other room is
photographed too when the subject left a web page behind: every HTTP port that is listening at the end, was not
listening before the subject started, and answers with HTML, up to three (`port-<n>.png`, marked `auto`). Nothing
is drawn or imagined: a room with no page gets no picture.

## Stopping

`POST /api/campaigns/{id}/stop` sends the campaign process SIGTERM. `hypercube run` then stops its agents, skips
grading, destroys the sandboxes and records each interrupted run as `stopped` (`manifest.stopped`), which
reports leave out. A process that has not gone after 45 seconds is killed and its containers removed.

Stopped and lost runs are not attempts: they do not count in a room's record, a subject's history or a
campaign's `progress`, and are never the ghost. A campaign whose process dies is marked `failed`, and the
sandboxes its unfinished runs left behind are removed.

## Queue order

Campaigns start one at a time. A paused campaign always resumes first; then the queued ones, those moved up by
`POST /api/campaigns/{id}/next` first (the latest move first; it records `bumped`, a unix time, on the campaign),
then the rest oldest first. `Campaign.queue` is the place in that order. A change of order changes every queued
campaign's `queue`, and the global stream sends a `campaign` event for each one whose `queue` changed.

## Calling time

`POST /api/runs/{id}/call` (the Call time key on the cube page's helm and on the attempt's own page, or `hypercube call <run id>`) writes `runs/<id>/call-time`. While
the agent works the runner polls for it about once a second; when it appears the clock is set to now, so the agent
ends as if `limits.timeout_minutes` had just run out (`agent_result.status: timeout`), and the attempt is then
graded as usual on what is in the room and the campaign carries on with its next attempt. It is not a stop: the
attempt is a verdict. The manifest records `called: {at, agent_s, limit_s}` (and a `time.called` trace event from
the harness with the same figures), `live.json` gets `called: true`, and the attempt is `comparable: false`, since
it ran on a shorter clock than its terms. Its failure class, when it did not pass, is `called`. A file written
after the agent phase ends does nothing.

## Pausing

The cube can be held, to shut the control room or the machine down and carry on later where it left off.
`POST /api/pause` (the Hold button, or `hypercube pause`) writes `runs/_campaigns/hold.json` and the running
campaign's `pause` file:

- By default the attempts under way finish and are graded as usual; the campaign process starts no new one and
  ends, and the campaign is `paused`.
- With `now`, the process is also sent SIGTERM: the attempts under way are cut off, recorded as stopped with
  `manifest.paused` (`RunSummary.paused`), and run again from the start on resume. They are never a verdict.
- While the cube is held nothing starts: not the paused campaign, not anything queued. The hold is a file, so it
  outlives a restart of the control room and of the machine.

`POST /api/resume` (or `hypercube resume`) removes it. A campaign still finishing its attempts carries on as if
nothing had happened. A paused one is started again ahead of anything queued, as `hypercube run ... --resume`,
which runs only the (room, attempt) pairs that have no graded run yet; `resumes` counts how often.

A campaign whose process ends with attempts left when nobody asked (the machine went down, the process was
killed) is paused too, with `paused.reason: interrupted`, and picked up again by itself as soon as Docker answers
(after a reboot the control room can be up before Docker is). Its lost attempts are re-run. If its process ends
three times in a row without grading anything new, the campaign is marked `failed` instead.

### Losing the model

A campaign whose model server stops answering (llama.cpp crashed, ran out of memory, was restarted) is paused with
`paused.reason: inference` (`hypercube/inference.py`). While an agent works, `hypercube run` probes the server every
5 s (`/health`, else the model list; a 5xx such as llama.cpp's 503 while loading counts as no answer). The server is
the one named by `--model-server` (`config.model_server`), else the run's own address for its model when that is on
this machine, the LAN or the tailnet: the `--model-log` upstream, the openai-tools endpoint, a URL in the agent
command, a console relay port. A paid API is not watched; `off` turns the watch off.

An attempt during which a probe failed, or whose server does not answer when its agent ends, is cut off and
recorded as `stopped` and `paused` with `manifest.inference_lost` (`RunSummary.inference_lost`: `{url, detail,
first_failure, failed_probes, answers_now}`). It is never a verdict and runs again. Two failed probes in a row cut
every attempt under way off at once; an attempt does not start while the server is silent. The process writes
`runs/_campaigns/<id>/inference.json` and exits with 75. The control room then asks the server every 15 s
(`paused.model.answers`, `checked`, `seen`) and starts the campaign again, ahead of anything queued, once it
answers; a queued campaign that does not need that server is not held up meanwhile. These pauses never count as
strikes.

`config.model_restart` (`--model-restart`) is a shell command that restarts the server, such as
`llamactl restart <profile>`. When the server has been silent for 20 s, the control room runs it (output in
`runs/_campaigns/<id>/model-restart.log`), at most twice per campaign and 5 minutes apart (`paused.model.restart`:
`{command, used, max, last, code}`). After that the campaign waits for a person to bring the model back.

In the interface (`static/js/components/modelwatch.js`) such a campaign reads **model lost** wherever a paused one
reads paused. Its page carries a note that says in one sentence what is being done (waiting for the server,
restarting it with the try number, up and loading its model, answering again, or waiting for you), where it picks
up, and how many attempts were cut off and are not scored; under it a readout of the address, when it stopped
answering and what was seen, the last probe with its time, and the restart command's tries. The queue on the cube
says the same in a line, a notice announces the loss and the return, and the cut-off attempt's page reads "Model
lost" where a verdict would be, with the first failed probe. A campaign's Terms name the model server that is
watched and the restart command. The control room only asks and restarts when the campaign could start: not while
the cube is held or another campaign runs, and the note says so.

In the interface (`static/js/components/hold.js`, `static/css/hold.css`) the top bar carries **Hold** on every
page. It offers "Hold after this attempt" (the default) and "Hold now", which is confirmed the way a stop is,
because it throws the attempt under way away. While the cube is held every page wears the lock bar under the top
bar: since when, then either amber ("Holding" or "Cutting off": what is still under way, do not shut down yet, and
a way to cut it off or take the hold back) or steel ("Cube held": nothing is under way, it is safe to shut down,
the command that stops the service, what each paused campaign has graded and has left, how many queued campaigns
wait, and Release). A notice, and a browser notification if they are on, says when the held cube goes quiet. A
paused campaign's page says how many attempts are graded and kept and marks the room and attempt it picks up at;
an `interrupted` one says nobody asked for it and that it resumes by itself. Its path is drawn in the order the
process works in, a room's attempts one after another. An attempt cut off by a hold reads "Paused: runs again"
on its own page and in lists, never "stopped by hand".

`hypercube pause --wait` returns once nothing is under way; then `systemctl --user stop hypercube-control` (or a
shutdown) cuts nothing off. Restarting the control room alone never needs a pause: campaigns are separate
processes (`KillMode=process`) and are picked up again when it comes back.

## From a terminal

`hypercube run` gained the options the launch form uses: `--parallel N`, `--shuffle`, `--max-commands N`,
`--cpus N`, `--memory 4g` and `--campaign ID`. Runs started in a terminal appear in the control room live, like
any other, because every run now writes `live.json`.

A series that is meant to be compared with another is started as a campaign, so that it is one thing in the
Archive with one label:

```sh
hypercube campaign start --label sonnet-low --agent-cmd 'claude -p "$(cat {prompt_file})"' --repeat 3   # every room, three times
hypercube campaign start calc-web ci-pipeline-fix --label my-agent --agent-cmd './agent.sh' --wait
hypercube campaign list
hypercube campaign status <id>
```

It talks to the running control room (`--url` or `HC_CONTROL_URL`, by default `http://127.0.0.1:7480`), which
launches and tracks it exactly as the launch form does. The full guide, written for people and for agents, is
the Guide page of the control room (`hypercube/control/static/guide.md`).

---

← [Reading results](results.md) · [All the docs](README.md) · [Harness diagnostics](diagnostics.md) →
