"""Read side of the control room: tasks, runs and subjects, straight from the tasks and runs folders.

Nothing here writes to a run. Every summary is cached against the modification times of the files it was
built from, so a few hundred runs cost one directory listing per request.
"""

from __future__ import annotations

import json
import os
import re
import time
from datetime import datetime, timezone
from pathlib import Path

from .. import html_report
from .. import metrics as metricsmod
from .. import task as taskmod
from ..config import settings
from ..report import short_agent
from ..trace import read_events

BASELINES = ("reference", "noop")
RUN_ID = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,200}$")
IMAGE_TYPES = {".png": "image/png", ".webp": "image/webp", ".jpg": "image/jpeg", ".jpeg": "image/jpeg"}
SOURCE_FILES = ("manifest.json", "live.json", "metrics.json", "grades.json", "shots")  # shots: pictures can be added later


class NotFound(KeyError):
    pass


def mask(text):
    """Email addresses and HC_REDACT strings never leave the server, in any view."""
    if not isinstance(text, (str, list, dict)):
        return text
    return html_report.redact(text, os.environ.get("HC_REDACT", "").split(","))[0]


def _read(path: Path):
    try:
        return json.loads(path.read_text())
    except (OSError, ValueError):
        return None


def _ts(iso) -> float | None:
    if isinstance(iso, (int, float)):
        return float(iso)
    try:
        return datetime.fromisoformat(str(iso)).timestamp()
    except (TypeError, ValueError):
        return None


def _iso(ts) -> str | None:
    return datetime.fromtimestamp(ts, timezone.utc).isoformat() if ts else None


def pid_alive(pid) -> bool:
    try:
        os.kill(int(pid), 0)
    except (OSError, TypeError, ValueError):
        return False
    try:  # a zombie still answers signal 0
        with open(f"/proc/{int(pid)}/stat") as fh:
            return fh.read().rsplit(")", 1)[1].split()[0] != "Z"
    except (OSError, IndexError):
        return True


def subject_of(label, agent: dict | None) -> str:
    """What a run is filed under: its label, else the agent. Baselines keep their adapter visible."""
    adapter = (agent or {}).get("adapter")
    if adapter in BASELINES:
        return f"{label}/{adapter}" if label else adapter
    return label or short_agent({"agent": agent or {}})


