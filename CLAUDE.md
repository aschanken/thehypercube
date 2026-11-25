# TheHypercube

An eval suite: each task is a room an agent is shut in, graded by checks. `README.md` covers the harness,
`docs/control-room.md` the web interface (`hypercube serve`).

## Running evaluations

When you are asked to evaluate an agent or a model, or to compare two, start a **campaign**, not loose
`hypercube run` calls: `hypercube campaign start all --label <subject> --agent-cmd '<command>' --repeat 3
--notes "<what changed>"`. A campaign is one series in the control room's Archive, gets a report, and can be
compared with other series. Read `hypercube/control/static/guide.md` first: it says how to label a series so
that it is comparable. A bare `hypercube run` is for trying one room by hand.

## Working on the code

- Tests: `pytest tests -q`. There is no CI.
- The report page `hypercube/control/static/report/index.html` is built from `report/src/` by
  `python hypercube/control/static/report/build.py`; a test fails when it is stale.
- Reports never contain made-up figures, and pictures are real captures only.
