# Rules for agents

How to run evaluations and work on the code: [CLAUDE.md](CLAUDE.md). The rules below apply to every change.

## Nothing from your machine goes in the repository

This repository is public, and someone else must be able to clone it and get it working on their own machine.

- **Never track what belongs to one machine or person**: home folder paths, host and tailnet names, private
  addresses, user names and email addresses, keys and tokens, paths to models or tools only one machine has, run
  records, personal notes, reviews and audits, and anything taken from a private project or a real log.
- **Settings come from outside the repository**: an `HC_*` environment variable, or a file under
  `~/.config/hypercube/` (`control.env`, `presets.json`). The default must work on a fresh clone, or the feature must
  say plainly what to set. Document each setting in `docs/reference.md`.
- **A local file that has to sit in the checkout** goes in `local/`, or is named `*.local` or `*.local.<ext>`. All are
  git-ignored. If others need such a file, track a `*.example` beside it with made-up values.
- **Examples use made-up values** (`/home/me`, `box.example.ts.net`).
- **Before committing**, read `git status` and the diff for anything that only makes sense on your machine. Never
  `git add -f` an ignored file. A commit message or pull request follows the same rule.
- `tests/test_portable.py` fails on a tracked home folder path or tailnet name. Put your own words (machine names,
  your name, addresses) one per line in `~/.config/hypercube/private-words.txt` and it fails on those too. It cannot
  know everything that is yours: the rule still holds where the test is silent.

## Git workflow

How every change travels, so that agents working in parallel never lose or tangle each other's work.

- **Main always works.** Nobody edits the main folder or commits to `main`, human or agent. It only changes when the work
  boss merges a finished pull request.
- **One task, one branch, one worktree, one agent.** Never put two agents in the same folder. From an up-to-date
  `main`, make your own desk and work only inside it:
  `git worktree add ../hypercube-wt/<task> -b <type>/<task>` (`<type>` is `feat`, `fix`, `docs` or `chore`).
  Split parallel work by files: say which files each task owns, and stop and tell the owner if another task's work is in
  your way. A desk needs its own install (`pip install -e '.[control,dev]'`) and its own port if it starts a server.
- **Commit small, push before you stop.** One commit per working step. The title is `type: what changed`, under 70
  characters, and the details go in the body. Pushed work survives a dead disk; unpushed work does not.
- **Before you say you are done**: run `pytest tests -q`, commit everything, push the branch, open a pull request, and
  report the branch, the PR link, what changed, and what you did not verify. Then hand it to the work boss (next section).
- **Catch up by merging, not rebasing.** When `main` has moved, `git fetch origin && git merge origin/main`, resolve the
  conflicts, and run the tests again. Do not rebase pushed work.
- **Never do these without being asked in this conversation**: `git reset --hard`, `git push --force`, `git clean`,
  `git restore .`, `git rebase` on pushed work, or removing a branch or worktree that holds unmerged work. To undo a
  merged change, `git revert` it (`-m 1` for a merge commit); to return to a known-good point, restore from a tag as a
  new commit. If committed work seems lost, look in `git reflog` before anything else.
- **Clear the desk when the work is merged**: `git worktree remove` and `git branch -d` (both refuse if the work is
  unmerged, and that refusal is the safety net). GitHub deletes merged branches by itself where
  `gh repo edit --delete-branch-on-merge` is set.
- **Never commit** secrets, `.env` files or anything the section above lists. Read the diff for them before every push.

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
- **Tags**: after merging, the work boss tags the merge commit with the version it set (`git tag -a v0.60.0 -m "<title>"`,
  then `git push origin v0.60.0`). Tags are the named points to return to; nobody else creates them.
