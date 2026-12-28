"""The process that runs a paired A/B experiment: both arms' attempts, interleaved, one at a time.

An experiment (runs/_experiments/<id>/experiment.json, written by hypercube/control/experiments.py) owns two
ordinary campaigns, one per arm, and a schedule: [arm, room, attempt] in the order they run. Room by room and
attempt by attempt, arm A's attempt i and arm B's attempt i run one after the other, so that the machine's state at
that time (thermal state, caches, the model server's drift) falls on both arms alike.

The control room starts this as one detached process for both arm campaigns (`python -m hypercube.experiment
<id>`), exactly where it would start `hypercube run` for an ordinary campaign. Each attempt is run by `hypercube run`
itself, started with the arm campaign's own arguments plus `--attempt i` and the one room, so an attempt of an
experiment is run, watched, paused, cut off and recorded exactly as a campaign's is.

Picking up again is the campaign rule applied to the schedule: every [arm, room, attempt] whose arm campaign has a
graded run for it is skipped, so a paused, interrupted or model-lost experiment carries on from the next
unfinished entry of its schedule, in the same order. A pause (either arm's pause file) lets the attempt under way
finish and starts nothing new; SIGTERM (a stop, or a pause "now") is passed on to the attempt under way. When an
attempt loses its model, the other arm's campaign is told too, so both wait for the server, and this process ends
with the same exit code `hypercube run` uses.
"""

from __future__ import annotations

import argparse
import json
import os
import random
import signal
import subprocess
import sys
import threading
from pathlib import Path

from . import kitsync, pausing
from .config import settings

ARMS = ("a", "b")


def schedule(tasks: list[str], repeat: int, order: str = "listed", seed: int | None = None) -> list[list]:
    """[[arm, task, attempt], ...] in the order they run.

    listed: room by room in the order given, attempt 1..repeat.
    shuffled: the (room, attempt) pairs in a seeded random order (random.Random(seed)).
    Either way a pair's two attempts stay next to each other, and which arm goes first alternates with the attempt
    number (A first on odd ones), so neither arm always runs on what the other just left behind (a warm cache, a
    hot machine) and each room's arms go first equally often when the repeat count is even."""
    pairs = [(t, i) for t in tasks for i in range(1, repeat + 1)]
    if order == "shuffled":
        random.Random(seed).shuffle(pairs)
    return [[arm, t, i] for t, i in pairs for arm in (ARMS if i % 2 else ARMS[::-1])]


def experiment_dir(runs_dir: Path, eid: str) -> Path:
    return Path(runs_dir) / "_experiments" / eid


def load(runs_dir: Path, eid: str) -> dict:
    return json.loads((experiment_dir(runs_dir, eid) / "experiment.json").read_text())


def todo(runs_dir: Path, rec: dict) -> list[list]:
    """The schedule's entries that have no graded run yet, in order."""
    done = {arm: pausing.graded(runs_dir, rec["arms"][arm]["campaign"]) for arm in ARMS}
    return [e for e in rec["schedule"] if e[2] not in done[e[0]].get(e[1], set())]


def attempt_argv(config: dict, campaign_id: str, task: str, index: int, python: str) -> list[str]:
    """`hypercube run` for one attempt of one arm: the arm campaign's own arguments, for one room and one attempt."""
    from .control.campaigns import argv
    one = {**config, "tasks": [task], "parallel": 1, "order": "listed"}
    return argv(one, campaign_id, python) + ["--attempt", str(index)]


