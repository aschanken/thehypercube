"""Whether the Claude Agent SDK can run here (the Operator and the Warden use it)."""

from __future__ import annotations

import os
from pathlib import Path


def status() -> dict:
    try:
        import claude_agent_sdk  # noqa: F401
    except ImportError:
        return {"ready": False, "sdk": False, "detail": "claude-agent-sdk is not installed: pip install -e '.[control]'"}
    for var, what in (("ANTHROPIC_API_KEY", "an API key"), ("CLAUDE_CODE_OAUTH_TOKEN", "a Claude Code token"),
                      ("ANTHROPIC_AUTH_TOKEN", "an auth token")):
        if os.environ.get(var):
            return {"ready": True, "sdk": True, "detail": f"using {what} from the environment"}
    home = Path(os.environ.get("CLAUDE_CONFIG_DIR") or Path.home() / ".claude")
    if (home / ".credentials.json").exists():
        return {"ready": True, "sdk": True, "detail": "using this machine's Claude Code login"}
    return {"ready": False, "sdk": True,
            "detail": "no Claude login found on this machine: run `claude` once and sign in, or `claude setup-token`"}
