"""Launch presets: a name and a whole launch (subject, rooms, terms), so a launch does not start from a blank form.

An entry saved by the Operator, or before presets held the whole launch, has only a label and an agent."""

from __future__ import annotations

import http.client
import json
import os
import re
import time
import urllib.request
from pathlib import Path

NAME = re.compile(r"^[A-Za-z0-9][A-Za-z0-9 ._,+()-]{0,63}$")


# Built in: agents inside the room, on whatever model Talent's server on this machine has loaded. Each kit's
# launcher asks that server for its model when a run starts, so the preset never names one; what is resolved here
# is the subject's name, read live each time the presets are listed, so the series is filed under the right model.
TALENT_URL = "http://127.0.0.1:8091"
TALENT_API_URL = "http://127.0.0.1:7420"
PI_ON_TALENT = "pi on Talent's model"
LOCALLAD_ON_TALENT = "locallad on Talent's model"


def model_part(model: str) -> str:
    """A served model's id as a subject's model part: the same letters, cut to what a name may hold."""
    return re.sub(r"[^A-Za-z0-9 ._:+-]+", "-", model).strip("-. ")[:48].rstrip("-. ")


def talent_model_url() -> str:
    """The local model server Talent is serving right now, from HC_TALENT_MODEL_URL, Talent's /api/settings, or 8091."""
    explicit = (os.environ.get("HC_TALENT_MODEL_URL") or "").strip()
    if explicit:
        return explicit
    talent = (os.environ.get("HC_TALENT_URL") or TALENT_API_URL).strip().rstrip("/")
    if talent:
        try:
            opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
            req = urllib.request.Request(f"{talent}/api/settings", headers={"User-Agent": "hypercube-presets"})
            with opener.open(req, timeout=1.5) as r:
                data = json.loads(r.read(256_000).decode("utf-8", "replace"))
            ep = data["settings"]["endpoint"]
            base = str(ep.get("baseUrl") or "").strip()
            if ep.get("preset") != "cloud" and re.match(r"^https?://", base):
                return re.sub(r"/v\d+/?$", "", base.rstrip("/"))
        # whatever else may be listening there answers something else: that is no Talent
        except (OSError, ValueError, LookupError, TypeError, AttributeError, http.client.HTTPException):
            pass
    return TALENT_URL


def builtin(served=None) -> list[dict]:
    """The built-in presets, each with what its model server says right now. `served(url)` gives (model, detail)."""
    from .. import inference
    url = (os.environ.get("HC_TALENT_MODEL_URL") or TALENT_URL).strip() if served is not None else talent_model_url()
    model, detail = (served or inference.served_model)(url)
    part = model_part(model) if model else ""
    info = {"url": url, "model": model, "part": part or None, "detail": detail}
    pi_cfg = {"label": "", "subject": {"harness": "pi", "model": part, "setup": "in-room"}, "tasks": [], "repeat": 3, "parallel": 1,
              "order": "listed", "agent": {"adapter": "console", "command": "pi-room {prompt_file}", "kit": "pi", "size": "120x36"},
              "diagnostics": {"checkpoints": False, "phases": False, "grader_detail": False, "model_log": url}}
    lad_cfg = {"label": "", "subject": {"harness": "locallad", "model": part, "setup": "in-room"}, "tasks": [], "repeat": 3, "parallel": 1,
               "order": "listed", "agent": {"adapter": "console", "command": "locallad-room {prompt_file}", "kit": "locallad", "size": "120x36"},
               "diagnostics": {"checkpoints": True, "phases": True, "grader_detail": True, "model_log": url}}
    return [
        {"name": PI_ON_TALENT, "builtin": True, "label": "", "agent": dict(pi_cfg["agent"]), "notes": "", "config": pi_cfg, "served": dict(info)},
        {"name": LOCALLAD_ON_TALENT, "builtin": True, "label": "", "agent": dict(lad_cfg["agent"]), "notes": "", "config": lad_cfg, "served": dict(info)},
    ]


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
