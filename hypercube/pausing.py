"""Holding the cube: what a paused campaign has left to do, and the files that ask its process to stop.

A campaign is paused, not stopped: the attempts it already has stay, and when it is resumed its process is
started again with `--resume`, which runs only the attempts that have no graded run yet. An attempt that was
cut off by the pause (or by the machine going down) is not a verdict: it is recorded as stopped and simply runs
again from the start.

Two files under runs/_campaigns/ carry the state, so it survives the control room and the machine restarting:
`hold.json` (the whole cube is held: nothing new starts until it is released) and `<id>/pause` (the campaign's
process starts no new attempt; with a pause "now" it is also sent SIGTERM).
"""

from __future__ import annotations

import json
import time
from pathlib import Path

INFERENCE_EXIT = 75   # `hypercube run` ends with this when attempts lost their model (EX_TEMPFAIL): try again later


CALL_FILE = "call-time"   # created in a run's folder: end the agent's attempt now and grade what is in the room


def call_time(run_dir: Path) -> str | None:
    """Call time on the live attempt in `run_dir`: writes its call-time file (atomically; the runner watches for it
    while the agent works). Returns None when it is done, or the plain reason it cannot be: a run that is not
    live, not in its agent phase, or already called."""
    from .control.store import pid_alive
    run_dir = Path(run_dir)
    try:
        live = json.loads((run_dir / "live.json").read_text())
    except (OSError, ValueError):
        live = {}
    if not live or live.get("ended") or not pid_alive(live.get("pid")):
        return "that attempt is not running"
    if live.get("phase") != "agent":
        return f"time can be called only while the agent works; this attempt is in its {live.get('phase') or 'start'} phase"
    if live.get("called") or (run_dir / CALL_FILE).exists():
        return "time was called on that attempt already"
    tmp = run_dir / (CALL_FILE + ".tmp")
    tmp.write_text(str(time.time()))
    tmp.replace(run_dir / CALL_FILE)
    return None


def campaign_dir(runs_dir: Path, campaign: str) -> Path:
    return Path(runs_dir) / "_campaigns" / campaign


def pause_file(runs_dir: Path, campaign: str) -> Path:
    return campaign_dir(runs_dir, campaign) / "pause"


def pause_asked(runs_dir: Path, campaign: str | None) -> bool:
    return bool(campaign) and pause_file(runs_dir, campaign).exists()


def graded(runs_dir: Path, campaign: str) -> dict[str, set[int]]:
    """{task: {attempt index, ...}} for the campaign's attempts that ended with a verdict. A run that was stopped
    (by a pause or a stop) or never finished (its process died) is not one."""
    out: dict[str, set[int]] = {}
    root = Path(runs_dir)
    if not root.is_dir():
        return out
    for d in root.iterdir():
        if d.name.startswith(("_", ".")) or not d.is_dir():
            continue
        try:
            man = json.loads((d / "manifest.json").read_text())
        except (OSError, ValueError):
            continue
        if man.get("campaign") != campaign or not man.get("ended") or man.get("stopped"):
            continue
        task = (man.get("task") or {}).get("id")
        if task:
            out.setdefault(task, set()).add(int((man.get("repeat") or {}).get("index") or 1))
    return out


def remaining(tasks: list[str], repeat: int, done: dict[str, set[int]]) -> list[tuple[str, tuple[int, int]]]:
    """The (task, (attempt, of)) pairs still to run, in the campaign's order."""
    return [(t, (i, repeat)) for t in tasks for i in range(1, repeat + 1) if i not in done.get(t, set())]


def inference_file(runs_dir: Path, campaign: str) -> Path:
    """Written by the campaign's process when attempts were cut off because the model server stopped answering:
    the control room holds the campaign until that server answers again (hypercube/inference.py)."""
    return campaign_dir(runs_dir, campaign) / "inference.json"


def note_inference(runs_dir: Path, campaign: str, info: dict) -> None:
    p = inference_file(runs_dir, campaign)
    p.parent.mkdir(parents=True, exist_ok=True)
    tmp = p.with_suffix(".json.tmp")
    tmp.write_text(json.dumps({**info, "at": info.get("at") or time.time()}))
    tmp.replace(p)


def inference_lost(runs_dir: Path, campaign: str) -> dict | None:
    try:
        return json.loads(inference_file(runs_dir, campaign).read_text())
    except (OSError, ValueError):
        return None
