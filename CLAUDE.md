# TheHypercube

An eval suite: each task is a room an agent is shut in, graded by checks. `README.md` is the front page,
`docs/` the detail ([docs/README.md](docs/README.md) lists the pages; `docs/control-room.md` is the web interface,
`hypercube serve`).

@AGENTS.md

## Running evaluations

When you are asked to evaluate an agent or a model, or to compare two, start a **campaign**, not loose
`hypercube run` calls: `hypercube campaign start all --harness <program> --model <model> --agent-cmd '<command>' --repeat 3
--notes "<what changed>"`. Never put a counter, a round or a date
in a name: the campaign is the series. A campaign is one series in the control room's Archive, gets a report, and can be
compared with other series. Read `hypercube/control/static/guide.md` first: it says how to label a series so
that it is comparable. A bare `hypercube run` is for trying one room by hand.

## Working on the code

- Tests: `pytest tests -q`. There is no CI.
- The report page `hypercube/control/static/report/index.html` is built from `report/src/` by
  `python hypercube/control/static/report/build.py`; a test fails when it is stale.
- Reports never contain made-up figures, and pictures are real captures only.
- Every merged pull request bumps the version and adds its entry at the top of
  `hypercube/control/static/changelog.json` (the control room shows it beside the logo): raise MINOR for a change
  that adds something, PATCH for a fix, and set the same version in `pyproject.toml` and `hypercube/__init__.py`.
  The entry's title is the PR's title and its `pr` is the PR's number; a test fails when the three disagree.
  Only the work boss merges, bumps and writes that entry; a feature pull request leaves all three alone (see
  [AGENTS.md](AGENTS.md#one-merger-the-work-boss)).
- `skills/hypercube/SKILL.md` teaches sessions in other projects to use the suite; the owner may keep a copy on their
  account. A change to how the suite is used (a command, a flag, campaigns, console mode, the control room's
  address or API) updates it in the same PR; `tests/test_skill.py` fails when its command reference and the CLI
  disagree. After such a PR merges, offer the owner the same change to their account's `hypercube` skill (in a Claude
  session, `propose_skills` with kind `improvement` and the edits).
