# Rules for agents

How to run evaluations and work on the code: [CLAUDE.md](CLAUDE.md). The rules below apply to every change.

## Nothing from your machine goes in the repository

This repository is public, and someone else must be able to clone it and get it working on their own machine.

- **Never track what belongs to one machine or person**: home folder paths, host and tailnet names, private
  addresses, user names and email addresses, keys and tokens, paths to models or tools only one machine has, run
  records, personal notes, reviews and audits, and anything taken from a private project or a real log.
- **Settings come from outside the repository**: an `HC_*` environment variable, or a file under
  `~/.config/hypercube/` (`control.env`, `presets.json`). The default must work on a fresh clone, or the feature must
  say plainly what to set. Document each setting in `README.md`.
- **A local file that has to sit in the checkout** goes in `local/`, or is named `*.local` or `*.local.<ext>`. All are
  git-ignored. If others need such a file, track a `*.example` beside it with made-up values.
- **Examples use made-up values** (`/home/me`, `box.example.ts.net`).
- **Before committing**, read `git status` and the diff for anything that only makes sense on your machine. Never
  `git add -f` an ignored file. A commit message or pull request follows the same rule.
- `tests/test_portable.py` fails on a tracked home folder path or tailnet name. Put your own words (machine names,
  your name, addresses) one per line in `~/.config/hypercube/private-words.txt` and it fails on those too. It cannot
  know everything that is yours: the rule still holds where the test is silent.

## One merger: the work boss

Only one session merges into `main`: the **work boss**. Every other session or agent works on its own branch and
opens a pull request, and never merges, bumps the version or edits the changelog. Two pull requests that each
claimed the next version is how the changelog broke before.

- **In your pull request**, leave `pyproject.toml`'s version, `hypercube/__init__.py` and
  `hypercube/control/static/changelog.json` as they are on `main`.
- **When it is ready** (tests pass: `pytest tests -q`), tell the work boss: the PR's number, whether it adds
  something (`feature`) or fixes something (`fix`), and anything that must merge before or after it. In a project
  with threads, message the work boss thread; elsewhere, say so in the pull request.
- **The work boss**, one pull request at a time and in the order they are ready: merges `main` into the branch and
  resolves conflicts, picks the next version (MINOR for a feature, PATCH for a fix), sets it in the three places,
  adds the changelog entry on top (its `title` is the PR's title, its `pr` the PR's number), runs the tests, and
  merges. It tells the author when the merge is done, and which version it got.
- A pull request whose tests fail is not merged; the work boss sends it back with the failure.
