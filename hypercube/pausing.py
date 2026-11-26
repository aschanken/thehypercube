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
