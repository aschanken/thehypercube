"""Grade a finished run as it stood at any point: rebuild the sandbox from the run's checkpoints in a fresh
container and run the task's graders, with the same network, services, restart and browser setup as normal
grading. Files are restored; processes are not (rooms whose grading restarts the machine, the servers, are
exact; elsewhere a check that needs a process the agent left running sees it stopped).

Writes runs/<id>/regrade/at-<seq>/: grades.json, trace.jsonl (the graders' own commands), regrade.json."""

from __future__ import annotations

import json
import secrets
import time
from pathlib import Path

from . import checkpoints as cpmod
from . import runner, snapshot
from . import task as taskmod
from .sandbox import Sandbox
from .trace import EventLog


def _restore(sb: Sandbox, task, run_dir: Path, state: dict) -> dict:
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


def regrade(run_dir: Path, seq: int | None = None, n: int | None = None, out_dir: Path | None = None,
            keep: bool = False, quiet: bool = True) -> dict:
    run_dir = Path(run_dir)
    man = json.loads((run_dir / "manifest.json").read_text())
    task = taskmod.load(man["task"]["id"])
    state, cp = cpmod.state_at(run_dir, seq=seq, n=n)
    out = Path(out_dir or run_dir / "regrade" / f"at-{cp['seq']}")
    out.mkdir(parents=True, exist_ok=True)
    notes = []
    if task.version != man["task"].get("version"):
        notes.append(f"the task is now version {task.version}; the run was graded at version {man['task'].get('version')}")
    t0 = time.time()
    images = runner.build_task(task, out / "build")
    if images.get("task") != (man.get("images") or {}).get("task"):
        notes.append("the task image was rebuilt since the run (its files changed)")
    rid = f"{man['run_id']}-rg{cp['n']}-{secrets.token_hex(2)}"
    trace = EventLog(out / "trace.jsonl", rid)
    services = [{**s, "image": images["services"][s["name"]]} for s in task.spec.get("services", [])]
    sb = Sandbox(rid, images["task"], trace, resources=man.get("resources") or task.resources,
                 network_mode=task.network["mode"], allow_hosts=task.network["allow"], services=services,
                 base_image=images["base"], env=task.spec.get("env", {}), run_dir=out)
    result: dict = {}
    try:
        sb.start()
        if task.fixtures_dir.exists():
            sb.copy_in(task.fixtures_dir, "/workspace")
        runner.wait_ready(sb, task)
        restored = _restore(sb, task, run_dir, state)
        before_p = run_dir / "snapshots" / "before.json"
        before = json.loads(before_p.read_text()) if before_p.exists() else None
        after = snapshot.take(sb, task.watch, "after", out)
        result = runner.grade_sandbox(task, sb, out, before, after, detail=True)
    finally:
        if keep:
            notes.append(f"container kept: {sb.name}")
        else:
            sb.destroy()
        trace.close()
    phase = None
    for line in (run_dir / "trace.jsonl").read_text().splitlines():
        e = json.loads(line)
        if e.get("seq") == cp["seq"]:
            phase = e.get("phase")
            break
    info = {"run_id": man["run_id"], "at_seq": cp["seq"], "checkpoint": cp["n"], "asked": {"seq": seq, "n": n},
            "phase": phase, "restored": restored, "seconds": round(time.time() - t0, 1), "notes": notes,
            "passed": result.get("passed"), "score": result.get("score"),
            "checks": {c["id"]: {"passed": c["passed"], "score": c["score"], "skipped": c["skipped"]}
                       for c in result.get("checks", [])}}
    (out / "grades.json").write_text(json.dumps(result, indent=1))
    (out / "regrade.json").write_text(json.dumps(info, indent=1))
    return {"info": info, "result": result, "dir": str(out)}


def checkpoint_points(run_dir: Path) -> list[dict]:
    return [c for c in cpmod.Store(Path(run_dir) / "checkpoints").index()]
