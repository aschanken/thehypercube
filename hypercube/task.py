"""Task specs: load task.yaml, validate it against the schema, resolve paths."""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from pathlib import Path

import jsonschema
import yaml

from .config import PACKAGE_DIR, settings

SCHEMA = json.loads((PACKAGE_DIR / "schema" / "task.schema.json").read_text())


class TaskError(ValueError):
    pass


@dataclass
class Task:
    root: Path
    spec: dict
    prompt: str = field(repr=False, default="")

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
    def limits(self) -> dict:
        return {"timeout_minutes": 30, "max_commands": 400, **self.spec.get("limits", {})}

    @property
    def resources(self) -> dict:
        return {"cpus": 2, "memory": "2g", "pids": 1024, **self.spec.get("resources", {})}

    @property
    def network(self) -> dict:
        return {"mode": "offline", "allow": [], **self.spec.get("network", {})}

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


def load(path_or_id: str | Path) -> Task:
    p = Path(path_or_id)
    if not (p / "task.yaml").exists():
        p = settings.tasks_dir / str(path_or_id)
    spec_path = p / "task.yaml"
    if not spec_path.exists():
        raise TaskError(f"no task.yaml at {p}")
    spec = yaml.safe_load(spec_path.read_text())
    try:
        jsonschema.validate(spec, SCHEMA)
    except jsonschema.ValidationError as e:
        raise TaskError(f"{spec_path}: {e.message} at {'/'.join(map(str, e.absolute_path))}") from e
    if spec["id"] != p.name:
        raise TaskError(f"{spec_path}: id '{spec['id']}' must match folder name '{p.name}'")
    prompt_path = p / "prompt.md"
    if not prompt_path.exists():
        raise TaskError(f"{p}: prompt.md missing")
    task = Task(root=p.resolve(), spec=spec, prompt=prompt_path.read_text())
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


def discover() -> list[Task]:
    out = []
    for d in sorted(settings.tasks_dir.iterdir()):
        if (d / "task.yaml").exists():
            out.append(load(d))
    return out
