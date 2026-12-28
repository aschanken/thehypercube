"""How the Operator and the Warden reach Claude: this machine's Claude sign-in, or an Anthropic API key.

The choice lives in claude-access.json beside control.json, readable only by its owner:

    {"mode": "login" | "key" | "auto", "api_key": "sk-ant-..."}

`login` uses the Claude Code sign-in on this machine (a subscription's allowance). `key` uses the API key, billed
to its account. `auto` uses the sign-in and, when that is out of allowance or signed out, the key for the next
hour before trying the sign-in again. The key is never sent back to the interface, written to a log or put in a
report: `hint` is its last four characters, and `redactions()` feeds the masking every outgoing text goes through.
"""

from __future__ import annotations

import json
import os
import re
import time
from pathlib import Path

from .auth import config_path

MODES = ("login", "key", "auto")
KEY = re.compile(r"sk-ant-[A-Za-z0-9_-]{20,}")
FALLBACK_SECONDS = 3600
_tripped: dict = {"until": 0.0, "why": ""}


def path() -> Path:
    return config_path().parent / "claude-access.json"


def _load() -> dict:
    try:
        got = json.loads(path().read_text())
    except (OSError, ValueError):
        got = {}
    return {"mode": got.get("mode") if got.get("mode") in MODES else "login", "api_key": str(got.get("api_key") or "")}


def _save(cfg: dict) -> None:
    p = path()
    p.parent.mkdir(parents=True, exist_ok=True)
    tmp = p.with_suffix(".tmp")
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w") as fh:
        json.dump(cfg, fh)
    os.chmod(tmp, 0o600)
    tmp.replace(p)


def update(mode: str | None = None, api_key: str | None = None, forget_key: bool = False) -> dict:
    cfg = _load()
    if forget_key:
        cfg["api_key"] = ""
    if api_key is not None and api_key.strip():
        key = api_key.strip()
        if not KEY.fullmatch(key):
            raise ValueError("that does not look like an Anthropic API key (it should start with sk-ant-)")
        cfg["api_key"] = key
    if mode is not None:
        if mode not in MODES:
            raise ValueError(f"mode must be one of {', '.join(MODES)}")
        cfg["mode"] = mode
    if cfg["mode"] in ("key", "auto") and not cfg["api_key"]:
        raise ValueError("there is no API key on file: add one first" if cfg["mode"] == "key"
                         else "automatic switching needs an API key on file: add one first")
    _save(cfg)
    _tripped.update(until=0.0, why="")
    return public()


def out_of_allowance(message: str | None) -> bool:
    low = (message or "").lower()
    return bool(low) and ("usage limit" in low or "limit reached" in low or "rate limit" in low
                          or "out of" in low and "credit" in low or "quota" in low)


def using() -> str:
    """Which of the two the next call will use: "login" or "key"."""
    cfg = _load()
    if cfg["mode"] == "key":
        return "key"
    if cfg["mode"] == "auto" and cfg["api_key"] and time.time() < _tripped["until"]:
        return "key"
    return "login"


def failed(message: str | None, signed_out: bool = False) -> bool:
    """Tell the switch that a call on the sign-in failed. True when the next call will use the key instead, so
    the caller may try again at once."""
    cfg = _load()
    if cfg["mode"] != "auto" or not cfg["api_key"] or using() == "key":
        return False
    if not (signed_out or out_of_allowance(message)):
        return False
    _tripped.update(until=time.time() + FALLBACK_SECONDS,
                    why="the Claude sign-in is signed out" if signed_out else "the Claude sign-in is out of allowance")
    return True


def env() -> dict[str, str]:
    """Extra environment for the agent process."""
    return {"ANTHROPIC_API_KEY": _load()["api_key"]} if using() == "key" else {}


def redactions() -> list[str]:
    key = _load()["api_key"]
    return [key] if key else []


def public() -> dict:
    """What the interface may know. Never the key."""
    cfg = _load()
    now = using()
    return {"mode": cfg["mode"], "using": now, "has_key": bool(cfg["api_key"]),
            "hint": cfg["api_key"][-4:] if cfg["api_key"] else None,
            "fallback": {"why": _tripped["why"], "until": _tripped["until"]} if cfg["mode"] == "auto" and now == "key" else None}
