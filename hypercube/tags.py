"""Command tags: a harness marks its own bookkeeping commands with a leading `: <word>;` (a shell no-op), e.g.
`: sync; git status --porcelain`, or several words, `: hc-lad sync; ...`. Untagged commands are the agent's own work."""

from __future__ import annotations

import re

# One or more words, e.g. `: sync;` or `: hc-lad sync;` (LocalLad's sync calls), up to 64 characters.
TAG_RE = re.compile(r"^\s*:\s*([A-Za-z0-9][\w.-]*(?:[ \t]+[\w.-]+)*)\s*;")
UNTAGGED = "agent"


def command_tag(cmd: str | None) -> str:
    m = TAG_RE.match(cmd or "")
    return " ".join(m.group(1).split())[:64] if m else UNTAGGED
