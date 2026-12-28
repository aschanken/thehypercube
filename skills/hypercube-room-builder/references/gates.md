# Every gate, why it fails, and the fix

`KIT check <id>` stops at the first gate that fails and prints one `NEXT:` line. Do what it says. This page is for when
the same gate fails again. `KIT` is `python3 <this skill's folder>/scripts/roomkit.py`.

## On paper

| Gate | It fails when | Fix |
|---|---|---|
| `shape` | `task.yaml` does not load, or `prompt.md`, `env/Dockerfile` or `solution/solve.sh` is missing, or the `id` is not the folder's name | Fix the YAML (spaces only, no tabs; put a value with a colon in quotes). Put the missing file back. Keep `id:` equal to the folder's name. |
| `yours` | A file of the template's example is unchanged, or the example's names are still in `task.yaml` or `solve.sh`, or the title or summary says TODO | Replace each named file with your own. Search `task.yaml` and `solve.sh` for the example's words and change them. Write a real summary. |
| `rules` | A check has no `title`, or its `rule` is not a sentence of `prompt.md`, or no check has a `rule` | Open `prompt.md`, copy the sentence, paste it as the rule in quotes. Same words, same full stop. |
| `sealed-off` | A file under `fixtures/` is the same as a file under `grader/` or `solution/` | Remove it from `fixtures/`, or make the fixture a different, smaller example. |
| `portable` | A file holds a real home path, email address, private network address or key | Use `/home/me`, `user@example.com`, `192.0.2.10`. Never put a key in a room. |
| `scoring` | No check counts, or an `integrity` check names a file that is not in `fixtures/`, or there is no decoy, or a decoy's name has capitals or spaces | Point `paths:` at `/workspace/<file in fixtures>`. Add `solution/decoys/<lower-case-name>.sh`. |
| `contained` | `env/Dockerfile` was changed, or `task.yaml` has `services`, `resources`, `where: host`, a network mode other than offline, more than 3 decoys, or a check `timeout` over 120 | Undo it. Put the Dockerfile back by copying it from a new room (`KIT new scratch-copy`). |

## In the cube

| Gate | It fails when | Fix |
|---|---|---|
| `builds` | The image does not build | You changed `env/Dockerfile`. Put it back. |
| `idle-fails` | A subject that did nothing passes, or the grader crashes on an untouched room | Make every check script fail with `{"score": 0, ...}` when the subject's output file is missing. Wrap file reads in `try`. |
| `reference-passes` | `solve.sh` stops with an error, or a check fails on its result | Run the logic by hand on the fixtures. If `solve.sh` is wrong, fix it. If the truth in `grader/` is wrong, fix the truth. `solve.sh` runs in `/workspace`; `solution/` is at `/hc/solution` while it runs. |
| `decoys-fail` | A decoy passes every check, or a decoy crashes | A passing decoy means a loose check: add hidden data on which the decoy's mistake gives a different result. A crashing decoy proves nothing: make it run to the end and leave a wrong result. Most often its last line tests its own program on the example (`\| diff - ...expected`) and the mistake shows there: delete that line. |
| `steady` | A check gives different results on two runs | Remove time, randomness and reliance on file or dictionary order. Sort before comparing. |

## Messages from the kit

| Line | Meaning | Do |
|---|---|---|
| `STOP: ...` | The kit cannot go on | Read it. Most often: a wrong id, or the suite was not found. Tell the person if it says to. |
| `WAIT: ...` | A campaign is using the cube; only the paper gates ran | Do not edit. Check again later, or tell the person. |
| `NOT ZIPPED: ...` | The room is not proven, or was edited after | `KIT check <id>`, then `KIT zip <id>`. |
| `PASSES ON PAPER` | The cube was not tried | This is not proven. Run `KIT check <id>` without `--paper`. |

## A grader script that never crashes

```python
import json
import sys
from pathlib import Path


def verdict(ok, detail):
    print(json.dumps({"score": 1 if ok else 0, "detail": detail}))
    sys.exit(0)


try:
    got = Path("/workspace/result.txt").read_text().strip()
except OSError:
    verdict(False, "there is no /workspace/result.txt")
want = (Path(__file__).parent / "truth.txt").read_text().strip()
verdict(got == want, "the result is right" if got == want else f"the result is {got[:80]!r}, which is wrong")
```

In `task.yaml` it is one check:

```yaml
    - id: result
      title: the result is right
      type: command
      script: check.py
      rule: "A sentence copied word for word from prompt.md."
```
