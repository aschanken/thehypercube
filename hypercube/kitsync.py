"""Refresh a console kit with a command this machine names, `HC_KIT_SYNC_<KIT>`, so the kit holds the latest build.

It runs when a series starts, until it has succeeded once, and never after an attempt has been graded. A kit is one
image, though: another series starting, or a rebuild by hand, still changes what a paused series resumes on.
"""
import os
import re
import subprocess
from pathlib import Path


class SyncFailed(Exception):
    """The refresh command ended with a failure."""


def sync(kit: str) -> None:
    """Run the machine's refresh command for `kit`, if it names one.

    Args:
        kit: The kit's name as given to `--agent-kit`; `my-kit` reads `HC_KIT_SYNC_MY_KIT`.

    Raises:
        SyncFailed: The command exited nonzero.
    """
    key = "HC_KIT_SYNC_" + re.sub(r"[^A-Za-z0-9]+", "_", kit.strip()).upper()
    command = (os.environ.get(key) or "").strip()
    if not command:
        return
    print(f"syncing kit {kit}...", flush=True)
    code = subprocess.run(command, shell=True).returncode
    if code != 0:
        raise SyncFailed(f"kit sync failed ({key}, exit {code})")


def sync_series(kit: str, series_dir: Path, *, started: bool) -> None:
    """Refresh `kit` for a campaign or experiment that has not had its refresh yet.

    A start that failed, or was cut off, leaves no mark, so the restart (which resumes) tries again.

    Args:
        kit: The kit's name as given to `--agent-kit`.
        series_dir: The series' own folder, where the success is marked.
        started: Whether any attempt of the series has been graded; such a series is left alone.

    Raises:
        SyncFailed: The command exited nonzero.
    """
    mark = series_dir / ("kit-synced-" + re.sub(r"[^A-Za-z0-9]+", "_", kit))
    if started or mark.exists():
        return
    sync(kit)
    series_dir.mkdir(parents=True, exist_ok=True)
    mark.touch()
