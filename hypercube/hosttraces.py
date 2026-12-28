"""Bring back what a host-side agent left in its own config folders.

A hatch agent runs on the host, so its CLI keeps its usual bookkeeping there: Claude Code (and pi's Claude bridge,
which drives it) writes a full transcript of every session to `~/.claude/projects/<working folder, encoded>/`, and
the bridge keeps session files in `~/.pi/agent/claude-bridge/sessions/`. For an attempt that is a second copy of
the room's data outside `runs/`, a private room's included. After each attempt the harness moves these into the
run folder, under `host-traces/`, so the run folder stays the one place an attempt's data lives.

Only files that are this attempt's own are moved: the Claude project folder named after its `agent-home`, and
bridge session files that name that folder. Nothing else in those config folders is touched.
"""
from __future__ import annotations

import os
import re
import shutil
from pathlib import Path

DIR = "host-traces"


def claude_dir() -> Path:
    return Path(os.environ.get("CLAUDE_CONFIG_DIR") or Path.home() / ".claude")


def bridge_sessions_dir() -> Path:
    return Path.home() / ".pi" / "agent" / "claude-bridge" / "sessions"


def encode(path: Path) -> str:
    """How Claude Code names a working folder's project folder: every character that is not a letter or digit
    becomes `-`."""
    return re.sub(r"[^A-Za-z0-9]", "-", str(path))


def _move(src: Path, dst: Path) -> None:
    dst.parent.mkdir(parents=True, exist_ok=True)
    if dst.exists():  # a second sweep of the same run: keep both
        dst = dst.with_name(dst.name + f".{os.getpid()}")
    shutil.move(str(src), str(dst))


def collect(run_dir: Path, workdir: Path | None = None, *, claude: Path | None = None,
            sessions: Path | None = None) -> list[str]:
    """Move this attempt's host-side traces into `run_dir/host-traces/`. Returns what was moved (paths relative to
    `run_dir`). Never raises: a failure here must not cost the attempt its grade."""
    run_dir = Path(run_dir)
    workdir = Path(workdir or run_dir / "agent-home").resolve()
    out = run_dir / DIR
    moved: list[str] = []
    try:
        proj = (claude or claude_dir()) / "projects" / encode(workdir)
        if proj.is_dir():
            _move(proj, out / "claude-projects" / proj.name)
            moved.append(f"{DIR}/claude-projects/{proj.name}")
    except OSError:
        pass
    sess = sessions or bridge_sessions_dir()
    needle = str(workdir).encode()
    try:
        files = [p for p in sess.iterdir() if p.is_file()] if sess.is_dir() else []
    except OSError:
        files = []
    for p in files:
        try:
            if p.stat().st_size > 50_000_000 or needle not in p.read_bytes():
                continue
            _move(p, out / "pi-bridge-sessions" / p.name)
            moved.append(f"{DIR}/pi-bridge-sessions/{p.name}")
        except OSError:
            continue
    return moved


def sweep(runs_dir: Path, **kw) -> dict[str, list[str]]:
    """`collect` for every run folder under `runs_dir` that has an `agent-home`: tidies up attempts made before the
    harness did this itself."""
    done = {}
    for d in sorted(Path(runs_dir).iterdir()):
        if (d / "agent-home").is_dir():
            moved = collect(d, **kw)
            if moved:
                done[d.name] = moved
    return done


if __name__ == "__main__":  # python -m hypercube.hosttraces <runs dir>
    import sys
    done = sweep(Path(sys.argv[1] if len(sys.argv) > 1 else "runs"))
    for run, moved in done.items():
        print(f"{run}: {len(moved)} moved")
    print(f"{len(done)} runs tidied")
