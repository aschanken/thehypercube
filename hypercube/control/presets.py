"""Launch presets: a name and a whole launch (subject, rooms, terms), so a launch does not start from a blank form.

An entry saved by the Operator, or before presets held the whole launch, has only a label and an agent."""

from __future__ import annotations

import json
import os
import re
import time
from pathlib import Path

NAME = re.compile(r"^[A-Za-z0-9][A-Za-z0-9 ._,+()-]{0,63}$")


class Presets:
    def __init__(self, path: Path | None = None):
        self.path = Path(path or os.environ.get("HC_CONTROL_PRESETS")
                         or Path.home() / ".config" / "hypercube" / "presets.json")

    def _all(self) -> dict:
        try:
            data = json.loads(self.path.read_text())
            return data if isinstance(data, dict) else {}
        except (OSError, ValueError):
            return {}

    def list(self) -> list[dict]:
        return [{"name": k, **v} for k, v in sorted(self._all().items())]

    def put(self, name: str, body: dict) -> dict:
        if not NAME.match(name or ""):
            raise KeyError(name)
        body = body if isinstance(body, dict) else {}
        entry = {"label": str(body.get("label") or name)[:64],
                 "agent": body.get("agent") if isinstance(body.get("agent"), dict) else {},
                 "notes": str(body.get("notes") or "")[:2000]}
        config = body.get("config")
        if isinstance(config, dict):       # the launch bay's form as it stood; checked when it is launched, not here
            config = json.loads(json.dumps(config))
            if isinstance(config.get("agent"), dict):
                config["agent"].pop("api_key", None)
                entry["agent"] = entry["agent"] or dict(config["agent"])
            if len(json.dumps(config)) > 40000:
                raise ValueError("the preset is too large")
            entry["config"] = config
        entry["agent"].pop("api_key", None)  # keys live in the environment, never in this file
        entry["saved"] = time.time()
        data = self._all()
        data[name] = entry
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.path.write_text(json.dumps(data, indent=1))
        return {"name": name, **entry}

    def delete(self, name: str) -> None:
        data = self._all()
        if name not in data:
            raise KeyError(name)
        del data[name]
        self.path.write_text(json.dumps(data, indent=1))
