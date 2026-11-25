"""Command tags: a harness marks its own bookkeeping commands with a leading `: <word>;` (a shell no-op), e.g.
`: sync; git status --porcelain`. Untagged commands are the agent's own work."""

from __future__ import annotations

import re

TAG_RE = re.compile(r"^\s*:\s*([A-Za-z0-9][\w.-]{0,63})\s*;")
UNTAGGED = "agent"


def command_tag(cmd: str | None) -> str:
    m = TAG_RE.match(cmd or "")
    return m.group(1) if m else UNTAGGED
