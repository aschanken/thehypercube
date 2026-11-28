"""`hypercube shell <run_dir>`: rebuild a finished run's room and open a shell in it, without having remembered `--keep`.

The room is the run's own: the task image it recorded while that still exists, its resources, network and sidecar
services, the fixtures. Its files are put back to one of three states, and the one line printed before the shell says
which and how exact it is:

  --at SEQ / --n N   the checkpoint at that point (as `hypercube regrade`)
  nothing given      the run's end: its last checkpoint, else the `after` snapshot, and a run that has neither, or
                     whose record is missing files, is refused with what is missing rather than faked

Only files come back; processes the agent started do not run. Auditing is off in the shell, and nothing is written
into the run's folder (the room's trace and build logs go to a scratch folder that is removed on exit).
"""

from __future__ import annotations

import gzip
import json
import secrets
import shutil
import subprocess
import sys
import tempfile
from dataclasses import dataclass
from pathlib import Path

from . import checkpoints as cpmod
from . import regrade, snapshot
from . import task as taskmod
from .trace import EventLog


class Cannot(Exception):
    """The run's record cannot reproduce the state asked for; the message says exactly what is missing."""


@dataclass
class Plan:
    kind: str                  # "checkpoint" or "after"
    state: dict | None = None  # checkpoint: {path: entry}
    cp: dict | None = None     # the checkpoint
    last: bool = False         # the run's own last checkpoint (the end state), not one chosen with --at/--n


def _read(path: Path):
    try:
        return json.loads(path.read_text())
    except (OSError, ValueError):
        return None


def _sha(data: bytes) -> str:
    import hashlib
    return hashlib.sha256(data).hexdigest()


def after_gaps(run_dir: Path, have: dict[str, str]) -> tuple[list[str], int]:
    """The files of the run's end state that the `after` snapshot cannot supply, given what the fresh room already
    holds (`have`, {path: sha256}). A file is a gap when the room's copy differs from the end state and the snapshot
    has no copy of it with the end state's hash. Returns (gaps, files in the end state)."""
    after = _read(run_dir / "snapshots" / "after.json") or {}
    want = {p: m.get("sha256") for p, m in (after.get("files") or {}).items()}
    kept = {p: _sha(b) for p, b in snapshot._tar_map(run_dir / "snapshots" / "after.tar.gz").items()}
    return sorted(p for p, sha in want.items() if have.get(p) != sha and kept.get(p) != sha), len(want)


def _gap_message(gaps: list[str], total: int) -> str:
    return (f"{len(gaps)} of the {total} files the run left cannot be put back: snapshots/after.tar.gz keeps files up "
            f"to {snapshot.CONTENT_LIMIT // 1_000_000} MB outside dependency and cache folders, and these were not "
            f"kept (for example {', '.join(gaps[:3])})")


def plan(run_dir: Path, seq: int | None = None, n: int | None = None) -> Plan:
    """Which record to rebuild the files from, or `Cannot` with what is missing. Reads only the run's folder."""
    run_dir = Path(run_dir)
    if not (run_dir / "manifest.json").is_file():
        raise Cannot(f"{run_dir} is not a run folder (no manifest.json)")
    index = cpmod.Store(run_dir / "checkpoints").index() if (run_dir / "checkpoints").is_dir() else []
    if seq is not None or n is not None:
        try:
            state, cp = cpmod.state_at(run_dir, seq=seq, n=n)
        except (FileNotFoundError, ValueError) as e:
            raise Cannot(str(e)) from e
        return Plan("checkpoint", state, cp)
    why = "the run kept no checkpoints (it was not run with --checkpoints or --diagnose)"
    if index:
        full = next((c for c in index if c.get("full")), None)
        if full is None:
            state, cp = cpmod.state_at(run_dir)
            return Plan("checkpoint", state, cp, last=True)
        why = (f"checkpointing stopped at checkpoint {full['n']} (seq {full['seq']}) when its size cap was reached, "
               "so the run's last changes are not in them")
    snaps = run_dir / "snapshots"
    if not (snaps / "after.json").is_file() or not (snaps / "after.tar.gz").is_file():
        missing = [f"snapshots/{f}" for f in ("after.json", "after.tar.gz") if not (snaps / f).is_file()]
        raise Cannot(f"the run's end state cannot be rebuilt: {why}, and {' and '.join(missing)} "
                     f"{'is' if len(missing) == 1 else 'are'} missing")
    before = _read(snaps / "before.json")
    if before:  # the room starts as the run's before snapshot says: decide now, before building anything
        gaps, total = after_gaps(run_dir, {p: m.get("sha256") for p, m in (before.get("files") or {}).items()})
        if gaps:
            raise Cannot(f"the run's end state cannot be rebuilt: {why}, and {_gap_message(gaps, total)}")
    return Plan("after")


