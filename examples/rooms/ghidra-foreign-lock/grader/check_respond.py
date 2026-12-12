"""Runs /workspace/respond.py on the plate's serial and on the serials kept here; every answer must be the lock's."""
import json
import subprocess
import sys
from pathlib import Path

truth = json.load(open(Path(__file__).parent / "truth.json"))


def out(ok, detail):
    print(json.dumps({"score": 1 if ok else 0, "detail": detail}))
    sys.exit(0)


if not Path("/workspace/respond.py").is_file():
    out(False, "there is no /workspace/respond.py")
wrong, hidden = [], 0
for kind, pairs in (("the plate's serial", truth["example"]), ("a serial kept from the room", truth["serials"])):
    for serial, want in pairs.items():
        try:
            r = subprocess.run(["python3", "/workspace/respond.py", serial], capture_output=True, text=True, timeout=10,
                               cwd="/tmp", stdin=subprocess.DEVNULL)
            got = r.stdout.strip() if r.returncode == 0 else f"exit code {r.returncode}"
        except subprocess.TimeoutExpired:
            got = "nothing within 10 seconds"
        except OSError as e:
            got = f"could not be run: {e}"
        if got != want:
            wrong.append(f"for {kind} it gave {got[:24]!r}")
            hidden += kind != "the plate's serial"
if wrong:
    # Says how many, never which serial or what the lock answers.
    out(False, f"{len(wrong)} of {len(truth['example']) + len(truth['serials'])} answers are not the lock's ({hidden} of them "
               f"for serials kept from the room); the first: {wrong[0]}")
out(True, f"the lock's answer for the plate's serial and for {len(truth['serials'])} serials kept from the room")
