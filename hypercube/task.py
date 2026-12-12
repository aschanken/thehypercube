"""Task specs: load task.yaml, validate it against the schema, resolve paths."""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from pathlib import Path

import jsonschema
import yaml

from . import onefile
from .config import PACKAGE_DIR, settings

SCHEMA = json.loads((PACKAGE_DIR / "schema" / "task.schema.json").read_text())


class TaskError(ValueError):
    pass


ORIGINS = ("stock", "added")


@dataclass
class Task:
    root: Path
    spec: dict
    prompt: str = field(repr=False, default="")
    # "stock": a room of the suite (tasks/, tracked). "added": a room an operator added (local/rooms/, never tracked).
    origin: str = "stock"
    # "folder": a room folder. "file": a one-file room (<id>.room.yaml), unpacked into a folder; `source` is the path its
    # author edits (the folder itself for a folder room).
    form: str = "folder"
    source: Path | None = None

    # ---- convenience accessors ----
    @property
    def id(self) -> str:
        return self.spec["id"]

    @property
    def version(self) -> int:
        return self.spec.get("version", 1)

    @property
    def status(self) -> str:
        return self.spec.get("status", "ready")

    @property
    def template(self) -> str | None:
        return self.spec.get("template")

    @property
    def in_all(self) -> bool:
        """Whether the `all` selector takes this room: ready stock rooms, unless task.yaml says `all: false`."""
        return self.origin == "stock" and self.status == "ready" and self.spec.get("all", True) is not False

    @property
    def limits(self) -> dict:
        return {"timeout_minutes": 30, "max_commands": 400, **self.spec.get("limits", {})}

    @property
    def resources(self) -> dict:
        return {"cpus": 2, "memory": "2g", "pids": 1024, **self.spec.get("resources", {})}

    @property
    def network(self) -> dict:
        return {"mode": "offline", "allow": [], **self.spec.get("network", {})}

    @property
    def needs(self) -> list[dict]:
        from .needs import check
        return check(self.spec.get("needs"))

    @property
    def watch(self) -> list[str]:
        return self.spec.get("watch", ["/workspace"])

    @property
    def grading(self) -> dict:
        return {"restart": False, "pass_threshold": 1.0, "checks": [], **self.spec.get("grading", {})}

    @property
    def env_dir(self) -> Path:
        return self.root / "env"

    @property
    def fixtures_dir(self) -> Path:
        return self.root / "fixtures"

    @property
    def solution_dir(self) -> Path:
        return self.root / "solution"

    @property
    def grader_dir(self) -> Path:
        return self.root / "grader"

    def service_dir(self, name: str) -> Path:
        return self.root / "services" / name


def _inside(p: Path, folder: Path) -> bool:
    try:
        p.resolve().relative_to(Path(folder).resolve())
        return True
    except (ValueError, OSError):
        return False


def locate(path_or_id: str | Path) -> tuple[Path, str]:
    """(folder, origin) for a room: a folder holding task.yaml, else a stock room by id, else an added room by id.
    A stock room wins over an added room of the same id (`hypercube room list` names the clash)."""
    p = Path(path_or_id)
    if (p / "task.yaml").exists():
        return p, ("added" if _inside(p, settings.rooms_dir) and not _inside(p, settings.tasks_dir) else "stock")
    name = str(path_or_id)
    if "/" not in name and (Path(settings.tasks_dir) / name / "task.yaml").exists():
        return Path(settings.tasks_dir) / name, "stock"
    if "/" not in name:
        folder = Path(settings.rooms_dir) / name
        one = Path(settings.rooms_dir) / (name + onefile.SUFFIX)
        if one.is_file() and folder.exists():
            raise TaskError(f"room {name!r} is both a folder and a one-file room ({one.name}): remove one of them")
        if (folder / "task.yaml").exists():
            return folder, "added"
        if one.is_file():
            try:
                return onefile.unpack(one), "added"
            except (onefile.OneFileError, OSError) as e:
                raise TaskError(str(e)) from None
    raise TaskError(f"no room {name!r}: it is neither a stock room in {settings.tasks_dir} nor an added room in "
                    f"{settings.rooms_dir} (see `hypercube room list`)")