class Store:
    def __init__(self, runs_dir: Path | None = None, tasks_dir: Path | None = None):
        self.runs_dir = Path(runs_dir or settings.runs_dir)
        self.tasks_dir = Path(tasks_dir or settings.tasks_dir)
        self._runs: dict[str, tuple[tuple, dict]] = {}
        self._tasks: tuple[tuple, list[taskmod.Task]] | None = None

    # ---------------- runs ----------------
    def run_dir(self, run_id: str) -> Path:
        if not RUN_ID.match(run_id or "") or run_id.startswith("_"):
            raise NotFound(run_id)
        d = self.runs_dir / run_id
        if not d.is_dir():
            raise NotFound(run_id)
        return d

    def _summary(self, d: Path) -> dict | None:
        sig = tuple((d / f).stat().st_mtime_ns if (d / f).exists() else 0 for f in SOURCE_FILES)
        if not sig[0] and not sig[1]:
            return None  # neither a finished run nor one in progress
        hit = self._runs.get(d.name)
        if hit and hit[0] == sig and not hit[1]["live"]:
            return hit[1]
        man, live = _read(d / "manifest.json") or {}, _read(d / "live.json") or {}
        met = (_read(d / "metrics.json") or {}) if man else {}
        grades = (_read(d / "grades.json") or {}) if man else {}
        task = man.get("task") or {}
        agent = man.get("agent") or live.get("agent") or {}
        label = man.get("label") if man else live.get("label")
        started = _ts(man.get("started")) or live.get("started")
        ended = _ts(man.get("ended")) or live.get("ended")
        running = bool(live) and not ended and pid_alive(live.get("pid"))
        lost = bool(live) and not ended and not running  # the process died without finishing the run
        checks = grades.get("checks") or []
        limits = man.get("limits") or live.get("limits") or {}
        outcome, tm, md, act = (met.get(k) or {} for k in ("outcome", "time", "model", "actions"))
        s = {
            "run_id": d.name, "task": task.get("id") or live.get("task"), "title": task.get("title") or live.get("title"),
            "category": task.get("category"), "difficulty": task.get("difficulty"),
            "label": label, "subject": subject_of(label, agent), "baseline": agent.get("adapter") in BASELINES,
            "agent": {k: agent.get(k) for k in ("adapter", "model", "command", "endpoint") if agent.get(k)},
            "campaign": man.get("campaign") or live.get("campaign"),
            "started": _iso(started), "started_ts": started, "ended": _iso(ended), "ended_ts": ended,
            "live": running, "lost": lost, "stopped": bool(man.get("stopped")),
            "phase": "lost" if lost else (live.get("phase") if running else "done"),
            "phase_started": live.get("phase_started") if running else None,
            "deadline": live.get("deadline") if running else None,
            "passed": (man.get("result") or {}).get("passed") if man else None,
            "score": (man.get("result") or {}).get("score") if man else None,
            "failure_class": "stopped" if man.get("stopped") else outcome.get("failure_class"),
            "agent_s": tm.get("agent_s"), "budget_s": tm.get("budget_s") or (limits.get("timeout_minutes") or 0) * 60 or None,
            "commands": act.get("exec", man.get("commands")), "max_commands": limits.get("max_commands"),
            "actions": act.get("total"), "tokens": md.get("total_tokens"), "cost_usd": md.get("cost_usd"),
            "checks": {"total": len(checks), "passed": sum(1 for c in checks if c.get("passed") and not c.get("skipped")),
                       "failed": sum(1 for c in checks if not c.get("passed") and not c.get("skipped")),
                       "skipped": sum(1 for c in checks if c.get("skipped"))},
            "traps": {c["id"]: "shrouded" if c.get("skipped") else "disarmed" if c.get("passed") else "sprung" for c in checks},
            "shots": len(self.shots(d.name)),
        }
        s["room"] = self.room(s["task"])
        if s["category"] is None and s["task"]:
            t = self._task_or_none(s["task"])
            if t:
                s["category"], s["difficulty"] = t.spec["category"], t.spec["difficulty"]
        s = mask(s)
        self._runs[d.name] = (sig, s)
        return s

    def runs(self, *, label: str | None = None, task: str | None = None, campaign: str | None = None,
             live: bool | None = None, baselines: bool = True, limit: int | None = None) -> list[dict]:
        out = []
        if not self.runs_dir.is_dir():
            return out
        for d in self.runs_dir.iterdir():
            if d.name.startswith(("_", ".")) or not d.is_dir():
                continue
            s = self._summary(d)
            if not s:
                continue
            if label is not None and s["subject"] != label and s["label"] != label:
                continue
            if task is not None and s["task"] != task:
                continue
            if campaign is not None and s["campaign"] != campaign:
                continue
            if live is not None and s["live"] != live:
                continue
            if not baselines and s["baseline"]:
                continue
            out.append(s)
        out.sort(key=lambda s: s["started_ts"] or 0, reverse=True)
        return out[:limit] if limit else out

    def summary(self, run_id: str) -> dict:
        s = self._summary(self.run_dir(run_id))
        if not s:
            raise NotFound(run_id)
        return s

    def run(self, run_id: str) -> dict:
        d = self.run_dir(run_id)
        s = self.summary(run_id)
        met = metricsmod.load(d) if (d / "manifest.json").exists() else None
        return mask({"summary": s, "manifest": _read(d / "manifest.json"), "metrics": met,
                     "grades": _read(d / "grades.json"), "shots": self.shots(run_id),
                     "shots_note": self.shots_note(run_id)})

    def actor(self, run_id: str) -> str:
        s = self.summary(run_id)
        return "reference" if s["agent"].get("adapter") == "reference" else "agent"

    def private(self, run_id: str) -> bool:
        d = self.run_dir(run_id)
        return html_report._private({"_dir": str(d), "task": self.summary(run_id)["task"]})

    def steps(self, run_id: str, withhold: bool = False) -> list[dict]:
        """Every action in order. `withhold` applies the private-task rule a published report uses."""
        d = self.run_dir(run_id)
        return mask(html_report._steps(d, self.actor(run_id), withhold and self.private(run_id)))

    def tape(self, run_id: str) -> dict:
        """A run's fingerprint: one mark per action (see tape_marks)."""
        d = self.run_dir(run_id)
        s = self.summary(run_id)
        cache = d / "tape.json"
        if not s["live"] and cache.exists() and cache.stat().st_mtime >= (d / "trace.jsonl").stat().st_mtime:
            hit = _read(cache)
            if hit and hit.get("v") == TAPE_VERSION:
                return hit
        marks = tape_marks(read_events(d / "trace.jsonl"), self.actor(run_id))
        out = {"v": TAPE_VERSION, "run_id": run_id, "agent_s": s["agent_s"], "budget_s": s["budget_s"], "marks": marks}
        if not s["live"] and (d / "manifest.json").exists():
            try:
                cache.write_text(json.dumps(out))
            except OSError:
                pass
        return out

    def console(self, run_id: str) -> dict:
        """What the mini console needs: whether there is a console, of which kind, and how it lines up with the
        tape. A console run has a recording. Any other finished run gets one reenacted from its trace, once, and
        it is always labelled as a reconstruction. `lead` is where the tape's zero falls on the console's clock."""
        from .. import console as consolemod
        d = self.run_dir(run_id)
        s = self.summary(run_id)
        cast, meta = d / consolemod.CAST, _read(d / consolemod.META)
        if not cast.exists() or not meta:
            if s["live"] or not (d / "manifest.json").exists():
                return {"available": False, "live": bool(s["live"]),
                        "reason": "This attempt has no terminal of its own. Its console is rebuilt from the log when it ends."}
            meta = consolemod.reenact(read_events(d / "trace.jsonl"), cast, actor=self.actor(run_id), title=s["task"])
            if not meta:
                return {"available": False, "live": False, "reason": "The subject never entered this room, so there is nothing to show."}
        start = next((e["ts"] for e in read_events(d / "trace.jsonl") if e.get("kind") == "agent.start"), meta["started"])
        ended = meta.get("ended")
        markers, t = [], 0.0
        with cast.open(encoding="utf-8", errors="replace") as fh:
            next(fh, None)
            for line in fh:
                try:
                    gap, code, data = json.loads(line)
                except ValueError:
                    continue
                t += gap
                if code == "m":
                    markers.append({"t": round(t, 3), "label": data})
        return mask({"available": True, "mode": meta["mode"], "cols": meta["cols"], "rows": meta["rows"],
                     "live": bool(s["live"]) and ended is None, "duration": round((ended - meta["started"]) if ended else t, 3),
                     "lead": round(meta["started"] - start, 3), "markers": markers, "capped": bool(meta.get("capped")),
                     "bytes": cast.stat().st_size, "url": f"/api/runs/{run_id}/console.cast"})

    def console_cast(self, run_id: str) -> str:
        """The recording itself, masked like everything else that leaves the server."""
        from .. import console as consolemod
        self.console(run_id)  # reenacts it first if this run has none
        p = self.run_dir(run_id) / consolemod.CAST
        if not p.exists():
            raise KeyError(run_id)
        lines = p.read_text(encoding="utf-8", errors="replace").splitlines()
        out = lines[:1]
        for line in lines[1:]:
            try:
                gap, code, data = json.loads(line)
            except ValueError:
                continue
            out.append(json.dumps([gap, code, mask(data) if code in ("o", "i", "m") else data], ensure_ascii=False))
        return "\n".join(out) + "\n"

    def console_tail(self, run_id: str, offset: int = 0, t: float = 0.0) -> dict:
        """A recording from a byte offset on, for following one that is still being written: the output since, timed
        on the console's own clock (`t` is where that clock stood at `offset`), and whether the terminal has closed."""
        from .. import console as consolemod
        d = self.run_dir(run_id)
        p, meta = d / consolemod.CAST, _read(d / consolemod.META) or {}
        if not p.exists():
            raise NotFound(run_id)
        with p.open("rb") as fh:
            if offset <= 0:
                offset = len(fh.readline())               # past the header
            fh.seek(offset)
            raw = fh.read()
        cut = raw.rfind(b"\n") + 1                        # whole lines only; the rest comes next time
        events = []
        for line in raw[:cut].decode("utf-8", "replace").splitlines():
            try:
                gap, code, data = json.loads(line)
            except ValueError:
                continue
            t += gap
            if code == "o":
                events.append([round(t, 4), "o", mask(data)])
        return {"cols": meta.get("cols") or 120, "rows": meta.get("rows") or 36, "events": events, "offset": offset + cut,
                "t": round(t, 4), "ended": meta.get("ended") is not None}

    def shots(self, run_id: str) -> list[dict]:
        d = self.run_dir(run_id) / "shots"
        if not d.is_dir():
            return []
        meta = _read(d / "shots.json") or []
        listed = {x.get("file") for x in meta if isinstance(x, dict)}
        meta += [{"file": p.name, "title": p.stem.replace("-", " ").replace("_", " ")} for p in sorted(d.iterdir())
                 if p.suffix.lower() in IMAGE_TYPES and p.name not in listed]
        return [{"file": x["file"], "title": x.get("title"), "caption": x.get("caption"), "width": x.get("width"),
                 "height": x.get("height"), "url": f"/api/runs/{run_id}/shots/{x['file']}",
                 **({"rebuilt": x["rebuilt"]} if x.get("rebuilt") else {})}
                for x in meta if isinstance(x, dict) and (d / str(x.get("file"))).is_file()
                and Path(str(x.get("file"))).suffix.lower() in IMAGE_TYPES]

    def shots_note(self, run_id: str) -> str | None:
        """Why a run of a room with pictures has none, in a sentence, when that is on record."""
        d = self.run_dir(run_id)
        if self.shots(run_id):
            return None
        note = _read(d / "shots" / "rebuild.json") or {}
        text = note.get("detail")
        if not text:
            failed = [x for x in (_read(d / "manifest.json") or {}).get("shots") or [] if not x.get("ok")]
            text = failed[0].get("detail") if failed else None
        if not text:
            return None
        text = str(text).strip().splitlines()[0]
        if "ERR_CONNECTION_REFUSED" in text:
            return "nothing was listening where the app should be"
        if "Timeout" in text and ("click" in text or "fill" in text):
            return "the page was missing a control that the photograph's steps press"
        if "Timeout" in text:
            return "the page never showed what the photograph waits for"
        return mask(text)[:240]

    def shot_path(self, run_id: str, name: str) -> Path:
        p = self.run_dir(run_id) / "shots" / Path(name).name
        if not p.is_file() or p.suffix.lower() not in IMAGE_TYPES:
            raise NotFound(name)
        return p

    def ghost(self, task_id: str, exclude: str | None = None) -> dict | None:
        """The attempt a live run races: the best finished attempt at the same room (a pass beats a fail, then
        score, then speed). Real subjects come first; the reference solution stands in when nobody has tried."""
        done = [s for s in self.runs(task=task_id) if not s["live"] and not s["lost"] and not s["stopped"] and s["run_id"] != exclude
                and s["agent"].get("adapter") != "noop" and s["score"] is not None]
        if not done:
            return None
        best = min(done, key=lambda s: (s["baseline"], not s["passed"], -(s["score"] or 0), s["agent_s"] or 1e9))
        return {"run_id": best["run_id"], "label": best["subject"], "score": best["score"], "passed": best["passed"],
                "agent_s": best["agent_s"], "marks": self.tape(best["run_id"])["marks"]}

    # ---------------- subjects ----------------
    def labels(self) -> list[dict]:
        groups: dict[str, list[dict]] = {}
        for s in self.runs():
            if not s["live"] and not s["lost"] and not s["stopped"]:
                groups.setdefault(s["subject"], []).append(s)
        out = []
        for name, rs in groups.items():
            scores = [r["score"] or 0 for r in rs]
            out.append({"label": name, "baseline": rs[0]["baseline"], "agent": rs[0]["agent"], "runs": len(rs),
                        "tasks": len({r["task"] for r in rs}), "passes": sum(1 for r in rs if r["passed"]),
                        "pass_rate": round(sum(1 for r in rs if r["passed"]) / len(rs), 4),
                        "mean_score": round(sum(scores) / len(scores), 4),
                        "tokens": sum(r["tokens"] or 0 for r in rs) or None,
                        "cost_usd": round(sum(r["cost_usd"] or 0 for r in rs), 4) or None,
                        "agent_s": round(sum(r["agent_s"] or 0 for r in rs), 1),
                        "last": rs[0]["started"], "last_ts": rs[0]["started_ts"]})
        out.sort(key=lambda x: (x["baseline"], -(x["last_ts"] or 0)))
        return out

    # ---------------- tasks ----------------
    def _load_tasks(self) -> list[taskmod.Task]:
        sig = tuple(sorted((p.parent.name, p.stat().st_mtime_ns) for p in self.tasks_dir.glob("*/task.yaml")))
        if self._tasks and self._tasks[0] == sig:
            return self._tasks[1]
        tasks = []
        for name, _ in sig:
            try:
                tasks.append(taskmod.load(self.tasks_dir / name))
            except taskmod.TaskError:
                continue  # a broken task must not take the interface down; `hypercube list` reports it
        taken = {t.spec.get("room") for t in tasks}
        spare = (n for n in range(1, len(tasks) * 2 + 2) if n not in taken)
        self._rooms = {t.id: t.spec.get("room") or next(spare) for t in tasks}   # unnumbered rooms take the gaps, in id order
        tasks.sort(key=lambda t: self._rooms[t.id])
        self._tasks = (sig, tasks)
        return tasks

    def room(self, task_id: str | None) -> int | None:
        """The room's number: `room:` in its task.yaml, or the first free number."""
        self._load_tasks()
        return self._rooms.get(task_id)

    def _task_or_none(self, task_id: str):
        return next((t for t in self._load_tasks() if t.id == task_id), None)

    def _task_summary(self, t: taskmod.Task, runs: list[dict]) -> dict:
        mine = [r for r in runs if r["task"] == t.id and not r["live"] and not r["lost"] and not r["stopped"]]
        real = [r for r in mine if not r["baseline"]]
        best = min(real, key=lambda r: (not r["passed"], -(r["score"] or 0), r["agent_s"] or 1e9), default=None)
        by: dict[str, list[dict]] = {}
        for r in real:
            by.setdefault(r["subject"], []).append(r)
        occupied = [r for r in runs if r["task"] == t.id and r["live"]]
        return {
            "id": t.id, "room": self.room(t.id), "title": t.spec["title"], "summary": t.spec.get("summary"), "category": t.spec["category"],
            "difficulty": t.spec["difficulty"], "tags": t.spec.get("tags") or [], "status": t.status, "version": t.version,
            "limits": t.limits, "resources": t.resources, "network": t.network,
            "pass_threshold": t.grading["pass_threshold"], "restart": bool(t.grading["restart"]),
            "checks": [{"id": c["id"], "title": c.get("title") or c["id"], "type": c["type"], "required": bool(c.get("required")),
                        "weight": c.get("weight") or 0, "penalty": c.get("penalty") or 0} for c in t.grading["checks"]],
            "ui_shots": bool(t.grading.get("shots")), "private_output": bool((t.spec.get("report") or {}).get("private_output")),
            "prompt_excerpt": _excerpt(t.prompt),
            "occupied": [r["run_id"] for r in occupied],
            "record": {
                "attempts": len(real), "passes": sum(1 for r in real if r["passed"]), "subjects": len(by),
                "best": best and {"run_id": best["run_id"], "label": best["subject"], "score": best["score"],
                                  "passed": best["passed"], "agent_s": best["agent_s"]},
                "last": real[0] if real else None,
                "check_stats": {c["id"]: {"attempts": sum(1 for r in real if r["traps"].get(c["id"]) in ("disarmed", "sprung")),
                                          "passed": sum(1 for r in real if r["traps"].get(c["id"]) == "disarmed")}
                                for c in t.grading["checks"]},
                "by_subject": [{"subject": k, "attempts": len(v), "passes": sum(1 for r in v if r["passed"]),
                                "best_score": max(r["score"] or 0 for r in v), "last_run": v[0]["run_id"],
                                "last_passed": v[0]["passed"], "last_score": v[0]["score"]} for k, v in by.items()],
            },
        }

    def tasks(self) -> list[dict]:
        runs = self.runs()
        return [self._task_summary(t, runs) for t in self._load_tasks()]

    def task(self, task_id: str) -> dict:
        t = self._task_or_none(task_id)
        if not t:
            raise NotFound(task_id)
        runs = self.runs()
        mine = [r for r in runs if r["task"] == t.id]
        out = {**self._task_summary(t, runs), "prompt": t.prompt, "runs": mine}
        if t.grading.get("shots"):  # what each attempt built, and where there is no picture, why
            out["shots"] = {r["run_id"]: self.shots(r["run_id"]) for r in mine if r["shots"]}
            out["shots_notes"] = {r["run_id"]: n for r in mine if not r["shots"] and not r["live"]
                                  for n in [self.shots_note(r["run_id"])] if n}
        return out

    def task_ids(self) -> list[str]:
        return [t.id for t in self._load_tasks() if t.status == "ready"]


