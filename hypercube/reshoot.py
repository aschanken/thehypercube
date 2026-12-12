"""Screenshots for runs that finished without them: `hypercube shots`.

A run keeps the files its subject left (snapshots/after.tar.gz) and the hash of every file under the watched
paths (snapshots/after.json). This rebuilds the room from the same image, puts those files back, proves by hash
that the sandbox now holds exactly what the run left, restarts it and runs the room's checks the way grading does, and takes the
task's shots. A picture is only taken of an exact rebuild. Anything else is refused with the reason, which is kept in
shots/rebuild.json: a run whose files were not all kept, a room that grading does not restart (its app only ever
ran inside the run's own sandbox), an app that does not come back.

Nothing else in the run is touched: not its trace, its grades or its manifest.
"""

from __future__ import annotations

import gzip
import json
import shlex
import time
from datetime import datetime, timezone
from pathlib import Path

from . import needs as _needs
from . import shots as shotsmod
from . import task as taskmod
from .sandbox import Sandbox
from .trace import EventLog

IMAGES = (".png", ".jpg", ".jpeg", ".webp")
NOTE = "rebuild.json"


def has_shots(run_dir: Path) -> bool:
    d = run_dir / "shots"
    return d.is_dir() and any(p.suffix.lower() in IMAGES for p in d.iterdir())


def _read(path: Path):
    try:
        return json.loads(path.read_text())
    except (OSError, ValueError):
        return None


def _hashes(sb: Sandbox, paths: list[str]) -> dict[str, str]:
    roots = " ".join(shlex.quote(p) for p in paths)
    res = sb.exec(f"for r in {roots}; do [ -e \"$r\" ] && find \"$r\" -xdev -type f -print0; done "
                  f"| xargs -0 -r sha256sum 2>/dev/null; true", actor="harness", log=False, timeout=900)
    out = {}
    for line in res.stdout.splitlines():
        if "  " in line:
            digest, path = line.split("  ", 1)
            out[path] = digest
    return out


def why_not(run_dir: Path, task) -> str | None:
    """Why this run cannot be photographed afterwards, or None when it is worth trying."""
    man = _read(run_dir / "manifest.json")
    if not man or not man.get("ended"):
        return "the run has not finished"
    if not (task.grading.get("shots") or []):
        return "this room has nothing to photograph"
    if not task.grading.get("restart"):
        return "grading does not restart this room, so the app only ever ran inside the run's own sandbox"
    if not (run_dir / "snapshots" / "after.json").is_file() or not (run_dir / "snapshots" / "after.tar.gz").is_file():
        return "the run kept no record of the files the subject left"
    return None


