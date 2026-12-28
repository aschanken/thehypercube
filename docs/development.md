[TheHypercube](../README.md) / [Docs](README.md) / Development

# Development

This page is for you if you change TheHypercube itself: where the code lives, how to test it, and the rules a
change follows.

**On this page:** [The layout](#the-layout) · [Set up](#set-up) · [Tests](#tests) ·
[The report page](#the-report-page) · [Versions](#versions-and-the-changelog) ·
[Keeping docs in step](#keeping-the-skill-and-docs-in-step) · [Rules](#rules-for-every-change) ·
[Contributing](#contributing) · [License](#license)

## The layout

```
hypercube/                        the harness: runner, sandbox, adapters, graders, metrics, reports (cli.py is the entry point)
hypercube/control/                the control room: FastAPI server, campaigns, experiments, the Operator and the Warden
hypercube/control/static/         the interface (no build step), the Guide, the changelog and the report page
hypercube/images/                 the base sandbox image and the kit builders
hypercube/templates/              the templates `room new` starts from
hypercube/schema/                 the JSON schemas
hypercube/reportkit/              the general report page template
hypercube/calibration/            the workload `calibrate room` runs
tasks/<id>/                       one room: task.yaml, prompt.md, env/, grader/, solution/, optional fixtures/ and services/
agents/                           the stock agent files
kits/                             kit sources (kits/pi/)
examples/rooms/                   example added rooms
tests/                            the test suite, with stub agents and a scripted model server in tests/stubs/
docs/                             these pages, example settings files, design board fixtures
skills/hypercube/                 the Claude skill other projects use to drive the suite
skills/hypercube-room-builder/    the Hermes skill that builds a room and zips it for the Dock
local/, runs/                     yours, git-ignored: added rooms, presets and agents; run records
```

## Set up

You need Linux with Docker (to run rooms) and Python 3.10 or newer. Full requirements are in
[getting started](getting-started.md).

```bash
python3 -m venv .venv && . .venv/bin/activate
pip install -e '.[control,browser,dev]'
playwright install chromium    # for the browser checks
```

| Extra | What it adds |
|---|---|
| (none) | the harness alone (`pyyaml`, `jsonschema`) |
| `control` | the control room: FastAPI, uvicorn and the Claude Agent SDK |
| `browser` | Playwright, for the browser checks |
| `dev` | pytest and httpx |

## Tests

```bash
pytest tests -q
```

The run takes a few minutes and needs no Docker. The design-board checks skip without Playwright. There is no CI,
so run the tests before every merge.

Some tests guard rules rather than behaviour:

| Test | Fails when |
|---|---|
| `tests/test_skill.py` | the skill's command reference and the CLI disagree |
| `tests/test_room_builder_skill.py` | the room-builder script and the Dock drift apart |
| `tests/test_portable.py` | a tracked file holds a home folder path, a tailnet name or one of your private words |

## The report page

The page `hypercube/control/static/report/index.html` is built from `report/src/` in the same folder. Edit the
sources, then build:

```bash
python hypercube/control/static/report/build.py
```

A test fails when the built page is stale. Reports never contain made-up figures, and pictures are real captures
only.

## The pictures

The pictures in `README.md` and `docs/` are in `docs/img/`, and are built, never drawn by hand:

```bash
node docs/img/src/render.js              # all of them (needs Node with Playwright and its Chromium)
node docs/img/src/render.js hero cube    # only the ones named
```

- The drawings (`hero`, `path`, `how-it-works`, `in-room`) are sections of `docs/img/src/graphics.html`, which uses
  the control room's own colours and type.
- The captures of the control room are the real interface fed by the design board's fixtures (`docs/design/board/`),
  so they need no server, no Docker and no runs. Their figures are sample data: a caption must never present them as
  results.

Rebuild a capture when the page it shows changes.

## Versions and the changelog

Every merged pull request bumps the version and adds an entry at the top of
`hypercube/control/static/changelog.json`, which the control room shows beside the logo.

- A change that adds something raises MINOR. A fix raises PATCH.
- The version is set in three places: `pyproject.toml`, `hypercube/__init__.py` and the changelog.
- The entry's title is the pull request's title and its `pr` is the pull request's number. A test fails when the
  three places disagree.

Only one session, the work boss, merges, bumps and writes the entry. A feature pull request leaves all three
alone.

## Keeping the skill and docs in step

A change to how the suite is used (a command, a flag, campaigns, console mode, the control room's address or
API) updates [skills/hypercube/SKILL.md](../skills/hypercube/SKILL.md) in the same change. `tests/test_skill.py`
fails when its command reference and the CLI disagree. See [skills](skills.md#the-hypercube-skill).

Update the page in `docs/` that describes what you changed in the same change too. Each setting belongs in the
documentation, and [reference](reference.md) lists commands, environment variables and files.

## Rules for every change

The full rules are in [AGENTS.md](../AGENTS.md). They apply to people and agents alike.

**Nothing from your machine goes in the repository.** It is public, and someone else must be able to clone it and
get it working.

- Never track home folder paths, host or tailnet names, private addresses, user names, email addresses, keys,
  tokens, paths only your machine has, run records, personal notes, or anything from a private project or a real
  log.
- Settings come from outside the repository: an `HC_*` environment variable or a file under
  `~/.config/hypercube/`. The default must work on a fresh clone, or the feature must say plainly what to set.
- A local file that has to sit in the checkout goes in `local/`, or is named `*.local` or `*.local.<ext>`.
- Examples use made-up values, such as `/home/me` and `box.example.ts.net`.
- Put your own private words (machine names, your name, addresses), one per line, in
  `~/.config/hypercube/private-words.txt`, and `tests/test_portable.py` fails on those too.

**One task, one branch.**

- Nobody edits or commits to `main` directly.
- Each task gets its own branch and worktree: `git worktree add ../hypercube-wt/<task> -b <type>/<task>`, where
  `<type>` is `feat`, `fix`, `docs` or `chore`.
- Commit one working step at a time, with a title like `type: what changed` under 70 characters.
- Catch up with `git fetch origin && git merge origin/main`. Do not rebase pushed work.
- Before you say you are done: run the tests, commit, push, and open a pull request that says what changed and
  what you did not verify.

**One merger.** Only the work boss merges into `main`. It merges one pull request at a time, picks the version,
writes the changelog entry, runs the tests and tags the merge. A pull request whose tests fail is sent back.

## Contributing

This repository receives one commit per release. Bug reports and pull requests are welcome here: a pull
request is carried into the development repository and ships in the next release, with you as its author.

## License

MIT, see [LICENSE](../LICENSE). The files under `hypercube/control/static/vendor/` are other projects' code and
keep their own licenses, which sit beside them.

## Next

- [Concepts](concepts.md): the words and the three layers before you read the code.
- [Control room](control-room.md): the web interface and its HTTP API.
- [Skills](skills.md): the two skills that follow the code.

---

← [Skills](skills.md) · [All the docs](README.md)
