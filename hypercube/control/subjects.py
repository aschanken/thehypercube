"""Who a run is by: harness, model and setup, in place of one label that mashes them together.

A subject is three plain parts:

    harness   the program that drives the model          pi, claude, locallad
    model     what is being tested                       haiku, deepseek-flash, bonsai-2.5
    setup     whatever else was changed, if anything     remote, low effort

A run only records its label and its agent (adapter and command). The parts are read from those: the command names
the program and often the model, and a label written the old way (`pi-haiku-3`, `locallad-r2-ud-q4ks`,
`smoke2-sonnet`) gives the rest once its counters are taken off. That reading is a guess and says so; a label's
parts can be set by hand, and a launch from the control room sets them itself. Both are kept in subjects.json
beside control.json, keyed by label.

A series is one campaign. Runs started loose are gathered into series too, so that old runs can be compared: runs
under one label belong together until a gap of six hours. The counters people put in labels (`-2`, `r2`) are what
series replace, so they never become part of a subject.
"""

from __future__ import annotations

import json
import os
import re
import shlex
import statistics
from pathlib import Path

from .auth import config_path

BASELINE = {"reference": ("Reference", "the answer key"), "noop": ("Do nothing", "touches nothing"),
            "decoy": ("Decoy", "a wrong solution the room must catch")}
# A preset's smoke check (`hypercube preset check --smoke`): a real agent, one attempt in the antechamber, filed under
# this label as a baseline so it is never a subject or a series.
SMOKE_LABEL = "preset-check"
SMOKE = ("Preset check", "one attempt in the antechamber")
# An agent's install (`hypercube agent install`) makes one attempt in the antechamber too, a baseline in the same way.
CHECK_LABELS = {SMOKE_LABEL: SMOKE, "agent-install": ("Agent install", "one attempt in the antechamber")}
KNOWN = ("pi", "claude", "codex", "aider", "gemini", "opencode", "goose", "amp", "cursor-agent", "qwen", "crush", "talent")
SHELLS = {"sh", "bash", "zsh", "env", "exec", "time", "timeout", "nice", "python", "python3", "node", "npx", "uv", "uvx", "sudo"}
COUNTER = re.compile(r"^(r\d+|v\d+|\d+|run\d*|try\d*|round\d*)$")
TRIAL = re.compile(r"^(smoke\d*|trial\d*|test\d*|probe\d*|check\d*|flake)$")
SETUPS = {"remote", "local", "offline", "online", "low", "medium", "high", "xhigh", "max", "think", "nothink", "raw"}
PART = re.compile(r"^[A-Za-z0-9][A-Za-z0-9 ._:+-]{0,47}$")
SERIES_GAP = 6 * 3600


def path() -> Path:
    return Path(os.environ.get("HC_CONTROL_SUBJECTS") or config_path().parent / "subjects.json")


def _tokens(command: str) -> list[str]:
    try:
        return shlex.split(command, comments=False, posix=True)
    except ValueError:
        return command.split()


def _program(tokens: list[str]) -> tuple[str | None, list[str]]:
    """The agent program in a command template, and any setup words its script name carries."""
    names = []
    skip = False
    for i, t in enumerate(tokens):
        if skip or t in ("&&", ";", "||", "|"):
            skip = False
            continue
        if t == "cd":
            skip = True
            continue
        if "=" in t and re.match(r"^[A-Za-z_][A-Za-z0-9_]*=", t) or t.startswith(("-", "{", "$", '"', "'")):
            continue
        base = t.rsplit("/", 1)[-1]
        stem = re.sub(r"\.(sh|py|js|mjs|ts|rb|pl)$", "", base)
        if not stem or stem in SHELLS or not re.match(r"^[A-Za-z0-9_.-]+$", stem):
            continue
        names.append(stem.lower())
    for n in names:
        if n in KNOWN:
            return n, []
    if not names:
        return None, []
    parts = [p for p in re.split(r"[-_]", names[0]) if p and p not in ("run", "start", "agent", "wrapper", "launch")]
    extra = [p for p in parts[1:] if p in SETUPS]
    return (parts[0] if parts else names[0]), extra