def compare_end(run_dir: Path, state: dict, skip: list[str]) -> tuple[int, list[str]]:
    """Does a checkpoint state agree with the end-of-run file hashes in snapshots/after.json? Returns (files compared,
    paths that differ). Paths the task skips for checkpoints are left out, as are files the checkpoints did not keep."""
    after = _read(Path(run_dir) / "snapshots" / "after.json")
    if not after:
        return 0, []
    off, n = [], 0
    for p, m in (after.get("files") or {}).items():
        if cpmod.matches_skip(p, skip):
            continue
        n += 1
        e = state.get(p)
        if e is None or e.get("t") != "f" or e.get("sha") != m.get("sha256"):
            off.append(p)
    return n, sorted(off)


def restore_after(sb, task, run_dir: Path) -> dict:
    """Put the run's end-state files into a fresh room from snapshots/after.*, then prove by hash that the room holds
    exactly the files the run left. Raises `Cannot` when it does not."""
    run_dir = Path(run_dir)
    after = _read(run_dir / "snapshots" / "after.json") or {}
    want = {p: m.get("sha256") for p, m in (after.get("files") or {}).items()}
    have = regrade.hashes(sb, task.watch)
    gaps, total = after_gaps(run_dir, have)
    if gaps:
        raise Cannot(_gap_message(gaps, total))
    gone = [p for p in have if p not in want]
    if gone:  # files the agent deleted
        sb.exec("xargs -0 -r rm -f --", actor="harness", log=False, stdin="\0".join(gone).encode() + b"\0")
    tar = gzip.decompress((run_dir / "snapshots" / "after.tar.gz").read_bytes())
    if tar:
        res = sb.exec("tar -xpf - -C /", actor="harness", log=False, timeout=600, stdin=tar)
        if res.exit_code != 0:
            raise Cannot(f"the kept files could not be put back: {(res.stderr or res.stdout)[-300:]}")
    now = regrade.hashes(sb, task.watch)
    off = sorted(p for p in set(want) | set(now) if want.get(p) != now.get(p))
    if off:
        raise Cannot(f"{len(off)} of the {len(want)} files the run left are not exactly as it left them after putting "
                     f"the snapshot back (for example {', '.join(off[:3])})")
    return {"files": len(want), "removed": len(gone)}


def verify_checkpoint(sb, task, state: dict, ignore: set[str] = frozenset()) -> tuple[int, list[str]]:
    """After a checkpoint restore: hash the room and compare with the checkpoint. Returns (files compared, paths that
    differ). Folders the task skips for checkpoints, and files too big to have been kept, are left out of both sides."""
    skip = cpmod.config(task)["skip"]
    now = regrade.hashes(sb, task.watch)
    left_out = lambda p: p in ignore or cpmod.matches_skip(p, skip)  # noqa: E731
    want = {p: e["sha"] for p, e in state.items() if e["t"] == "f" and not left_out(p)}
    off = sorted(p for p in set(want) | {p for p in now if not left_out(p)} if want.get(p) != now.get(p))
    return len(want), off


