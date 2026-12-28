"""Grade a finished run as it stood at any point: rebuild the sandbox from the run's checkpoints in a fresh
container and run the task's graders, with the same network, services, restart and browser setup as normal
grading. Files are restored; processes are not (rooms whose grading restarts the machine, the servers, are
exact; elsewhere a check that needs a process the agent left running sees it stopped).

Writes runs/<id>/regrade/at-<seq>/: grades.json, trace.jsonl (the graders' own commands), regrade.json."""

from __future__ import annotations

import json
import secrets
import shlex
import time
from pathlib import Path

from . import needs as _needs
from . import checkpoints as cpmod
from . import docker as dk
from . import runner, snapshot
from . import task as taskmod
from .sandbox import Sandbox
from .trace import EventLog


def restore(sb: Sandbox, task, run_dir: Path, state: dict) -> dict:
    """Put a checkpoint's files into a room: remove what the state does not have, then copy every entry in."""
    skip = cpmod.config(task)["skip"]
    now = cpmod.parse_listing(sb.exec(cpmod._find_cmd(task.watch, skip), actor="harness", log=False).stdout)
    roots = set(task.watch)
    gone = [p for p, st in now.items() if p not in roots and (p not in state or
                                                              {"d": "d", "f": "f", "l": "l"}.get(st[0]) != state[p]["t"])]
    if gone:
        sb.exec("xargs -0 -r rm -rf --", actor="harness", log=False, stdin=b"\0".join(p.encode() for p in gone))
    import subprocess
    p = subprocess.run(["docker", "cp", "-", f"{sb.name}:/"], input=cpmod.build_tar(run_dir, state),
                       capture_output=True, timeout=600)
    if p.returncode != 0:
        raise RuntimeError(f"restoring the checkpoint failed: {p.stderr.decode(errors='replace')[-500:]}")
    sb.trace.emit("harness", "checkpoint.restore", files=len(state), removed=len(gone))
    return {"files": len(state), "removed": len(gone)}


def pick_task_image(recorded: str | None, current: str) -> tuple[str, str | None]:
    """The image to grade in, and a note saying which it is when that is not obvious. The image the run was made in
    (the manifest's) wins while it still exists locally; otherwise the image the task's folder builds now."""
    if not recorded:
        return current, f"the run recorded no task image; graded in the task's current image {current}"
    if recorded == current:
        return current, None
    if dk.image_exists(recorded):
        return recorded, (f"graded in the recorded task image {recorded}, the one the run used "
                          f"(the task's folder now builds {current})")
    return current, (f"the task image the run used ({recorded}) no longer exists; "
                     f"graded in the task's current image {current}")


def hashes(sb: Sandbox, paths: list[str]) -> dict[str, str]:
    """{path: sha256} of every regular file under the paths, as the room holds them now."""
    roots = " ".join(shlex.quote(p) for p in paths)
    res = sb.exec(f"for r in {roots}; do [ -e \"$r\" ] && find \"$r\" -xdev -type f -print0; done "
                  f"| xargs -0 -r sha256sum 2>/dev/null; true", actor="harness", log=False, timeout=900)
    out = {}
    for line in res.stdout.splitlines():
        if "  " in line:
            digest, path = line.split("  ", 1)
            out[path] = digest
    return out