def _model_flag(tokens: list[str]) -> str | None:
    for i, t in enumerate(tokens):
        v = None
        if t in ("--model", "-m") and i + 1 < len(tokens):
            v = tokens[i + 1]
        elif t.startswith("--model="):
            v = t.split("=", 1)[1]
        if v and not v.startswith(("{", "$", "-")):
            return v.rsplit("/", 1)[-1].strip() or None
    return None


def derive(label: str | None, agent: dict | None) -> dict:
    """The parts of a subject as far as a run's own record gives them."""
    agent = agent or {}
    adapter = agent.get("adapter")
    if adapter in BASELINE:
        name, what = BASELINE[adapter]
        return {"harness": "baseline", "model": name, "setup": [what], "trial": False, "baseline": True, "guessed": False}
    if label in CHECK_LABELS:
        name, what = CHECK_LABELS[label]
        return {"harness": "baseline", "model": name, "setup": [what], "trial": False, "baseline": True, "guessed": False}
    tokens = _tokens(str(agent.get("command") or ""))
    harness, setup = _program(tokens) if tokens else (None, [])
    if agent.get("harness"):   # an installed agent (agents.py) names its harness; its command starts with hc-launch
        harness, setup = str(agent["harness"]), []
    model = _model_flag(tokens) or agent.get("model")
    if adapter == "openai-tools":
        harness = harness or "openai-tools"
    words = [w for w in re.split(r"[-_/ ]+", (label or "").lower()) if w]
    # a version like 2.5 belongs to the word before it (bonsai-2.5), a bare counter does not (haiku-3)
    trial = any(TRIAL.match(w) for w in words)
    rest = []
    for w in words:
        if TRIAL.match(w) or (COUNTER.match(w) and "." not in w):
            continue
        if w in SETUPS:
            if w not in setup:
                setup.append(w)
            continue
        rest.append(w)
    if harness is None and rest:
        harness = rest[0]
    if rest and harness and rest[0] == harness:
        rest = rest[1:]
    if not model:
        model = "-".join(rest) or None
    return {"harness": harness or "unknown", "model": str(model or label or "unknown"), "setup": setup, "trial": trial,
            "baseline": False, "guessed": True}


def clean(raw: dict) -> dict:
    """Parts as given by hand or by a launch; ValueError says which is wrong."""
    out = {}
    for k in ("harness", "model"):
        v = str(raw.get(k) or "").strip()
        if not PART.match(v):
            raise ValueError(f"{k}: letters, digits, space, dot, dash, up to 48 characters")
        out[k] = v
    setup = raw.get("setup") or []
    if isinstance(setup, str):
        setup = [s.strip() for s in setup.split(",")]
    setup = [str(s).strip() for s in setup if str(s).strip()]
    if len(setup) > 4 or any(not PART.match(s) for s in setup):
        raise ValueError("setup: up to four short notes, separated by commas")
    out["setup"] = setup
    out["trial"] = bool(raw.get("trial"))
    return out


def key(parts: dict) -> str:
    slug = lambda s: re.sub(r"[^a-z0-9.]+", "-", str(s).lower()).strip("-")  # noqa: E731
    return "/".join([slug(parts["harness"]), slug(parts["model"]), *sorted(slug(s) for s in parts.get("setup") or [])])


def label_for(parts: dict) -> str:
    """A label for a launch that only gave the parts: what the runs are filed under on disk."""
    return re.sub(r"[^A-Za-z0-9._-]+", "-", "-".join([parts["harness"], parts["model"], *parts.get("setup", [])])).strip("-")[:64]


def say(parts: dict) -> str:
    return " / ".join([parts["harness"], parts["model"], *([", ".join(parts["setup"])] if parts.get("setup") else [])])


