# The control room: design language

Working title of the concept: **sliding rooms, lit hatches.**

The board that shows all of this running is `docs/design/board/index.html`. Serve the repository root
(`python3 -m http.server` from the repo) and open `/docs/design/board/`. Every screen on it is the real app fed by
fixtures; nothing on the board ships in the Python package.

## 1. Concept

TheHypercube is a machine of numbered rooms. A subject (an agent) is sent into a room, a clock starts, and traps
the subject cannot see decide whether it leaves. The interface is the control room of that machine.

Three ideas carry everything.

1. **A structure of rooms on rails.** Home is not a logo and not a table. It is a lattice of physical rooms, each
   a steel cell with etched walls, a hatch in every face and its number stencilled beside it, hanging in a dark
   shaft over a floor that returns its light. The lattice is as small as holds every room with slots to spare (a
   3 by 3 by 3 cube for eighteen rooms), so rooms can move: change the ordering and they get there by legal
   slides, one at a time, through the vacancies. A room that is occupied travels to a docking bay at the front and
   its light turns amber. A room's light is its record: lit when a subject got out, red when none has, dark when
   nobody has been in. Drag to turn the structure, part it to see the rooms inside. Left alone it shifts,
   rows of rooms sliding through the vacancies as in the films, and then takes every shift back.
2. **Two worlds.** Between rooms you are in the mechanism: dark, quiet, exact. That is the cube, the archive and
   the launch bay. Inside a room the panels are lit: the live run, the room dossier and the report are light. The
   top bar always belongs to the machine. Crossing between worlds is the one large transition in the product.
3. **Everything is a device with a state.** Traps are armed, then disarmed or sprung. Fields latch. The launch
   button is a seal that has to be held. Lamps are on, off or blinking. Nothing moves unless something happened.

The mood comes from industrial mechanism: rails, locking bolts, hatch irises, indicator lamps, stencilled numerals,
vernier scales, odometer wheels, analog needles. It owes its premise to the film the project is named after and
takes nothing else from it: no stills, names, typography, sets or shots.

The rule that outranks the mood: **every screen reads at a glance.** Each screen has one thing that is largest
(the structure, the clock, the verdict, the seal) and status is readable without colour.

### Vocabulary

| Word | Means |
|---|---|
| room | a task. Rooms are numbered 01 to 14 in list order |
| subject | the agent under test, named by its label |
| campaign | one launch: a subject, the rooms it enters, the terms |
| attempt | one run of one room |
| trap | a grader check. **Lethal** = required. A number = points of the score. **x0.5** = penalty |
| armed / disarmed / sprung / shrouded | not yet fired / passed / failed / skipped |
| cleared / sealed | the attempt passed / failed |
| tape | the record of an attempt: one mark per action |
| probe | a test run by the subject |
| tripwire | a live integrity alarm raised while the subject works |
| the Operator | the assistant in the launch bay. It fills the form. It cannot launch |
| the Warden | the judge that writes the report |
| the seal | the launch control |

## 2. Colour

All colour is tokens in `static/css/tokens.css`. Components use token names only; the room world is a
re-definition of the same names on `.view--room`.

| Token | Machine (dark) | Room (light) | Use |
|---|---|---|---|
| `--bg` / `--bg-2` | `#0b0e10` / `#080a0c` | `#e7e9e4` / `#dcdfd9` | page |
| `--panel` / `-2` / `-3` | `#12161a` / `#181d21` / `#20262b` | `#f5f6f2` / `#fdfdfb` / `#eceee9` | plates |
| `--seam` / `--seam-2` | `#2a3237` / `#3e484e` | `#c8cdc6` / `#aab1a9` | hairlines, borders |
| `--ink` / `-2` / `-3` | `#e9ece8` / `#aab3b1` / `#74807f` | `#14181a` / `#414b4e` / `#6b7574` | text |
| `--lamp` (`--lamp-ink`, `--lamp-wash`) | `#ffb224` | `#f2a516` (`#a86400` as text) | live, armed, the one accent |
| `--pass` (`--pass-wash`) | `#46d08f` | `#0a7a50` | cleared, disarmed |
| `--fail` (`--fail-wash`) | `#ff6450` | `#c42f1c` | sealed, sprung, non-zero exit |