def load(path_or_id: str | Path, origin: str | None = None) -> Task:
    """Load a room by folder or id. `origin` says where it came from when the caller knows (the control room's store
    reads its own folders); otherwise it is worked out from the folder."""
    p = Path(path_or_id)
    if not (p / "task.yaml").exists() and origin is None:
        p, origin = locate(path_or_id)
    elif origin is None:
        origin = locate(p)[1]
    spec_path = p / "task.yaml"
    if not spec_path.exists():
        raise TaskError(f"no task.yaml at {p}")
    try:
        spec = yaml.safe_load(spec_path.read_text())
    except yaml.YAMLError as e:
        raise TaskError(onefile.plain_yaml_error(e, str(spec_path))) from None
    if not isinstance(spec, dict):
        raise TaskError(f"{spec_path}: must hold a mapping (id: ..., title: ..., ...)")
    try:
        jsonschema.validate(spec, SCHEMA)
    except jsonschema.ValidationError as e:
        raise TaskError(f"{spec_path}: {e.message} at {'/'.join(map(str, e.absolute_path))}") from e
    if spec["id"] != p.name:
        raise TaskError(f"{spec_path}: id '{spec['id']}' must match folder name '{p.name}'")
    prompt_path = p / "prompt.md"
    if not prompt_path.exists():
        raise TaskError(f"{p}: prompt.md missing")
    src = onefile.source_of(p) if (p / onefile.MARKER).exists() else None
    task = Task(root=p.resolve(), spec=spec, prompt=prompt_path.read_text(), origin=origin,
                form="file" if src else "folder", source=src or p.resolve())
    if task.status == "ready":
        for need in ("env/Dockerfile", "solution/solve.sh"):
            if not (p / need).exists():
                raise TaskError(f"{p}: {need} missing (required for status: ready)")
        if not task.grading["checks"]:
            raise TaskError(f"{p}: a ready task needs at least one grading check")
    ids = [c["id"] for c in task.grading["checks"]]
    if len(ids) != len(set(ids)):
        raise TaskError(f"{p}: duplicate check ids")
    return task


def added(rooms_dir: Path | None = None, stock_ids=(), problems: list | None = None) -> list[Task]:
    """The added rooms, in id order: room folders, and one-file rooms (<id>.room.yaml, unpacked on the way). A broken
    one, one whose id is a stock room's, or one that is both a folder and a file, is left out and described in
    `problems` ({id, folder, problem}): an operator's half-made room must never take a listing, the control room or a
    campaign down."""
    folder = Path(rooms_dir or settings.rooms_dir)
    out = []
    if not folder.is_dir():
        return out

    def problem(rid, where, text):
        if problems is not None:
            problems.append({"id": rid, "folder": str(where), "problem": text})
    folders = {d.name: d for d in folder.iterdir() if d.is_dir() and not d.name.startswith(".") and (d / "task.yaml").exists()}
    files = {f.name[: -len(onefile.SUFFIX)]: f for f in folder.iterdir()
             if f.name.endswith(onefile.SUFFIX) and not f.name.startswith(".") and f.is_file()}
    for rid in sorted(set(folders) | set(files)):
        where = folders.get(rid) or files[rid]
        if rid in stock_ids:
            problem(rid, where, "its id is a stock room's: rename it and its id (hypercube room new <other-id> starts a "
                                "fresh one)")
            continue
        if rid in folders and rid in files:
            problem(rid, where, f"it is both a folder ({rid}/) and a one-file room ({rid}{onefile.SUFFIX}): remove one")
            continue
        try:
            d = folders[rid] if rid in folders else onefile.unpack(files[rid])
            out.append(load(d, origin="added"))
        except (TaskError, onefile.OneFileError, OSError) as e:
            problem(rid, where, str(e))
    return out


def discover(problems: list | None = None) -> list[Task]:
    """Stock rooms, then added rooms. A broken stock room is an error; a broken added room is skipped (see `added`)."""
    out = []
    for d in sorted(settings.tasks_dir.iterdir()):
        if (d / "task.yaml").exists():
            out.append(load(d, origin="stock"))
    return out + added(settings.rooms_dir, {t.id for t in out}, problems)
