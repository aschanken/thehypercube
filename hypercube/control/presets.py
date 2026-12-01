"""Launch presets: a name and a whole launch (subject, rooms, terms), so a launch does not start from a blank form.

An entry saved by the Operator, or before presets held the whole launch, has only a label and an agent."""

from __future__ import annotations

import functools
import http.client
import json
import logging
import os
import re
import time
import urllib.request
from pathlib import Path

NAME = re.compile(r"^[A-Za-z0-9][A-Za-z0-9 ._,+()-]{0,63}$")


log = logging.getLogger(__name__)

# Live presets (the API calls them `builtin`: the server makes them, the launch bay never stores them) are defined
# in a file of this machine's own, never in the repository: a launch in the room whose model is whatever its server
# is serving. The kit's launcher asks for the model when a run starts, so an entry never names one; what is resolved
# here is the subject's name, read live each time the presets are listed, so the series is filed under the right model.
DIAGNOSTICS = ("checkpoints", "phases", "grader_detail", "audit_scripts")
_URL = re.compile(r"^https?://")


def model_part(model: str) -> str:
    """A served model's id as a subject's model part: the same letters, cut to what a name may hold."""
    return re.sub(r"[^A-Za-z0-9 ._:+-]+", "-", model).strip("-. ")[:48].rstrip("-. ")


def model_url(named: str, follow: str | None) -> str:
    """The model server an entry means just now.

    Args:
        named: The entry's `model_server`.
        follow: Optionally, the address of a settings document `{"settings": {"endpoint": {"baseUrl": ...}}}`
            served by an application whose model server should be used instead, unless its `preset` is `cloud`.

    Returns:
        The followed application's local endpoint without its version path, or `named` when there is none to follow
        or it does not answer like that.
    """
    if follow:
        try:
            opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
            req = urllib.request.Request(follow, headers={"User-Agent": "hypercube-presets"})
            with opener.open(req, timeout=1.5) as r:
                data = json.loads(r.read(256_000).decode("utf-8", "replace"))
            ep = data["settings"]["endpoint"]
            base = str(ep.get("baseUrl") or "").strip()
            if ep.get("preset") != "cloud" and _URL.match(base):
                return re.sub(r"/v\d+/?$", "", base.rstrip("/"))
        # whatever else may be listening there answers something else: nothing to follow
        except (OSError, ValueError, LookupError, TypeError, AttributeError, http.client.HTTPException):
            pass
    return named


def _problem(e) -> str | None:
    """What is wrong with a live preset's entry, or None."""
    if not isinstance(e, dict):
        return "is not an object"
    for key in ("name", "harness", "kit", "command", "model_server"):
        if not isinstance(e.get(key), str) or not e[key].strip():
            return f"needs a {key}"
    if len(e["name"]) > 64:
        return "has a name over 64 characters"
    if not _URL.match(e["model_server"]):
        return "has a model_server that is not an http(s) address"
    if "follow" in e and not (isinstance(e["follow"], str) and _URL.match(e["follow"])):
        return "has a follow that is not an http(s) address"
    if "setup" in e and not isinstance(e["setup"], str):
        return "has a setup that is not text"
    d = e.get("diagnostics", {})
    if not isinstance(d, dict) or any(k not in DIAGNOSTICS or not isinstance(v, bool) for k, v in d.items()):
        return f"has diagnostics other than true or false for {', '.join(DIAGNOSTICS)}"
    return None


def live_entries(path: Path | None = None) -> list[dict]:
    """The good entries of the live presets file (`HC_LIVE_PRESETS`); what is wrong with the others is logged."""
    path = Path(path or os.environ.get("HC_LIVE_PRESETS")
                or Path.home() / ".config" / "hypercube" / "live-presets.json")
    try:
        entries = json.loads(path.read_text())["presets"]
        if not isinstance(entries, list):
            raise ValueError('"presets" is not a list')
    except FileNotFoundError:
        return []
    except (OSError, ValueError, LookupError, TypeError) as e:
        log.warning("live presets: %s cannot be read: %s", path, e)
        return []
    good: dict[str, dict] = {}
    for n, e in enumerate(entries, 1):
        problem = _problem(e) or ("repeats a name" if e["name"] in good else None)
        if problem:
            log.warning("live presets: %s: entry %d %s; skipped", path, n, problem)
        else:
            good[e["name"]] = e
    return list(good.values())


def builtin(served=None, path: Path | None = None) -> list[dict]:
    """The live presets, each with what its model server says right now. `served(url)` gives (model, detail)."""
    from .. import inference
    ask = functools.cache(served or inference.served_model)   # two entries on one server ask it once
    out = []
    for e in live_entries(path):
        url = model_url(e["model_server"], e.get("follow"))
        model, detail = ask(url)
        part = model_part(model) if model else ""
        config = {"label": "", "subject": {"harness": e["harness"], "model": part, "setup": e.get("setup", "in-room")},
                  "tasks": [], "repeat": 3, "parallel": 1, "order": "listed",
                  "agent": {"adapter": "console", "command": e["command"], "kit": e["kit"], "size": "120x36"},
                  "diagnostics": {**dict.fromkeys(DIAGNOSTICS, False), **e.get("diagnostics", {}), "model_log": url}}
        out.append({"name": e["name"], "builtin": True, "label": "", "agent": dict(config["agent"]), "notes": "",
                    "config": config, "served": {"url": url, "model": model, "part": part or None, "detail": detail}})
    return out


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
        # `checked` (hypercube preset check) is never written by a client: the stamp kept is the one on file, which
        # is bound to the hash of the config it checked, so a changed config makes it stale by itself
        if isinstance(data.get(name), dict) and isinstance(data[name].get("checked"), dict):
            entry["checked"] = data[name]["checked"]
        data[name] = entry
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.path.write_text(json.dumps(data, indent=1))
        return {"name": name, **entry}

    def set_checked(self, name: str, stamp: dict | None) -> None:
        """Write (or, with None, remove) the check stamp of a saved preset (hypercube/presetfiles.py)."""
        data = self._all()
        if name not in data:
            raise KeyError(name)
        if stamp is None:
            data[name].pop("checked", None)
        else:
            data[name]["checked"] = stamp
        self.path.write_text(json.dumps(data, indent=1))

    def delete(self, name: str) -> None:
        data = self._all()
        if name not in data:
            raise KeyError(name)
        del data[name]
        self.path.write_text(json.dumps(data, indent=1))
