# Rules for agents

How to run evaluations and work on the code: [CLAUDE.md](CLAUDE.md). The rule below applies to every change.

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