def rebuild(run_dir: Path, task, *, say=lambda *a: None) -> dict:
    """Take the task's shots of one finished run. Returns the note also written to shots/rebuild.json."""
    from . import runner  # late: runner imports the docker layer
    run_dir = Path(run_dir)
    note: dict = {"run_id": run_dir.name, "at": datetime.now(timezone.utc).isoformat(), "ok": False, "files": []}
    out_dir = run_dir / "shots"

    def done(detail: str | None = None) -> dict:
        if detail:
            note["detail"] = detail
        out_dir.mkdir(exist_ok=True)
        (out_dir / NOTE).write_text(json.dumps(note, indent=1))
        return note

    reason = why_not(run_dir, task)
    if reason:
        return done(reason)
    after = _read(run_dir / "snapshots" / "after.json") or {}
    want = {p: m.get("sha256") for p, m in (after.get("files") or {}).items()}
    tar = gzip.decompress((run_dir / "snapshots" / "after.tar.gz").read_bytes())
    sb = None
    work = out_dir / ".rebuild"
    work.mkdir(parents=True, exist_ok=True)
    trace = EventLog(work / "trace.jsonl", run_dir.name)
    try:
        say("build")
        images = runner.build_task(task, work / "build")
        services = [{**s, "image": images["services"][s["name"]]} for s in task.spec.get("services", [])]
        was = (_read(run_dir / "manifest.json") or {}).get("images") or {}
        if {k: images.get(k) for k in ("task", "services")} != {k: was.get(k) for k in ("task", "services")}:
            return done("the room's image has changed since this run, so its start state cannot be rebuilt")
        sb = Sandbox(f"{run_dir.name}-re", images["task"], trace, resources=dict(task.resources),
                     network_mode="offline", services=services, base_image=images["base"],
                     env=task.spec.get("env", {}), run_dir=work, needs=_needs.mounts(task.needs))
        sb.start()
        if task.fixtures_dir.exists():
            sb.copy_in(task.fixtures_dir, "/workspace")
        say("restore")
        have = _hashes(sb, task.watch)
        before = _read(run_dir / "snapshots" / "before.json")
        if before and {p: m.get("sha256") for p, m in (before.get("files") or {}).items()} != have:
            return done("the room no longer starts in the state this run started from")
        gone = [p for p in have if p not in want]
        if gone:  # files the subject deleted
            sb.exec("xargs -0 -r rm -f --", actor="harness", log=False, stdin="\0".join(gone).encode() + b"\0")
        if tar:
            res = sb.exec("tar -xpf - -C /", actor="harness", log=False, timeout=600, stdin=tar)
            if res.exit_code != 0:
                return done(f"the kept files could not be put back: {(res.stderr or res.stdout)[-300:]}")
        have = _hashes(sb, task.watch)
        off = sorted(p for p in set(want) | set(have) if want.get(p) != have.get(p))
        note["checked"] = len(want)
        if off:
            note["not_restored"] = len(off)
            note["examples"] = off[:5]
            return done(f"{len(off)} of the {len(want)} files the run left could not be put back exactly "
                        "(too large to have been kept, or in a dependency folder), so no picture was taken")
        say("restart")
        sb.restart()
        if not runner.wait_ready(sb, task):
            return done("the room did not come back after the restart")
        if task.grader_dir.exists():
            sb.copy_in(task.grader_dir, runner.GRADER_MOUNT, actor="grader")
        # The pictures are taken where grading took them: after the room's checks have run (one of them is
        # usually what starts the app). The results go nowhere near the run's grades; they are only compared.
        say("checks")
        from .grading import Grader
        again = {c.id: bool(c.passed) for c in Grader(task, sb, work, before, after).run_all()}
        first = {c.get("id"): bool(c.get("passed")) for c in (_read(run_dir / "grades.json") or {}).get("checks") or []}
        note["checks_differ"] = sorted(k for k in again if k in first and again[k] != first[k])
        say("screenshots")
        index = out_dir / "shots.json"
        taken = shotsmod.take(task, sb, run_dir, runner.GRADER_MOUNT)
        note["shots"] = taken
        good = [t["file"] for t in taken if t.get("ok")]
        if index.is_file() and good:
            listed = _read(index) or []
            for x in listed:
                if x.get("file") in good:
                    x["rebuilt"] = note["at"]
            index.write_text(json.dumps(listed, indent=1))
        note["files"] = good
        note["ok"] = bool(good)
        return done(None if good else "; ".join(str(t.get("detail")) for t in taken if t.get("detail"))[:600]
                    or "no picture could be taken")
    except Exception as e:  # a rebuild never takes anything else down with it
        return done(f"{type(e).__name__}: {e}"[:600])
    finally:
        if sb:
            try:
                sb.destroy()
            except Exception:
                pass
        trace.close()


def candidates(runs_dir: Path, run_ids: list[str] | None = None, task_id: str | None = None,
               force: bool = False, retry: bool = False) -> list[tuple[Path, object]]:
    """Finished runs of rooms with shots that have none (or all the named ones, with force)."""
    tasks = {t.id: t for t in taskmod.discover()}
    out = []
    dirs = [runs_dir / r for r in run_ids] if run_ids else sorted(p for p in runs_dir.iterdir() if p.is_dir())
    for d in dirs:
        man = _read(d / "manifest.json") if not d.name.startswith("_") else None
        if not man:
            continue
        task = tasks.get((man.get("task") or {}).get("id"))
        if not task or not (task.grading.get("shots") or []) or (task_id and task.id != task_id):
            continue
        if has_shots(d) and not force:
            continue
        if (d / "shots" / NOTE).is_file() and not (force or retry or run_ids):
            continue  # already tried, and the reason is on file
        out.append((d, task))
    return out


def run(runs_dir: Path, run_ids: list[str] | None = None, task_id: str | None = None, force: bool = False,
        retry: bool = False, dry: bool = False, say=print) -> list[dict]:
    notes = []
    for d, task in candidates(Path(runs_dir), run_ids, task_id, force, retry):
        if dry:
            reason = why_not(d, task)
            say(f"{d.name}: {'would try' if not reason else 'cannot: ' + reason}")
            continue
        t = time.time()
        note = rebuild(d, task, say=lambda *a, d=d: say(f"[{d.name}]", *a))
        say(f"{d.name}: {'took ' + ', '.join(note['files']) if note['ok'] else 'no picture: ' + str(note.get('detail'))}"
            f"  ({time.time() - t:.0f} s)")
        notes.append(note)
    return notes