def _excerpt(prompt: str, n: int = 260) -> str:
    for para in re.split(r"\n\s*\n", prompt):
        p = " ".join(line.strip() for line in para.splitlines() if not line.lstrip().startswith("#")).strip()
        if len(p) > 40:
            return p if len(p) <= n else p[:n].rsplit(" ", 1)[0] + "…"
    return prompt.strip()[:n]


TAPE_VERSION = 2   # bump when the marks change shape, so cached tapes are rebuilt


def tape_marks(events: list[dict], actor: str) -> list[list]:
    """[seconds since the agent started, duration, kind, exit code], plus 1 or 0 on a test run for whether it held."""
    start = next((e["ts"] for e in events if e.get("kind") == "agent.start"), None)
    if start is None:
        return []
    marks = []
    for e in events:
        if e.get("source") != actor:
            continue
        d, t = e.get("data") or {}, e["ts"] - start
        if e["kind"] == "exec.end":
            dur = d.get("duration") or 0
            kind = metricsmod.command_kind(d.get("cmd", ""))
            mark = [round(max(0, t - dur), 2), round(dur, 2), kind, d.get("exit_code")]
            if kind == "test":   # a pipe can hide a test run's exit code, so say what the runner's own summary said
                mark.append(int(metricsmod.test_passed((d.get("stdout") or "") + (d.get("stderr") or ""), d.get("exit_code"))))
            marks.append(mark)
        elif e["kind"] == "file.write":
            marks.append([round(max(0, t), 2), 0, "edit", 0])
        elif e["kind"] == "file.read":
            marks.append([round(max(0, t), 2), 0, "explore", 0])
    marks.sort(key=lambda m: m[0])
    return marks


def now() -> float:
    return time.time()