Amber is the only accent and it always means *live or armed*. Green and red are reserved for outcomes and never
decorate. Outcome is never colour alone: cleared is a **filled** square lamp, sealed is a **hollow** one, live is
amber and blinks, and each is accompanied by its word.

**Action kinds** (the tape's lanes). Position is the primary encoding; colour repeats it.

| Lane | Kinds | Dark | Light |
|---|---|---|---|
| explore | read, list, search | `#3987e5` | `#2a78d6` |
| edit | writes | `#d95926` | `#eb6834` |
| run | executing the work | `#199e70` | `#1baf7a` |
| probe | test runs | `#c98500` | `#d99200` |
| build | build and install | `#d55181` | `#d9608f` |
| other | vcs and the rest | `#6f7a79` | `#8a9391` |

The order is fixed. A kind never changes lane or colour.

## 3. Type

Four faces, each with one job, all variable woff2 under the SIL Open Font Licence, vendored in `static/fonts/`.

| Face | Role | Where |
|---|---|---|
| Big Shoulders Display 800/900, uppercase | stencil: room numerals, headings, the clock, stamps | `--f-stencil` |
| Instrument Sans 400 to 600 | interface text | `--f-ui` |
| JetBrains Mono 400 to 600 | commands, data, times, the intercom | `--f-mono` |
| Newsreader 400 and italic | words: what the subject said, what the Warden wrote | `--f-prose` |

Scale: 10, 11, 12, 13, 14 (body), 16, 20, 28, 40, 64, 96 px. Labels are 11 px Instrument Sans 600, uppercase,
tracked 0.13em. Numbers that change are tabular. The clock is the largest thing on the live screen
(up to 112 px); a room numeral in a dossier or report is the largest thing there (up to 176 px).

## 4. Grid and spacing

- 4 px base: 4, 8, 12, 16, 24, 32, 48, 64.
- Page gutter 20 px (16 px at phone width). Top bar 52 px (48 px).
- Square corners everywhere. Plates are a 1 px seam with two corner bolts; depth is a hairline, not a shadow.
- The machine world carries a faint 96 px plate grid; the room world a 320 px panel grid.
- Breakpoints: 1180 px (side columns fold under) and 720 px (single column). No screen scrolls sideways; wide
  tables scroll inside their own frame.

## 5. Motion

Mechanisms travel at constant purpose and stop dead. Nothing bounces, nothing fades in slowly, nothing loops for
decoration except a live lamp.

| Name | Time | Curve | Used for |
|---|---|---|---|
| latch | 120 ms | `cubic-bezier(.2, 0, 0, 1)` | bolts, field latches, presses, hover |
| slide | 420 ms | `cubic-bezier(.65, 0, .15, 1)` | a room moving one slot, a panel docking |
| iris | 560 ms | slide curve | entering a room: the light view opens from the centre line |
| lamp | 1.2 s | two hard steps | live lamps |
| needle | 900 ms | slight overshoot | gauges only: the one place inertia is honest |

Room slides are sequential: one room, one slot, 420 ms, then the next. A full re-sort is about sixty moves and is
compressed to roughly three seconds; it can always be interrupted by the next ordering.

`prefers-reduced-motion` cuts every animation and transition to a state change. The structure stops swaying and
re-sorts by jumping; the live tape still advances because that is data, not decoration.

## 6. Sound

Off by default. One toggle in the top bar, remembered per browser. WebAudio only, no samples, all voices short
and rate-limited so a burst of events cannot stack.

| Voice | When |
|---|---|
| tick | an action ends cleanly |
| notch | an action ends with a non-zero exit |
| probe | a test run ends |
| latch | a field latches or unlatches |
| slide / dock | a room moves a slot / reaches its bay |
| disarm / spring | a trap fires, either way |
| tripwire | a tripwire fires |
| seal | the launch seal closes |
| clear | the room is cleared |

## 7. Iconography

One mark and a small set of 16 px line icons, 1.5 px stroke, square caps, drawn in `components/ui.js`.

- **The mark** is a 3 by 3 block of rooms with two missing and one amber room mid-slide. It is the lattice in
  miniature and it moves one slot every few seconds.
- **Lamps** are squares, never circles: filled, hollow, blinking, off.
- **Trap irises** are a square shutter: a closed bar when armed, open on green when disarmed, crossed when sprung,
  hatched when shrouded.
- Check types have small glyphs (command, file, browser, integrity, judge). Everything else is text.

## 8. Components

Source of truth: `static/js/components/`. All are plain Preact function components.

| Component | File | Notes |
|---|---|---|
| Lamp, Outcome | `ui.js` | status, always with its word |
| Numeral | `ui.js` | a room number, two digits, stencil |
| Plate, Stat, Chip, Seg, Switch, Btn | `ui.js` | the basic kit |
| Vernier | `ui.js` | a ticked scale with an index and marks; used by the clock and occupied-room cards |
| Tape | `ui.js`, `lib/tapeprint.js` | the fingerprint: static SVG, 2 or 3 lanes folded, used in lists |
| LiveTape | `tape.js` | the full six-lane tape on canvas, with ghost, tripwire flags and hover |
| Clock, Odometer, Counters, Gauge, PhaseRail | `instruments.js` | the live instruments |
| TrapDevice, TrapWall | `traps.js` | one trap; the wall that fires at grading with the score bar |
| Structure, Specimen | `structure.js` | the lattice, and one room of it turning on a dossier; drawn on WebGL 2 by `lib/cubescene.js` (walls painted by `lib/walltex.js`, matrices in `lib/gl.js`), with a floor plan where WebGL 2 is missing; the solver is `lib/lattice.js` |
| Helm, Queue | `helm.js` | the running campaign on the cube page: its figures, its path as a strip, what is left, and its keys (call time, hold after, hold now, stop, release); the queue with its run-next arrow. `lib/path.js` lays a campaign's attempts out for both this and the campaign page |
| Field (latch), Seal, Intercom | `views/launch.js` | launch bay parts |
| HoldControl, HoldBar | `hold.js` | the top bar's Hold button and its two choices; the lock bar every page wears while the cube is held |
| ModelNote, ModelWatch | `modelwatch.js` | a campaign that lost its model: the note on its page and the readout of the model server (address, lost at, last probe, restart tries) |
| Loading, Empty, Fault | `ui.js` | the three non-data states |

## 9. Screens

**Airlock** (machine). A door on a centre seam with four bolts. Three readouts: identity, Claude link, harness.
Recognised: bolts green, one button. Signed out: a key field. No Claude link: the door still opens and the row
says what will be missing (Operator and Warden).

**The cube** (machine). Left: the room index, sortable, with one lamp per recent attempt. Centre: the structure,
which can be dragged to turn. Hover or focus a room and its plate below fills in. Right: what is occupied now with
its clock, the queue, recent campaigns. Orderings: number, category, difficulty, clear rate, and any subject's
results. At phone width the structure comes first and the index follows.

**Room dossier** (room). A very large numeral, the title, five facts, then the brief as the subject is told it
beside the traps as the subject never sees them, with how often each has been disarmed. Then **parallel
timelines**: every attempt's tape on one time scale. Then best times and, for rooms with a page, what subjects
built. A private room shows its traps and timings and withholds commands and output.

**Archive** (machine). The inspection gallery: one fixed frame and four lenses that travel into it on a rail
(floor plans, matrix, campaigns and reports, attempts). The scope strip above the lenses never moves; changing lens
slides the workspace one slot on the slide curve and stops dead. Rules that are this screen's own:

- A room square shows its attempts, not a verdict: the stencil numeral, and one small square per attempt along its
  foot, filled for cleared and hollow for sealed. The square itself is green or red only when every attempt agrees.
- A card leads with attempts cleared. Rooms clean and the mean score sit beside it, in the words the reports use.
- Amber is the live lamp and nothing else. A card run in the last day wears a steel tick.
- A series' note is its hypothesis, so it is set in the prose face at reading width, never cut to an ellipsis.
- The compare dock is two docking bays at the foot of the window. A is solid and always first; B is hatched and
  always second; neither is a colour. Series pool inside a bay.
- The workbench says its verdict as a word before any number: SIGNAL solid, WITHIN NOISE hollow. Trap flips come
  before the room table, because which check flipped is what gets acted on.
- Its rules live in `archive.css` under the `ax-` prefix and touch no other screen.

At phone width cards stack, the dock wraps to two rows and tables scroll inside their own frame.

**Launch bay** (machine). On top, the rack: presets saved by name and the history of real launches, as cards that
lay a whole launch into the form in one tap (`components/loadouts.js`). Below it the form in the order a launch
is thought of: subject (in-room first), model line, rooms, terms, note; rarely changed fields are folded and open
by themselves when they hold a value, a latch or a problem. Right column: the manifest (what is about to run and
where it came from), the forecast, the seal, save as preset, then the Operator intercom. Below 1180 px the seal
also rides a dock on the bottom edge until the manifest scrolls into view. The Operator's patches arrive one field at a time; each field latches amber with a one-line reason and a
bolt, and unlatches when clicked or edited. Problems appear only after the form has been touched. The seal is
held for 1.5 s (pointer or Space) and cannot be operated by the Operator.

**Live run** (room). Top to bottom: the phase rail; the clock, counters and gauges; the tape; then the feed beside
the trap wall. This is a conventional layout on purpose: the unfolded-cube arrangement was tried on paper and
made the clock and tape harder to find. Replay uses the same screen with a scrubber and 1x to 64x.

**Campaign** (machine). The path: one cell per room in order, cleared, sealed, occupied or ahead, joined by a
rail. Terms and the process console below. A finished campaign links to its report.

**Report** (both worlds). One self-contained file, `static/report/index.html`, built by `report/build.py` from
`report/src/`. Light is the room itself; dark is the machine telling the story. Order: the verdict and the end
state of every room; then the descent, a chapter per room with its numeral, line, story, traps, tape and moments;
then the same rooms against other subjects; integrity; what to try next. A rail of room numbers stays in view.
When the Warden did not write it, the page drops the prose sections and says so in one note; the numbers stand
alone and the layout does not look broken. While the Warden works the page shows its log.

## 10. States

| State | What the user sees |
|---|---|
| loading | a row of three stepping lamps and a short sentence naming what is being opened; never a spinner |
| empty | a dashed vacant slot, a stencil title, one sentence, one action ("Every room is empty") |
| live | amber: the lamp in the top bar, the room in the structure, the row edge in lists |
| error | a fail-coloured plate with what failed, the server's message and Retry; the shell stays usable |
| signed out | everything routes to the airlock |
| stream lost | the run view shows a pale amber banner ("Stream lost. Reconnecting (try N)"), the live tag turns hollow and reads "reconnecting", the clock and gauges hold their last values and dim; the top bar shows a "reconnecting" chip when the global stream drops. The stream reopens by itself with a growing delay (0.8 s to 8 s); on return the history is refilled as backlog (no animation, no sound, no duplicates) and the clock re-anchors to the server's time. A replay resumes from where it had got to |
| stopped | not a verdict: a hatched grey banner "Stopped", the time it was stopped at, "not graded"; the traps stay armed under "never fired". Left out of records, bests and reports. In lists and on the campaign path it is a hatched tile, never red |
| held | the mechanism is locked. A lock bar is driven across under the top bar on every page and stays until release. Steel (ink) with hatching and the stencil "Cube held" when nothing is under way: that is the state in which it is safe to shut down, and the bar says so with the command. Amber, "Holding" or "Cutting off", while an attempt is still finishing or being torn down. The mark stops sliding and the structure stops swaying. The top bar's Hold button becomes a "held" chip |
| paused | not an ending and not an outcome: a lamp of two bars, never green or red. The campaign page carries a hatched note (graded and kept, to go, where it picks up) and the path marks one tile "picks up here" with a lock; the tiles after it are "waiting". An attempt cut off by a hold is "Paused: runs again", hatched like stopped but worded as nobody's doing. `interrupted` (the machine went down) is the same note with a red edge and "nobody asked for this" |
| model lost | a pause nobody asked for, with its own word: the stencil "Model lost" beside the two-bar lamp, in the archive, the queue, the campaign page and on the cut-off attempt. The campaign's note leads with what is being done about it in one sentence (waiting for the server, restarting it: try 1 of 2, up and loading its model, answers again, or "Waiting for you"), then where it picks up and what was cut off and is not scored. Under it a four-cell readout in mono: the address, when it stopped answering and what was seen, the last probe (unlit lamp "no answer", amber "loading its model" or "answers", with its time), and the restart command with one square per try. Edge red while the server is silent, amber while a restart runs, the model loads or it answers again. The attempt's own page reads "Model lost" where a verdict would be: not a failure, not scored, runs again |
| lost | the same treatment as stopped, with "Lost: the process running this attempt died" |
| Claude unknown | neutral, never an error: the Operator panel reads "will try" and shows the server's sentence; the input is enabled. Only `ready: false` turns the panel off, with the reason and "the form works by hand" |
| private room | in the room and on its runs a labelled note says that this machine shows commands and output while reports, exports and the Warden get kinds, timing and exit codes only |
| notices | a short stack bottom-left: campaign finished, report filed or failed. The bell in the top bar turns on browser notifications; permission is asked only from that click |

## 11. How live events animate

The stream is batched once per animation frame (`framePump` in `lib/api.js`), so fifty events a second cost one
paint. The run store is mutable with a single version signal.

| Event | Effect |
|---|---|
| `hello` | sets the task, budget and ghost; no animation |
| `phase` | the phase rail's diamond travels to the next stop (slide). Entering `agent` starts the clock. Entering `grade` stops it, the trap wall takes a heavy border, and the feed rules off with "the subject has stopped" |
| `action.start` | the "now" bar shows the command and counts up; a mark begins growing in its lane at the tape's head |
| `action.end` | the mark stops; a non-zero exit gets a red underside. The commands odometer rolls. A feed row is added at the top. A test run adds a probe lamp above the tape, filled if it held |
| `say` | a feed row in Newsreader italic. Gaps between marks on the tape are the thinking |
| `file` | the Files tab count changes; the file list updates. No motion in the main view |
| `usage` | tokens and cost roll |
| `budget` | corrects the clock and the commands bar. At 80% of the time the clock turns amber, at 95% red |
| `resource` | gauge needles move with a little inertia; the trace under each gauge extends |
| `tripwire` | a red flag drops onto the tape at that moment, a washed row appears in the feed, the Tripwires tab counts up. Alarm severity also sounds if sound is on |
| `trap` | one device at a time: the row flashes, the iris opens green or crosses red, the score bar advances toward the threshold mark |
| `result` | the verdict banner stamps in above the instruments: ROOM CLEARED or ROOM SEALED, the score, one line of why |
| `shot` | the Screenshots tab appears |
| `tool` | a quiet row in the feed: the tool's name and a one-line summary of its input |
| `host` | one mono line under the gauges: the agent process on the host, its memory, CPU seconds and process count |
| `caught_up` | not drawn: it is the line between history and news. Everything before it lands at once without motion or sound; after it the clock anchors to the server's time (`t` in a replay) |
| `end` | the live tag becomes "archived" and Replay appears |

**The ghost.** If an earlier attempt at this room exists, the best one runs underneath the live tape in grey, and
the clock's scale carries a dotted mark where it finished. A line under the tape says how far ahead or behind the
live subject is.

## 12. Accessibility

- Keyboard: a skip link, visible focus (2 px amber), every room in the structure reachable through the index,
  traps focusable, the seal operable with Space or Enter. Replay's scrubber is a native range input, so arrow keys work on it.
- Status is never colour alone (shape and word). Kind colours on the tape are redundant with lane position.
- Live regions are restrained: the feed is `aria-live="off"`; the verdict is announced once.
- Reduced motion is honoured throughout. Sound is opt-in.

## 13. Fixtures

`docs/design/board/fixtures/build_fixtures.py` regenerates everything the board uses: the real task definitions,
the real reference and do-nothing runs, and seeded synthetic subjects. The app switches to fixtures with
`?fixtures`; `&speed=`, `&at=` (seconds past "now") and `&state=signed-out|no-claude|empty|error` shape the comp.
The private room's fixtures withhold commands and output, and the only address in them is an example.com one.

Fixtures are off unless the URL asks for them: the shipped app talks only to the real API. Room numbers are the
server's `room` field everywhere (tasks, runs, report attempts); the fixture builder uses the same numbering,
so the board and the product agree. `state=empty` is an install with rooms but no history: no records, no
bests, nothing occupied, an empty archive.
