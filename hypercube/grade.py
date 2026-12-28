"""`hypercube grade <run_dir | container>`: run a room's graders again and print the table, tearing nothing down.

A run dir with --at/--checkpoint is `regrade`. A container is graded as it stands now: a room kept by `run --keep` or
`hypercube shell --keep`, which someone has fixed by hand. The grading is the runner's own (`runner.grade_sandbox`: the
reboot if the task asks for one, the graders copied in, every check), against a fresh `after` snapshot.

What a kept room may lack for a faithful grade is said, not guessed: without the run's `before` snapshot (a room whose
origin run is not on this machine) the integrity checks cannot be evaluated, and they are listed as such.

Results are printed, and with --out saved there (grades.json, trace.jsonl, grade.json, snapshots/). Nothing is written
into a run folder, and what is saved has no manifest.json, so it is never a run the archive counts."""

from __future__ import annotations

import json
import shutil
import tempfile
from pathlib import Path

from . import docker as dk
from . import runner, snapshot
from . import task as taskmod
from .config import settings
from .sandbox import Sandbox
from .trace import EventLog


class CannotGrade(Exception):
    pass


def inspect(container: str) -> dict:
    p = dk.docker("inspect", container, check=False, timeout=30)
    if p.returncode != 0:
        raise CannotGrade(f"no container named {container} (a room started with `run --keep` or `hypercube shell --keep`, "
                          "or a run folder with --at/--checkpoint)")
    return json.loads(p.stdout)[0]


def task_id_of(info: dict) -> str | None:
    labels = info["Config"].get("Labels") or {}
    if labels.get("hypercube.task"):
        return labels["hypercube.task"]
    image = info["Config"].get("Image", "")
    name = image.rsplit(":", 1)[0]
    return name[len("hypercube/task-"):] if name.startswith("hypercube/task-") else None


def origin_of(info: dict, name: str) -> Path | None:
    """The run folder this room belongs to: a shell room's label, else the run a `--keep` container was made by."""
    labels = info["Config"].get("Labels") or {}
    cands = [Path(labels["hypercube.origin"])] if labels.get("hypercube.origin") else []
    cands.append(Path(settings.runs_dir) / name.removeprefix("hc-"))
    return next((c for c in cands if (c / "manifest.json").is_file()), None)


def unevaluable(task, before: dict | None) -> list[dict]:
    """Checks this room cannot be graded on faithfully, before anything runs."""
    out = []
    for c in task.grading["checks"]:
        if c["type"] == "integrity" and not before:
            out.append({"id": c["id"], "why": "needs the run's `before` snapshot, which this room has no run folder for"})
    return out


def grade_container(name: str, out_dir: Path | None = None, restart: bool = True) -> dict:
    info = inspect(name)
    cname = info["Name"].lstrip("/")
    if not (info["Config"].get("Labels") or {}).get("hypercube") == "1":
        raise CannotGrade(f"{cname} is not one of TheHypercube's rooms (no hypercube label)")
    if not info["State"].get("Running"):
        raise CannotGrade(f"{cname} is not running: `docker start {cname}` first (its services are separate containers)")
    tid = task_id_of(info)
    if not tid:
        raise CannotGrade(f"cannot tell which task {cname} is a room of (its image {info['Config'].get('Image')} is not a task image)")
    task = taskmod.load(tid)
    origin = origin_of(info, cname)
    before = None
    notes = []
    if origin and (origin / "snapshots" / "before.json").is_file():
        before = json.loads((origin / "snapshots" / "before.json").read_text())
    elif origin:
        notes.append(f"{origin.name} has no snapshots/before.json")
    else:
        notes.append("no run folder found for this room")
    man = json.loads((origin / "manifest.json").read_text()) if origin else {}
    if man and task.version != man["task"].get("version"):
        notes.append(f"the task is now version {task.version}; the run was graded at version {man['task'].get('version')}")
    skipped = unevaluable(task, before)
    scratch = Path(out_dir) if out_dir else Path(tempfile.mkdtemp(prefix="hc-grade-"))
    scratch.mkdir(parents=True, exist_ok=True)
    trace = EventLog(scratch / "trace.jsonl", cname)
    try:
        sb = Sandbox(cname.removeprefix("hc-"), info["Config"]["Image"], trace,
                     resources=man.get("resources") or task.resources, run_dir=scratch)
        sb.ip = sb._inspect_ip()
        if not restart and task.grading["restart"]:
            notes.append("the reboot this room's grading normally does was skipped (--no-restart): checks that only "
                         "prove something after a restart are not faithful")
        after = snapshot.take(sb, task.watch, "after", scratch)
        result = runner.grade_sandbox(task, sb, scratch, before, after, detail=True, restart=restart)
    finally:
        trace.close()
    not_evaluated = [{"id": c["id"], "why": c["detail"]} for c in result["checks"] if c["skipped"] or c["infra_error"]]
    for s in skipped:  # said in advance, and again here if the grader skipped it for the same reason
        if s["id"] not in {n["id"] for n in not_evaluated}:
            not_evaluated.append(s)
    info_out = {"container": cname, "task": task.id, "origin": str(origin) if origin else None, "counted": False,
                "passed": result["passed"], "score": result["score"], "notes": notes, "not_evaluated": not_evaluated,
                "restart": restart and bool(task.grading["restart"])}
    (scratch / "grades.json").write_text(json.dumps(result, indent=1))
    (scratch / "grade.json").write_text(json.dumps(info_out, indent=1))
    if not out_dir:
        shutil.rmtree(scratch, ignore_errors=True)
    return {"info": info_out, "result": result, "dir": str(scratch) if out_dir else None}
