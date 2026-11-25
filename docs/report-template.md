# Report template

One HTML page for any report: a verdict up top, headline figures, sections of charts and tables, and a
drill-down drawer for anything that deserves a closer look. It works in light and dark, at phone width, and
publishes as a Claude artifact as it is. You write a **spec** (JSON); `reportkit` turns it into the page.

Files: `hypercube/reportkit/template.html` (the page), `hypercube/reportkit/__init__.py` (the builder, no
dependencies), `docs/examples/report-minimal.json` (a small non-eval spec to copy from).

## An eval report, from run folders

```bash
hypercube report --html report.html --label pi-haiku-2 --baselines
```

`--label` is the subject. Every other label appears beside it in the comparison section; `--versus a,b`
limits that to the labels named (`--versus ''` for none), `--baselines` adds the reference solution and the
do-nothing agent, and `--title` sets the heading. It reads `metrics.json`, `grades.json` and `trace.jsonl`
from each run folder, so it must run where the runs are.

**Harness diagnostics.** A run made with tagged commands, `--phases`, `--model-log` or `--grader-detail` gets more
in its drill-down: the command budget by tag (the harness's bookkeeping hatched, the agent's own work solid), the
most repeated commands, model calls by tag, model time against command time, phase names on the clock and the
replay, and for each failed check the rule it enforces, expected against actual and the last command that touched
its files. After `hypercube timeline <run>` it also gets a trap record: every check at every graded checkpoint, and
the command that broke it. A task run more than once gets a "How sure is it" section (pass rate, per-check pass
rate, spread of minutes, model calls and commands), and the comparison says which differences are within the
run-to-run spread. Each part appears only when the run recorded it; nothing is estimated.

**Screenshots.** Put images in `runs/<run id>/shots/` (`.png`, `.webp` or `.jpg`, under 600 KB each) and the
report shows them in a "What it built" section and in that run's drill-down, with the same task from the
other agents beside them. An optional `shots/shots.json`, a list of `{"file", "title", "caption"}`, orders
and describes them. Images are embedded in the page, because an artifact cannot load them from anywhere else.

## Any other report

```bash
python -m hypercube.reportkit spec.json -o report.html     # or: from hypercube.reportkit import build
```

Outside this repo, copy the `reportkit` folder and run `python reportkit/__init__.py spec.json -o report.html`.
The builder refuses a spec with an unknown block type or a drill-down that points nowhere, and says which.

## Publishing as an artifact

Publish the built `.html` file with the Artifact tool as it is: it already follows the artifact page
contract (no `<html>` or `<body>` of its own, theme tokens, phone gutter, fonts from Google Fonts only).
Give it a short `description` and a one-word `icon` such as `chart`. To update a report, rebuild to the same
path and publish again, which keeps the link. Do not hand-edit the built file; change the spec.

## The spec

```jsonc
{
  "title": "pi on Haiku 5.5",                  // the heading and the artifact's name
  "kicker": "TheHypercube · eval report",      // small line above the title
  "verdict": {"tone": "good|warn|bad|info", "headline": "9 of 10 tasks passed", "text": "one or two sentences"},
  "meta": [{"label": "Model", "value": "claude-haiku-5-5"}],
  "figures": [{"label": "Mean score", "value": 0.9, "format": "score", "note": "across every run"}],
  "sections": [{"title": "Results by task", "nav": "Results", "lede": "…", "blocks": [ … ]}],
  "details": {"some-key": {"group": "pi-haiku", "title": "…", "subtitle": "…", "status": {"tone": "fail", "label": "Failed"}, "blocks": [ … ]}},
  "colors": {"pi-haiku": 1, "reference": 3, "noop": "muted"},
  "footer": "where the numbers came from", "generated": "generated 2026-11-24", "emblem": "tesseract|none"
}
```

Lead with the answer: `verdict.headline` is the one sentence the reader should leave with, and `figures`
are the three to five numbers that back it. Keep sections to one question each.

**Text** in `verdict.text`, `lede`, `text` and callouts takes a little Markdown: `**bold**`, `` `code` ``,
`- ` lists, `[links](https://…)`, `[jump](#section-id)` and `[open a drill-down](detail:some-key)`.

**Formats** for numbers (`format`): `int`, `pct` (0.25 shows 25%), `score` (two decimals), `dur` (seconds
in, `3m 14s` out), `tokens` or `compact` (439K), `money`, `x` (1.8×). Add `unit` for a suffix.

**Tones** anywhere a state is shown: `good`/`pass`, `warn`/`flaky`/`partial`, `bad`/`fail`, `info`, `muted`/`skip`.

**Colours** follow the name, not the chart: a series called `test` is the same colour everywhere. Fix a
name's colour in `colors` with a slot `1` to `8` or `good`, `bad`, `warn`, `muted`, `accent`.

