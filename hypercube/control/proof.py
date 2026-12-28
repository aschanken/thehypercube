"""Proving an added room from the control room: `room check`'s ladder as a background job, one at a time.

A proof builds an image and runs the idle subject, the reference and every decoy in Docker, so proofs share the cube
with campaigns: at most one proof works at any moment, the rest queue in the order asked for. A proof waits while a
campaign is running or the cube is held (paused), and says so in its job; while a proof works, no campaign starts
(campaigns.Campaigns.busy). A proof is never cut off by a hold: it is a few minutes, and it is not an attempt.

Each proof runs as its own process, `python -m hypercube.control.proof <id>`, which prints one JSON line per gate as
it is decided and the outcome last; the job follows those lines, so the Dock sees the gates arrive. The last proof
of each room is kept in runs/_proofs/<id>.json, so a reloaded page still shows why a room did not prove.

Job shape (the same for every installable kind on the Dock):
    {room, state: queued|waiting|working|done|failed, gates: [{id, ok, detail, state, stage, next}], next,
     verdict, proven, seal, note, doing, waiting_for, queued_at, started, ended, repeat}
`done` means proven (the room is installed); `failed` means it did not prove, or the proof could not run; `next` then
says what to change.
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
import threading
import time
from pathlib import Path

from .. import rooms as roomsmod
from ..config import REPO_ROOT

ACTIVE = ("queued", "waiting", "working")
WAIT_STEP = 2.0
LOG_TAIL = 400_000


class Busy(Exception):
    """A proof of this room is already queued or working."""


class Prover:
    # The words a job uses, so an agent's install (control/agent_routes.py) can share the queue's machinery
    noun, nouns, again, by_hand, key = "proof", "proofs", "prove it again", "hypercube room check {}", "room"

    def __init__(self, store, campaigns, python: str = sys.executable, cwd: Path = REPO_ROOT):
        self.store, self.campaigns, self.python, self.cwd = store, campaigns, python, Path(cwd)
        self.dir = store.runs_dir / "_proofs"
        self.jobs: dict[str, dict] = {}      # every proof this server has queued, by room
        self.queue: list[str] = []
        self.current: str | None = None
        self._lock = threading.RLock()
        self._thread: threading.Thread | None = None
        campaigns.busy = self.busy           # no campaign starts while a proof works

    # ---------------- what to run (tests replace it) ----------------
    def command(self, room_id: str, repeat: int) -> list[str]:
        return [self.python, "-m", "hypercube.control.proof", room_id, "--repeat", str(repeat)]

    def env(self) -> dict:
        return {**os.environ, "HC_RUNS_DIR": str(self.store.runs_dir), "HC_TASKS_DIR": str(self.store.tasks_dir),
                "HC_ROOMS_DIR": str(self.store.rooms_dir), "PYTHONUNBUFFERED": "1"}

    # ---------------- records ----------------
    def _path(self, room_id: str) -> Path:
        if not roomsmod.ID.match(room_id or ""):
            raise KeyError(room_id)
        return self.dir / f"{room_id}.json"

    def _save(self, job: dict) -> None:
        try:
            self.dir.mkdir(parents=True, exist_ok=True)
            p = self._path(job[self.key])
            tmp = p.with_suffix(f".json.tmp-{threading.get_ident()}")
            tmp.write_text(json.dumps(job, indent=1))
            tmp.replace(p)
        except OSError:
            pass

    def job(self, room_id: str) -> dict | None:
        """The room's proof under way, else its last one (None if it was never proved from here)."""
        with self._lock:
            if room_id in self.jobs:
                return dict(self.jobs[room_id])
        try:
            got = json.loads(self._path(room_id).read_text())
        except (OSError, ValueError, KeyError):
            return None
        if got.get("state") in ACTIVE:   # the control room stopped while it was queued or working
            got.update(state="failed", note=f"the control room stopped before this {self.noun} finished",
                       next=self.again)
        return got

    def active(self, room_id: str) -> dict | None:
        with self._lock:
            j = self.jobs.get(room_id)
            return dict(j) if j and j["state"] in ACTIVE else None

    def forget(self, room_id: str) -> None:
        with self._lock:
            self.jobs.pop(room_id, None)
        try:
            self._path(room_id).unlink(missing_ok=True)
            (self.dir / f"{room_id}.log").unlink(missing_ok=True)
        except (OSError, KeyError):
            pass

    def busy(self) -> str | None:
        """Why the cube is taken by a proof, or None."""
        return f"the {self.key} {self.current} is being {'proved' if self.noun == 'proof' else 'installed'}" \
            if self.current else None

    # ---------------- asking ----------------
    def submit(self, room_id: str, repeat: int = 2) -> dict:
        with self._lock:
            if self.active(room_id):
                raise Busy(room_id)
            job = {self.key: room_id, "state": "queued", "gates": [], "next": None, "verdict": None, "proven": False,
                   "seal": None, "note": None, "doing": None, "waiting_for": None, "queued_at": time.time(),
                   "started": None, "ended": None, "repeat": repeat}
            ahead = [r for r in self.queue if r != room_id] + ([self.current] if self.current else [])
            if ahead:
                job["waiting_for"] = self._ahead(len(ahead))
            self.jobs[room_id] = job
            self.queue.append(room_id)
            self._save(job)
            if not self._thread or not self._thread.is_alive():
                self._thread = threading.Thread(target=self._loop, name=f"{self.key}-{self.nouns}", daemon=True)
                self._thread.start()
            return dict(job)

    def _ahead(self, n: int) -> str:
        return f"{n} other {self.noun if n == 1 else self.nouns} first: {self.nouns} run one at a time"

    # ---------------- the worker ----------------
    def _set(self, room_id: str, **fields) -> None:
        with self._lock:
            job = self.jobs[room_id]
            job.update(fields)
            self._save(job)

    def _clear(self) -> str | None:
        """Why a proof cannot start now (a campaign is running, the cube is held), or None. Called under the
        campaigns' lock, so a campaign cannot start between the look and the proof taking the cube."""
        h = self.campaigns._hold_view()
        if h["held"]:
            return f"the cube is held (paused): the {self.noun} starts when it is released"
        if h["running"]:
            return f"campaign {h['running'][0]} is running: the {self.noun} starts when it ends"
        return None

    def _loop(self) -> None:
        while True:
            with self._lock:
                if not self.queue:
                    self._thread = None
                    return
                room_id = self.queue[0]
            with self.campaigns._lock:
                try:
                    self.campaigns.tick()
                    why = self._clear()
                except Exception:   # a campaigns folder that cannot be read must not wedge the queue
                    why = None
                if why is None:
                    with self._lock:
                        self.queue.pop(0)
                        self.current = room_id
            if why is not None:
                if self.jobs[room_id].get("waiting_for") != why or self.jobs[room_id]["state"] != "waiting":
                    self._set(room_id, state="waiting", waiting_for=why)
                time.sleep(WAIT_STEP)
                continue
            try:
                self._prove(room_id)
            except Exception as e:   # never leave a job working forever
                self._set(room_id, state="failed", ended=time.time(), note=f"the {self.noun} could not run: {e}",
                          next=f"{self.again}; if it fails the same way, run {self.by_hand.format(room_id)}")
            finally:
                with self._lock:
                    self.current = None
                    for r in self.queue:   # the rest move up
                        if self.jobs[r]["state"] == "queued":
                            n = self.queue.index(r)
                            self.jobs[r]["waiting_for"] = self._ahead(n) if n else None

    def _prove(self, room_id: str) -> None:
        job = self.jobs[room_id]
        self._set(room_id, state="working", started=time.time(), waiting_for=None, gates=[], doing="starting")
        log_path = self.dir / f"{room_id}.log"
        self.dir.mkdir(parents=True, exist_ok=True)
        proc = subprocess.Popen(self.command(room_id, job["repeat"]), cwd=self.cwd, env=self.env(), stdin=subprocess.DEVNULL,
                                stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, errors="replace",
                                start_new_session=True)

        def follow_stderr():
            with open(log_path, "w") as log:
                for line in proc.stderr:
                    if log.tell() < LOG_TAIL:
                        log.write(line)
                        log.flush()
                    s = line.strip()
                    if s.startswith("..."):
                        self._set(room_id, doing=s.lstrip(". ").strip())
        err = threading.Thread(target=follow_stderr, daemon=True)
        err.start()
        outcome = None
        for line in proc.stdout:
            try:
                msg = json.loads(line)
            except ValueError:
                continue
            if isinstance(msg, dict) and isinstance(msg.get("gate"), dict):
                with self._lock:
                    job["gates"] = job["gates"] + [_gate(msg["gate"])]
                    self._save(job)
            elif isinstance(msg, dict) and isinstance(msg.get("outcome"), dict):
                outcome = msg["outcome"]
        code = proc.wait()
        err.join(timeout=5)
        now = time.time()
        if not outcome:
            tail = _tail(log_path)
            self._set(room_id, state="failed", ended=now, doing=None,
                      note=f"the {self.noun} stopped without an outcome (exit {code})" + (f": {tail}" if tail else ""),
                      next=f"run it by hand to see why: {self.by_hand.format(room_id)}")
            return
        gates = [_gate(g) for g in outcome.get("gates") or []]
        self._set(room_id, state="done" if outcome.get("proven") else "failed", ended=now, doing=None, gates=gates,
                  next=outcome.get("next") or None, verdict=outcome.get("verdict"), proven=bool(outcome.get("proven")),
                  seal=outcome.get("seal"), note=outcome.get("note"), cube=outcome.get("cube"))


def _gate(g: dict) -> dict:
    return {k: g.get(k) for k in ("id", "ok", "detail", "state", "stage", "next")}


def _tail(p: Path) -> str:
    try:
        lines = [x.strip() for x in p.read_text(errors="replace").splitlines() if x.strip()]
    except OSError:
        return ""
    return lines[-1][:300] if lines else ""


# ---------------- the proof's own process ----------------
def main(argv=None) -> int:
    import argparse
    p = argparse.ArgumentParser(prog="python -m hypercube.control.proof", description="room check, as JSON lines")
    p.add_argument("id")
    p.add_argument("--repeat", type=int, default=2)
    a = p.parse_args(argv)

    def say(g):
        print(json.dumps({"gate": g.as_dict()}), flush=True)
    out = roomsmod.check(a.id, repeat=max(1, a.repeat), say=say)
    print(json.dumps({"outcome": out.as_dict()}, default=str), flush=True)
    return out.exit


if __name__ == "__main__":
    sys.exit(main())