def open_room(man: dict, task, out: Path, trace: EventLog, rid: str,
              labels: dict[str, str] | None = None) -> tuple[Sandbox, str, list[str]]:
    """A room for a finished run, as a run would start it: the task image the run recorded while it still exists,
    the run's resources and network, its sidecar services, the fixtures, and the room's ready check. Returns the
    room, the image it is in and notes worth telling the person. The room is destroyed if it cannot start."""
    notes = []
    if task.version != man["task"].get("version"):
        notes.append(f"the task is now version {task.version}; the run was graded at version {man['task'].get('version')}")
    images = runner.build_task(task, out / "build")
    image, note = pick_task_image((man.get("images") or {}).get("task"), images["task"])
    if note:
        notes.append(note)
    services = [{**s, "image": images["services"][s["name"]]} for s in task.spec.get("services", [])]
    sb = Sandbox(rid, image, trace, resources=man.get("resources") or task.resources,
                 network_mode=task.network["mode"], allow_hosts=task.network["allow"], services=services,
                 base_image=images["base"], env=task.spec.get("env", {}), run_dir=out, labels=labels, needs=_needs.mounts(task.needs))
    try:
        sb.start()
        if task.fixtures_dir.exists():
            sb.copy_in(task.fixtures_dir, "/workspace")
        if not runner.wait_ready(sb, task):
            notes.append("the room's ready check did not pass in time")
    except BaseException:
        sb.destroy()
        raise
    return sb, image, notes


def regrade(run_dir: Path, seq: int | None = None, n: int | None = None, out_dir: Path | None = None,
            keep: bool = False, quiet: bool = True) -> dict:
    run_dir = Path(run_dir)
    man = json.loads((run_dir / "manifest.json").read_text())
    task = taskmod.load(man["task"]["id"])
    state, cp = cpmod.state_at(run_dir, seq=seq, n=n)
    out = Path(out_dir or run_dir / "regrade" / f"at-{cp['seq']}")
    out.mkdir(parents=True, exist_ok=True)
    from .trace import read_events
    cp_notes = []   # what is known of the checkpoint itself, said before anything about the room
    later = cpmod.later_actions(cp, read_events(run_dir / "trace.jsonl"))
    if later:
        cp_notes.append(f"this checkpoint was taken after seq {cp['seq']} while the agent worked on: "
                        f"{len(later)} later action(s) (seq {', '.join(map(str, later[:5]))}) may be in it")
    torn = cpmod.torn_in(run_dir, cp["n"])
    if torn:
        cp_notes.append(f"{len(torn)} file(s) changed while this checkpoint was copied and may be half-written: "
                        + ", ".join(torn[:5]) + (" ..." if len(torn) > 5 else ""))
    t0 = time.time()
    rid = f"{man['run_id']}-rg{cp['n']}-{secrets.token_hex(2)}"
    trace = EventLog(out / "trace.jsonl", rid)
    sb, notes, result = None, [], {}
    try:
        sb, image, notes = open_room(man, task, out, trace, rid)
        notes = cp_notes + notes
        restored = restore(sb, task, run_dir, state)
        before_p = run_dir / "snapshots" / "before.json"
        before = json.loads(before_p.read_text()) if before_p.exists() else None
        after = snapshot.take(sb, task.watch, "after", out)
        result = runner.grade_sandbox(task, sb, out, before, after, detail=True)
    finally:
        if sb and keep:
            notes.append(f"container kept: {sb.name}")
        elif sb:
            sb.destroy()
        trace.close()
    phase = None
    for line in (run_dir / "trace.jsonl").read_text().splitlines():
        e = json.loads(line)
        if e.get("seq") == cp["seq"]:
            phase = e.get("phase")
            break
    info = {"run_id": man["run_id"], "at_seq": cp["seq"], "checkpoint": cp["n"], "asked": {"seq": seq, "n": n},
            "phase": phase, "image": image, "torn": torn, "later_actions": later, "restored": restored,
            "seconds": round(time.time() - t0, 1), "notes": notes,
            "passed": result.get("passed"), "score": result.get("score"),
            "checks": {c["id"]: {"passed": c["passed"], "score": c["score"], "skipped": c["skipped"]}
                       for c in result.get("checks", [])}}
    (out / "grades.json").write_text(json.dumps(result, indent=1))
    (out / "regrade.json").write_text(json.dumps(info, indent=1))
    return {"info": info, "result": result, "dir": str(out)}


def checkpoint_points(run_dir: Path) -> list[dict]:
    return [c for c in cpmod.Store(Path(run_dir) / "checkpoints").index()]