def state_line(run_id: str, pl: Plan, restored: dict, *, checked: int | None = None, off: list[str] | None = None,
               end_checked: int | None = None, end_off: list[str] | None = None, skip: list[str] | None = None) -> str:
    """The one line saying what state the shell is in and how exact that is."""
    if pl.kind == "after":
        head = (f"end of run {run_id}, rebuilt from its `after` snapshot: {restored['files']} files, "
                f"{restored['removed']} removed; every file's contents match the run's end-of-run hashes")
    else:
        cp = pl.cp
        what = ("the end of run" if pl.last else "run") + f" {run_id}"
        head = (f"{what}, restored from checkpoint {cp['n']} (after trace seq {cp['seq']}"
                + (", the run's last" if pl.last else "") + f"): {restored['files']} entries (files, links, folders) put back, {restored['removed']} removed")
        if checked is not None:
            head += (f"; {checked} files compared by hash, " + ("all match" if not off else
                     f"{len(off)} differ (for example {', '.join(off[:3])})"))
        if end_checked is not None:
            head += ("; agrees with the run's end-of-run file hashes" if not end_off else
                     f"; differs from the run's end-of-run file hashes in {len(end_off)} of {end_checked} files "
                     f"(for example {', '.join(end_off[:3])})")
        if skip:
            head += "; folders skipped by checkpoints (caches, and any the task names) are as the image left them"
    return ("state: " + head + ". Files only: processes the agent started are not running, and ownership and "
            "timestamps are as docker cp sets them.")


def shell(run_dir: Path, seq: int | None = None, n: int | None = None, keep: bool = False, say=print) -> int:
    """Rebuild the room, say what state it is in, open bash in it, remove it on exit. Returns bash's exit code."""
    run_dir = Path(run_dir).resolve()
    pl = plan(run_dir, seq=seq, n=n)
    man = json.loads((run_dir / "manifest.json").read_text())
    task = taskmod.load(man["task"]["id"])
    rid = f"{man['run_id']}-sh-{secrets.token_hex(2)}"
    scratch = Path(tempfile.mkdtemp(prefix="hc-shell-"))
    trace = EventLog(scratch / "trace.jsonl", rid)
    sb = None
    try:
        say(f"rebuilding the room of {man['run_id']} ({task.id})...")
        sb, image, notes = regrade.open_room(man, task, scratch, trace, rid,
                                             labels={"hypercube.task": task.id, "hypercube.origin": str(run_dir),
                                                     "hypercube.room": "shell"})
        extra: dict = {}
        too_big: list[str] = []
        if pl.kind == "after":
            restored = restore_after(sb, task, run_dir)
        else:
            too_big = [p for c in cpmod.Store(run_dir / "checkpoints").index() if c["n"] <= pl.cp["n"]
                       for p in c.get("too_big", [])]
            restored = regrade.restore(sb, task, run_dir, pl.state)
            skip = cpmod.config(task)["skip"]
            extra["checked"], extra["off"] = verify_checkpoint(sb, task, pl.state, set(too_big))
            extra["skip"] = skip
            if pl.last:
                compared, differ = compare_end(run_dir, pl.state, skip)
                if compared:
                    extra["end_checked"], extra["end_off"] = compared, [p for p in differ if p not in too_big]
        for note in notes:
            say("note:", note)
        if too_big:
            say(f"note: {len(too_big)} files were too big for checkpoints and are as the image has them "
                f"(for example {', '.join(too_big[:3])})")
        say(state_line(man["run_id"], pl, restored, **extra))
        say(f"image: {image}")
        tty = sys.stdin.isatty() and sys.stdout.isatty()
        cmd = ["docker", "exec", "-it" if tty else "-i", "-e", "HC_AUDIT_OFF=1", "-w", "/workspace", sb.name, "bash"]
        code = subprocess.call(cmd)
        return code
    finally:
        if sb is not None:
            if keep:
                say(f"kept: container {sb.name} (grade it with `hypercube grade {sb.name}`; remove it with "
                    f"`docker rm -f -v $(docker ps -aq --filter name={sb.name}) && docker network rm {sb.net}`)")
            else:
                sb.destroy()
        trace.close()
        shutil.rmtree(scratch, ignore_errors=True)