**Drill-downs.** Put content in `details` under a key (letters, digits, hyphens), then add `"detail": "key"`
to a table row, a matrix cell, a bar, a point or a lane. Selecting it opens the drawer; `J` and `K` step
through the other details in the same `group`, and the link `#d-key` opens it directly.

**Linked hover.** Items that share a `key` (or the same `label`) light up together across every chart.

### Blocks

Every block takes an optional `title`, `caption` (one line under the title) and `note` (small print below).

| type | what it is | fields |
|---|---|---|
| `text` | prose | `text` |
| `callout` | a boxed finding | `tone`, `heading`, `text` |
| `stats` | figure tiles inside a section | `items`: like `figures` (`label`, `value`, `format`, `unit`, `note`, `tone`, `meter` 0 to 1) |
| `kv` | labelled facts | `items`: `k`, `v`, `format`, `sub`, `mono` |
| `table` | sortable, filterable rows | `columns`: `key`, `label`, `type` (`text`, `num`, `status`, `score`, `bar`, `tags`), `format`, `unit`, `sub` (key of a second line), `lead`, `hint`, `mono` (a command line: monospace, wraps anywhere); `rows`: objects by key plus `detail`; `facets`: row keys to offer as filter chips; `sort`: `{key, dir}`; `search` |
| `matrix` | rows × columns of scored cells | `cols`: `[{label}]`; `rows`: `label`, `sub`, `cells`: `[{value 0 to 1, tone, label, detail, tip, facts}]` or `null` for no data |
| `bars` | one bar per item, or grouped | `items`: `label`, `sub`, `value`, `tone`, `detail`; or `series: [names]` with `values: {name: n}` per item; `format`, `unit` |
| `stack` | each row split into named parts | `items`: `label`, `values: {part: n}`; `parts` (order), `normalize`, `format` |
| `compare` | two values per row on one scale | `a`, `b` (names), `items`: `label`, `a`, `b`; `better`: `lower` or `higher`; `format` |
| `tape` | lanes on a shared clock | `lanes`: `label`, `end`, `ticks: [{t, dur, kind, label, phase}]`, `flags: [{t, kind}]`, `detail`; a lane with `bands: [{t0, t1, label}]` instead draws named stretches of the clock (phases) |
| `line` | trend over ordered x | `x`: labels, `series: [{name, values}]`, `format`, `unit` |
| `scatter` | two measures per point | `points`: `x`, `y`, `label`, `series` or `tone`, `detail`; `x`/`y`: `{label, format}` |
| `gallery` | screenshots and other images; each opens full size | `items`: `src` (a `data:` URI, from `reportkit.image_uri(path)`), `title`, `caption`, `label`, `width`, `height`; `min` (column width), `height` (thumbnail height) |
| `checks` | pass and fail list | `items`: `label`, `state`, `text`, `required`, `right`; a failed item can open up with `rule` (and `ruleLabel`), `expected`, `actual`, `tests: [{test, message}]` and `touch: {seq, phase, cmd, how}` (the last command that touched its files) |
| `log` | steps that open to show output | `steps`: `t`, `kind`, `cmd`, `exit`, `dur`, `out`, `phase` (a heading appears where it changes), `tag` (marks overhead: a chip and a hatched marker) |
| `ledger` | a budget as a block of rooms, one per unit allowed | `used`, `limit`, `unit`, `exempt`, `refused`; `cells`: part names in the order spent (left out, or over 320 slots, it draws one bar); `parts`: `name`, `sub`, `hatch` (overhead, drawn hatched), `value`, `facts: [[word, value]]`; `stamps: [{tone, label, text}]` |
| `strip` | checks against ordered checkpoints | `cols`: `tick`, `label`, `phase`, `facts`; `rows`: `label`, `title`, `final`, `cells` (`pass`, `fail` or `skip` per column), `broke` (column indexes); `events: [{tone, text, cmd}]`; `colLabel`, `failKey`, `passKey`, `brokeKey` |
| `range` | repeated measurements per item on one scale | `items`: `label`, `sub`, `series`, `min`, `max`, `median`, `sd`, `n`, `values` (one dot each), `detail`; `format`, `unit` |
| `code` | preformatted text | `text` |
| `grid` | blocks side by side | `cols`, `blocks` |

Choosing a chart: a ranking is `bars`; parts of a whole are `stack`; before and after, or A against B, is
`compare`; many things against many is `matrix`; anything over time is `line` or `tape`; the same thing measured several times is `range`. Never put two
different scales on one chart; use a `grid` of two.

## Changing the look

All colours and type are tokens in the `:root` block at the top of `template.html`, each defined for light
and again for dark. Add a block type by adding a `BLOCKS.name = (b) => element` function and listing the
name in `BLOCK_TYPES` in `__init__.py`.
