"""Whether the Claude Agent SDK can run here (the Operator and the Warden use it).

There is no cheap, portable way to ask "is Claude signed in": the login may be an environment variable, a
credentials file, the macOS keychain or something the host provides. So this reports what it can see, and
remembers how the last real call went: that is the only answer that is always right.
"""

from __future__ import annotations

import os
import time
from pathlib import Path

_last: dict = {"ok": None, "detail": "", "at": None}


def note(ok: bool, detail: str = "") -> None:
    """Record the outcome of a real call."""
    _last.update(ok=ok, detail=detail, at=time.time())


def reset() -> None:
    """Forget the last outcome: how Claude is reached has just changed."""
    _last.update(ok=None, detail="", at=None)


def signed_out(message: str | None) -> bool:
    return bool(message) and "not signed in" in message


def status() -> dict:
    """`ready` is False only when Claude certainly cannot run: no SDK, or the last call found no login."""
    try:
        import claude_agent_sdk  # noqa: F401
    except ImportError:
        return {"ready": False, "sdk": False, "login": "none",
                "detail": "claude-agent-sdk is not installed: pip install -e '.[control]'"}
    from . import access
    acc = access.public()
    if acc["using"] == "key" and _last["ok"] is None:
        return {"ready": True, "sdk": True, "login": "found", "access": acc,
                "detail": f"using the Anthropic API key ending {acc['hint']}"}
    out = _status()
    out["access"] = acc
    return out


def _status() -> dict:
    if _last["ok"] is False and time.time() - _last["at"] < 300:   # worth another try after a while: it may be fixed
        return {"ready": False, "sdk": True, "login": "none", "detail": _last["detail"]}
    if _last["ok"]:
        return {"ready": True, "sdk": True, "login": "working", "detail": "Claude answered"}
    for var, what in (("ANTHROPIC_API_KEY", "an API key"), ("CLAUDE_CODE_OAUTH_TOKEN", "a Claude Code token"),
                      ("ANTHROPIC_AUTH_TOKEN", "an auth token")):
        if os.environ.get(var):
            return {"ready": True, "sdk": True, "login": "found", "detail": f"using {what} from the environment"}
    home = Path(os.environ.get("CLAUDE_CONFIG_DIR") or Path.home() / ".claude")
    if (home / ".credentials.json").exists():
        return {"ready": True, "sdk": True, "login": "found", "detail": "using this machine's Claude Code login"}
    return {"ready": True, "sdk": True, "login": "unknown",
            "detail": "no Claude login was found where one usually is; the first message will tell. "
                      "If it fails, run `claude` on this machine once and sign in."}