class Names:
    """subjects.json: the parts set for a label, by hand or by a launch."""

    def __init__(self, p: Path | None = None):
        self.path = Path(p) if p else path()
        self._seen: tuple[int, dict] = (-1, {})

    def stamp(self) -> int:
        try:
            return self.path.stat().st_mtime_ns
        except OSError:
            return 0

    def all(self) -> dict:
        s = self.stamp()
        if self._seen[0] != s:
            try:
                data = json.loads(self.path.read_text()) if s else {}
            except (OSError, ValueError):
                data = {}
            self._seen = (s, data if isinstance(data, dict) else {})
        return self._seen[1]

    def put(self, label: str, raw: dict) -> dict:
        parts = clean(raw)
        data = {**self.all(), label: parts}
        self._write(data)
        return parts

    def drop(self, label: str) -> None:
        data = {k: v for k, v in self.all().items() if k != label}
        self._write(data)

    def _write(self, data: dict) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.path.with_suffix(".tmp")
        tmp.write_text(json.dumps(data, indent=1, sort_keys=True))
        tmp.replace(self.path)
        self._seen = (-1, {})

    def of(self, label: str | None, agent: dict | None) -> dict:
        """The parts a run is filed under, with its key and how to say it."""
        got = derive(label, agent)
        if not got["baseline"]:
            mine = self.all().get(label or "")
            if mine:
                got = {**got, **mine, "guessed": False}
        return {**got, "key": key(got), "name": say(got)}


def series(runs: list[dict]) -> list[dict]:
    """Split one subject's runs (any order) into series, oldest first. A campaign is a series; loose runs under one
    label are one until six hours pass between them.

    `id` is what a series has always been called; a loose one's can repeat across subjects (two baselines under one
    label) and carries the label, which may hold anything. `sid` is unique and safe in an address: the campaign's
    id, or `loose-` and the series' first run id."""
    out: dict[str, dict] = {}
    last: dict[str, tuple[float, str]] = {}
    for r in sorted(runs, key=lambda r: r["started_ts"] or 0):
        t = r["started_ts"] or 0
        if r.get("campaign"):
            sid = r["campaign"]
        else:
            prev = last.get(r["label"] or "")
            sid = prev[1] if prev and t - prev[0] < SERIES_GAP else f"loose:{r['label']}:{int(t)}"
            last[r["label"] or ""] = (r["ended_ts"] or t, sid)
        s = out.setdefault(sid, {"id": sid, "sid": r["campaign"] if r.get("campaign") else f"loose-{r['run_id']}",
                                 "campaign": r.get("campaign"), "label": r["label"], "started_ts": t,
                                 "trial": bool((r.get("who") or {}).get("trial")), "runs": []})
        s["runs"].append(r)
    return sorted(out.values(), key=lambda s: s["started_ts"])


def counted(r: dict) -> bool:
    """Whether an attempt counts in a series' figures: finished, neither stopped nor lost, and comparable."""
    return not (r["live"] or r["lost"] or r["stopped"]) and r.get("comparable", True) is not False


def tally(runs: list[dict]) -> dict:
    """What a set of counted attempts did: how many passed, in how many rooms every attempt passed (`clean`,
    pass^k) and in how many at least one did (`any`, pass@k), and the mean and sample sd of their scores. A figure
    with nothing to compute it from is None."""
    rooms: dict[str, list[bool]] = {}
    for r in runs:
        rooms.setdefault(r["task"], []).append(bool(r["passed"]))
    scores = [r["score"] for r in runs if isinstance(r["score"], (int, float))]
    return {"attempts": len(runs), "passed": sum(1 for r in runs if r["passed"]), "rooms": len(rooms),
            "clean": sum(1 for v in rooms.values() if all(v)), "any": sum(1 for v in rooms.values() if any(v)),
            "mean_score": round(statistics.fmean(scores), 4) if scores else None,
            "score_sd": round(statistics.stdev(scores), 4) if len(scores) > 1 else None}


def one(values) -> object | None:
    """The value when there is exactly one distinct one, else None."""
    got = set(values)
    return next(iter(got)) if len(got) == 1 else None


def classes(runs: list[dict]) -> list:
    """The distinct classes (local, commercial) of some runs' models; None, for runs with no class, last."""
    return sorted({(r.get("provider") or {}).get("class") for r in runs}, key=lambda c: (c is None, c or ""))
