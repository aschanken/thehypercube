"""Shared plumbing for the control room's two agents, the Operator and the Warden.

Both run on the Claude Agent SDK with nothing but their own in-process tools: no shell, no file access, no
settings or project files from the machine. The SDK is imported lazily, so the rest of the control room works
without it.
"""

from __future__ import annotations

import json
import os
import tempfile
from pathlib import Path

from . import access
from .auth import config_path

DEFAULT_MODELS = {"operator": "claude-sonnet-5-5", "warden": "claude-opus-5-5", "reader": "claude-haiku-5-5"}
DEFAULT_EFFORT = {"operator": "low", "warden": "high", "reader": "low"}


def setting(role: str, what: str) -> str:
    """Model or effort for a role: HC_OPERATOR_MODEL / HC_WARDEN_EFFORT in the environment, else
    {"models": {...}, "effort": {...}} in control.json, else the default."""
    env = os.environ.get(f"HC_{role.upper()}_{what.upper()}")
    if env:
        return env
    try:
        cfg = json.loads(config_path().read_text())
        got = (cfg.get("models" if what == "model" else "effort") or {}).get(role)
        if got:
            return str(got)
    except (OSError, ValueError):
        pass
    return (DEFAULT_MODELS if what == "model" else DEFAULT_EFFORT)[role]


def tool_result(payload) -> dict:
    text = payload if isinstance(payload, str) else json.dumps(payload, ensure_ascii=False, default=str)
    return {"content": [{"type": "text", "text": text}]}


def tool_error(message: str) -> dict:
    return {"content": [{"type": "text", "text": message}], "is_error": True}


def build_options(role: str, system: str, tools: list, *, server: str = "cube", max_turns: int = 30,
                  partial: bool = True, output_format: dict | None = None):
    """Options for an agent that can call only `tools` (SdkMcpTool objects made with the SDK's @tool)."""
    from claude_agent_sdk import ClaudeAgentOptions, create_sdk_mcp_server

    scratch = Path(tempfile.gettempdir()) / "hypercube-agents"
    scratch.mkdir(exist_ok=True)
    return ClaudeAgentOptions(
        system_prompt=system,
        model=setting(role, "model"),
        effort=setting(role, "effort"),
        tools=[],                                    # no built-in tools at all
        mcp_servers={server: create_sdk_mcp_server(server, tools=tools)},
        strict_mcp_config=True,                      # and no MCP servers from the machine's own config
        allowed_tools=[f"mcp__{server}__{t.name}" for t in tools],
        permission_mode="dontAsk",                   # anything not listed above is refused, never prompted for
        setting_sources=[],                          # no user or project settings, hooks or CLAUDE.md
        skills=[],
        cwd=str(scratch),
        max_turns=max_turns,
        include_partial_messages=partial,
        output_format=output_format,
        env=access.env(),                            # the API key, when that is how Claude is reached
    )


class Translator:
    """SDK messages in, interface events out: `text` deltas, `tool` calls, and a closing `done`."""

    def __init__(self, server: str = "cube"):
        self.prefix = f"mcp__{server}__"
        self._streamed = False

    def __call__(self, msg) -> list[dict]:
        kind = type(msg).__name__
        out: list[dict] = []
        if kind == "StreamEvent":
            ev = msg.event or {}
            delta = ev.get("delta") or {}
            if ev.get("type") == "content_block_delta" and delta.get("type") == "text_delta" and delta.get("text"):
                self._streamed = True
                out.append({"type": "text", "delta": delta["text"]})
        elif kind == "AssistantMessage":
            if getattr(msg, "parent_tool_use_id", None):
                return out
            said = False
            for blk in msg.content or []:
                bk = type(blk).__name__
                if bk == "TextBlock" and blk.text:
                    said = True
                    if not self._streamed:  # no deltas arrived for it, so send it whole
                        out.append({"type": "text", "delta": blk.text})
                elif bk == "ToolUseBlock":
                    name = blk.name[len(self.prefix):] if blk.name.startswith(self.prefix) else blk.name
                    out.append({"type": "tool", "name": name, "input": blk.input})
            if said:
                out.append({"type": "text_end"})
            self._streamed = False
            if getattr(msg, "error", None):
                out.append({"type": "error", "message": explain(str(msg.error))})
        elif kind == "ResultMessage":
            out.append({"type": "done", "is_error": bool(msg.is_error), "cost_usd": msg.total_cost_usd,
                        "duration_ms": msg.duration_ms, "turns": msg.num_turns,
                        "structured": getattr(msg, "structured_output", None),
                        "message": explain(msg.result or "") if msg.is_error else None})
        return out


def explain(error: str) -> str:
    """A failure the person can act on."""
    low = error.lower()
    if access.using() == "key" and ("authentication" in low or "api key" in low or "unauthor" in low or "x-api-key" in low):
        return "Anthropic refused the API key on file. Check it in Claude access (top bar), or switch back to the Claude sign-in."
    if access.using() == "key" and ("credit balance" in low or "billing" in low):
        return "The API key's account has no credit left. Add credit at console.anthropic.com, or switch back to the Claude sign-in."
    if "authentication" in low or "login" in low or "api key" in low or "unauthor" in low or "oauth" in low:
        return ("Claude is not signed in on this machine. Run `claude` there once and sign in (or `claude setup-token`), "
                "then try again.")
    if "rate" in low and "limit" in low or "usage limit" in low:
        return "Claude's usage limit has been reached for now. Try again later."
    return error.strip()[:500] or "the agent stopped without saying why"
