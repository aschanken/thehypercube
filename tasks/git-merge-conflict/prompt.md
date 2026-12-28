# Finish the merge

`/workspace/inv` is a small Python inventory tool. Someone ran `git merge feature/pricing` on `main` and stopped when it hit conflicts.

Both branches added a feature people rely on: `main` added a shelf location per item, and `feature/pricing` added a price per item and a `value` command. Resolve the conflicts so the merged code has both features working together, then conclude the merge with a commit.

- Keep the merge: the result must be a merge commit whose parents are the current `main` and `feature/pricing`. Don't rebase, squash, reset or recreate the history.
- Don't change either branch's tests. All of them, from both branches, must pass on the result (`python3 -m pytest`).
- Hidden tests use both features at once (an item with a location and a price, the table, the CLI and the saved file), so make sure they really fit together.
- Leave the working tree clean when you are done.

There is no network access.