def run(eid: str, runs_dir: Path, python: str) -> int:
    rec = load(runs_dir, eid)
    cids = {arm: rec["arms"][arm]["campaign"] for arm in ARMS}
    configs = {arm: json.loads((pausing.campaign_dir(runs_dir, cid) / "campaign.json").read_text())["config"]
               for arm, cid in cids.items()}
    left = todo(runs_dir, rec)
    print(f"experiment {eid}: {len(rec['schedule']) - len(left)} of {len(rec['schedule'])} attempts already graded", flush=True)
    stop = threading.Event()
    lock = threading.Lock()
    children: list[subprocess.Popen] = []

    def wind_down(*_):
        stop.set()
        with lock:
            for p in children:
                if p.poll() is None:
                    try:
                        p.send_signal(signal.SIGTERM)
                    except OSError:
                        pass
    signal.signal(signal.SIGTERM, wind_down)    # before the refresh: a stop must not leave its command running alone

    agents = [configs[arm].get("agent") or {} for arm in ARMS]
    try:                        # each kit is refreshed once, for both arms
        for kit in dict.fromkeys(x["kit"] for x in agents if x.get("adapter") == "console" and x.get("kit")):
            kitsync.sync_series(kit, experiment_dir(runs_dir, eid), started=len(left) < len(rec["schedule"]))
    except kitsync.SyncFailed as e:
        print(e, flush=True)
        return 1

    ended: list[int] = []        # exit codes that end the experiment: 75 (model lost) or anything unexpected

    def one(entry) -> None:
        arm, task, index = entry
        if stop.is_set() or ended or any(pausing.pause_asked(runs_dir, c) for c in cids.values()):
            return
        cfg, cid = configs[arm], cids[arm]
        env = {**os.environ, "HC_RUNS_DIR": str(runs_dir), "PYTHONUNBUFFERED": "1"}
        key_env = (cfg.get("agent") or {}).get("api_key_env")
        if key_env and os.environ.get(key_env):
            env["HC_AGENT_API_KEY"] = os.environ[key_env]
        print(f"[{arm.upper()}] {task} attempt {index} of {cfg['repeat']} ({cid})", flush=True)
        with open(pausing.campaign_dir(runs_dir, cid) / "console.log", "ab") as log:
            with lock:
                if stop.is_set():
                    return
                p = subprocess.Popen(attempt_argv(cfg, cid, task, index, python), env=env, stdin=subprocess.DEVNULL,
                                     stdout=log, stderr=subprocess.STDOUT)
                children.append(p)
            code = p.wait()
        if code == pausing.INFERENCE_EXIT:
            lost = pausing.inference_lost(runs_dir, cid) or {}
            other = cids["b" if arm == "a" else "a"]
            pausing.note_inference(runs_dir, other, {**lost, "cut": 0})   # the other arm waits for the server too
            ended.append(code)
        elif code not in (0, 1) and not stop.is_set():
            print(f"[{arm.upper()}] {task} attempt {index}: `hypercube run` ended with {code}; the experiment stops here",
                  flush=True)
            ended.append(code)
        elif not stop.is_set() and index not in pausing.graded(runs_dir, cid).get(task, set()) \
                and not pausing.pause_asked(runs_dir, cid):
            print(f"[{arm.upper()}] {task} attempt {index} was not graded; the experiment stops here", flush=True)
            ended.append(1)

    parallel = max(1, int(rec.get("parallel") or 1))
    if parallel == 1:
        for e in left:
            one(e)
    else:
        from concurrent.futures import ThreadPoolExecutor
        with ThreadPoolExecutor(max_workers=parallel) as pool:
            list(pool.map(one, left))
    if pausing.INFERENCE_EXIT in ended:
        return pausing.INFERENCE_EXIT
    return ended[0] if ended else 0


def main(argv=None) -> None:
    p = argparse.ArgumentParser(prog="python -m hypercube.experiment", description="run one A/B experiment's schedule")
    p.add_argument("experiment")
    p.add_argument("--python", default=sys.executable, help="the interpreter that runs `hypercube run` for each attempt")
    a = p.parse_args(argv)
    sys.exit(run(a.experiment, Path(os.environ.get("HC_RUNS_DIR") or settings.runs_dir), a.python))


if __name__ == "__main__":
    main()
