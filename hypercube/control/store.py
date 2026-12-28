"""Read side of the control room: tasks, runs and subjects, straight from the tasks and runs folders.

Nothing here writes to a run. Every summary is cached against the modification times of the files it was
built from, so a few hundred runs cost one directory listing per request.
"""

from __future__ import annotations

import fnmatch
import gzip
import io
import json
import os
import re
import tarfile
import time
from datetime import datetime, timezone
from pathlib import Path

from .. import html_report
from .. import metrics as metricsmod
from .. import rooms as roomsmod
from .. import task as taskmod
from ..config import settings
from ..report import short_agent
from ..trace import read_events
from .classify import Classes
from . import subjects as subjectsmod

BASELINES = ("reference", "noop", "decoy")   # decoy: a wrong solution `hypercube room check` runs
RUN_ID = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,200}$")
IMAGE_TYPES = {".png": "image/png", ".webp": "image/webp", ".jpg": "image/jpeg", ".jpeg": "image/jpeg"}
# shots: pictures can be added later; timeline.json is written afterwards too, by `hypercube timeline`
SOURCE_FILES = ("manifest.json", "live.json", "metrics.json", "grades.json", "shots", "timeline.json")


class NotFound(KeyError):
    pass


def mask(text):
    """Email addresses and HC_REDACT strings never leave the server, in any view."""
    if not isinstance(text, (str, list, dict)):
        return text
    from . import access   # the API key, should anything ever echo it
    out = html_report.redact(text, os.environ.get("HC_REDACT", "").split(",") + access.redactions())[0]
    return access.KEY.sub("[api key]", out) if isinstance(out, str) else out


MIME = {".html": "text/html", ".htm": "text/html", ".css": "text/css", ".js": "text/javascript", ".mjs": "text/javascript",
        ".json": "application/json", ".svg": "image/svg+xml", ".png": "image/png", ".jpg": "image/jpeg", ".jpeg": "image/jpeg",
        ".gif": "image/gif", ".webp": "image/webp", ".ico": "image/x-icon", ".woff2": "font/woff2", ".woff": "font/woff",
        ".md": "text/plain", ".txt": "text/plain", ".csv": "text/plain", ".wasm": "application/wasm"}
KINDS = {"page": (".html", ".htm"), "image": (".png", ".jpg", ".jpeg", ".gif", ".webp", ".svg", ".ico"), "markdown": (".md", ".markdown"),
         "data": (".json", ".jsonl", ".csv", ".tsv", ".yaml", ".yml", ".toml", ".xml"), "font": (".woff", ".woff2", ".ttf", ".otf"),
         "binary": (".zip", ".gz", ".tar", ".pdf", ".db", ".sqlite", ".sqlite3", ".so", ".o", ".bin", ".wasm", ".whl", ".pyc")}


def file_kind(path: str) -> str:
    ext = Path(path).suffix.lower()
    return next((k for k, exts in KINDS.items() if ext in exts), "text")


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
    def __init__(self, runs_dir: Path | None = None, tasks_dir: Path | None = None, names_path: Path | None = None,
                 rooms_dir: Path | None = None):
        self.names = subjectsmod.Names(names_path)
        self.runs_dir = Path(runs_dir or settings.runs_dir)
        self.tasks_dir = Path(tasks_dir or settings.tasks_dir)
        self.rooms_dir = Path(rooms_dir or settings.rooms_dir)   # added rooms (hypercube/rooms.py), never tracked
        self._runs: dict[str, tuple[tuple, dict]] = {}
        self._tasks: tuple[tuple, list[taskmod.Task]] | None = None
        self._tapes: dict[str, tuple[tuple, dict]] = {}   # finished runs' tapes, by the trace they were read from
        self.classes = Classes()   # local or commercial, with the hand corrections

    # ---------------- runs ----------------
    def run_dir(self, run_id: str) -> Path:
        if not RUN_ID.match(run_id or "") or run_id.startswith("_"):
            raise NotFound(run_id)
        d = self.runs_dir / run_id
        if not d.is_dir():
            raise NotFound(run_id)
        return d

    def _summary(self, d: Path) -> dict | None:
        sig = tuple((d / f).stat().st_mtime_ns if (d / f).exists() else 0 for f in SOURCE_FILES) + (self.names.stamp(), self.classes.stamp())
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
            "label": label, "subject": subject_of(label, agent), "baseline": agent.get("adapter") in BASELINES or label in subjectsmod.CHECK_LABELS,
            "agent": {k: agent.get(k) for k in ("adapter", "model", "command", "endpoint") if agent.get(k)},
            "campaign": man.get("campaign") or live.get("campaign"),
            "started": _iso(started), "started_ts": started, "ended": _iso(ended), "ended_ts": ended,
            "live": running, "lost": lost, "stopped": bool(man.get("stopped")),
            "paused": bool(man.get("paused")),
            # time called by the operator: a finished run's {at, agent_s, limit_s}, or None; a live run's True/False
            "called": (man.get("called") if man else bool(live.get("called"))) or (None if man else False),
            "inference_lost": man.get("inference_lost"),   # cut off because its model server stopped answering
            "phase": "lost" if lost else (live.get("phase") if running else "done"),
            "phase_started": live.get("phase_started") if running else None,
            "deadline": live.get("deadline") if running else None,
            "passed": (man.get("result") or {}).get("passed") if man else None,
            "score": (man.get("result") or {}).get("score") if man else None,
            "failure_class": "stopped" if man.get("stopped") else outcome.get("failure_class"),
            "agent_s": tm.get("agent_s"), "budget_s": tm.get("budget_s") or (limits.get("timeout_minutes") or 0) * 60 or None,
            "commands": act.get("exec", man.get("commands")), "max_commands": limits.get("max_commands"),
            "actions": act.get("total"), "tokens": md.get("total_tokens"), "cost_usd": md.get("cost_usd"),
            "fail_rate": act.get("fail_rate"),
            "checks": {"total": len(checks), "passed": sum(1 for c in checks if c.get("passed") and not c.get("skipped")),
                       "failed": sum(1 for c in checks if not c.get("passed") and not c.get("skipped")),
                       "skipped": sum(1 for c in checks if c.get("skipped"))},
            "traps": {c["id"]: "shrouded" if c.get("skipped") else "disarmed" if c.get("passed") else "sprung" for c in checks},
            "shots": len(self.shots(d.name)),
        }
        s["room"] = self.room(s["task"])
        s["who"] = self.names.of(label, agent)
        # local or commercial, read off the same parts: the model's name, and wherever the model was reached
        s["provider"] = self.classes.of(s["who"]["key"], label, agent, None if s["who"]["guessed"] else s["who"].get("model"),
                                           (man.get("diagnostics") or {}).get("model_log"))
        # how the agent ran (on a recorded terminal in the room, or outside it through the hatch), in which sandbox,
        # whether its figures can stand beside others', and which of the opt-in diagnostics it left on disk
        s["mode"] = None if s["baseline"] else "in-room" if agent.get("adapter") == "console" else "hatch"
        s["sandbox_rev"] = next((x["sandbox_rev"] for x in (man, live) if x.get("sandbox_rev") is not None), 1)
        # which build of the harness it ran (by content), and how the room watched it: a series that mixes either
        # is not one harness watched one way
        s["kit"] = (man.get("kit") or {}).get("tree")
        ob = man.get("observe") or {}   # a series watched deep or from outside is not pooled with one watched light
        how = [w for w in ("quiet" if ob.get("tier") == "quiet" else "", "deep" if ob.get("hook") == "deep" else "",
                           "outside" if ob.get("where") == "outside" else "") if w]
        s["observe"] = " ".join([str(ob["version"]), *how]) if how and ob.get("version") is not None else ob.get("version")
        s["comparable"] = man.get("comparable", True) is not False
        s["task_version"] = task.get("version")
        diag = man.get("diagnostics") or {}
        s["diag"] = {"checkpoints": (d / "checkpoints").is_dir(), "model_log": (d / "model.jsonl").is_file(),
                     "phases": bool(diag.get("phase_types")),
                     "grader_detail": bool(diag.get("grader_detail")) or any(c.get("failure") for c in checks),
                     "timeline": (d / "timeline.json").is_file(), "audit_scripts": bool(diag.get("audit_scripts"))}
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
        return "reference" if s["agent"].get("adapter") in ("reference", "decoy") else "agent"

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
        try:
            st = (d / "trace.jsonl").stat()
            sig = (st.st_mtime_ns, st.st_size)
        except OSError:
            sig = None
        held = self._tapes.get(run_id)
        if not s["live"] and held and held[0] == sig:
            return held[1]
        cache = d / "tape.json"
        if not s["live"] and sig and cache.exists() and cache.stat().st_mtime_ns >= sig[0]:
            hit = _read(cache)
            if hit and hit.get("v") == TAPE_VERSION:
                return self._hold_tape(run_id, sig, hit)
        marks = tape_marks(read_events(d / "trace.jsonl"), self.actor(run_id))
        out = {"v": TAPE_VERSION, "run_id": run_id, "agent_s": s["agent_s"], "budget_s": s["budget_s"], "marks": marks}
        if not s["live"] and (d / "manifest.json").exists():
            try:
                cache.write_text(json.dumps(out))
            except OSError:
                pass
            return self._hold_tape(run_id, sig, out)
        return out

    def _hold_tape(self, run_id: str, sig: tuple | None, tape: dict) -> dict:
        """Keep a finished run's tape in memory, the most recent TAPES_HELD of them."""
        self._tapes.pop(run_id, None)
        self._tapes[run_id] = (sig, tape)
        while len(self._tapes) > TAPES_HELD:
            self._tapes.pop(next(iter(self._tapes)))
        return tape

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
                     "quiet": meta.get("mode") == "recorded" and not meta.get("bytes"),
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
            out.append(json.dumps([gap, code, mask(consolemod.tidy_status(data) if code == "o" else data) if code in ("o", "i", "m") else data], ensure_ascii=False))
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
                events.append([round(t, 4), "o", mask(consolemod.tidy_status(data))])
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
                 **({"rebuilt": x["rebuilt"]} if x.get("rebuilt") else {}), **({"auto": True} if x.get("auto") else {})}
                for x in meta if isinstance(x, dict) and (d / str(x.get("file"))).is_file()
                and Path(str(x.get("file"))).suffix.lower() in IMAGE_TYPES]

    # ---------------- what a run produced ----------------
    def output(self, run_id: str, withhold: bool = False) -> dict:
        """The files the subject added or changed, the task's named outputs first, with its pictures. `kept`
        files can be read back (`output_file`); the rest were too large to keep or sit in a dependency folder.
        With `withhold`, a private room gives counts only."""
        d = self.run_dir(run_id)
        fs = _read(d / "fs_diff.json") or {}
        after = (_read(d / "snapshots" / "after.json") or {}).get("files") or {}
        kept = self._kept(d)
        t = self._task_or_none(self.summary(run_id)["task"])
        named = ((t.spec.get("report") or {}).get("outputs") or []) if t else []
        patches = fs.get("patches") or {}
        files = []
        for state in ("added", "changed"):
            for f in fs.get(state) or []:
                path = f["path"]
                diff = patches.get(path) or ""
                files.append({"path": path, "state": state, "size": (after.get(path) or {}).get("size", f.get("size")),
                              "kind": file_kind(path), "kept": path in kept,
                              "named": any(fnmatch.fnmatch(path, g) for g in named),
                              "plus": sum(1 for l in diff.splitlines() if l.startswith("+") and not l.startswith("+++")),
                              "minus": sum(1 for l in diff.splitlines() if l.startswith("-") and not l.startswith("---"))})
        files.sort(key=lambda f: (not f["named"], f["state"] != "added", f["path"]))
        private = withhold and self.private(run_id)
        out = {"run_id": run_id, "private": private, "recorded": bool(fs),
               "counts": {"added": len(fs.get("added") or []), "changed": len(fs.get("changed") or []),
                          "deleted": len(fs.get("deleted") or []), "other": fs.get("noise_changes") or 0},
               "files": [] if private else files[:400], "more": max(0, len(files) - 400),
               "deleted": [] if private else [f["path"] for f in fs.get("deleted") or []][:100],
               "ports": [] if private else [m.group(1) for line in fs.get("ports_opened") or []
                                           for m in [re.search(r"LISTEN\s+\S+\s+\S+\s+(\S+)", line)] if m],
               "shots": self.shots(run_id), "shots_note": self.shots_note(run_id)}
        return mask(out)

    def _kept(self, d: Path) -> set[str]:
        try:
            with gzip.open(d / "snapshots" / "after.tar.gz", "rb") as fh:
                raw = fh.read()
            if not raw:
                return set()
            with tarfile.open(fileobj=io.BytesIO(raw)) as tar:
                return {"/" + m.name.lstrip("./") for m in tar if m.isfile()}
        except (OSError, tarfile.TarError, EOFError):
            return set()

    def output_file(self, run_id: str, path: str, diff: bool = False) -> tuple[bytes, str]:
        """(bytes, content type) of one file as the subject left it, or its diff against the start state.
        Only files the run added or changed can be read. Text is masked like everything else."""
        d = self.run_dir(run_id)
        path = "/" + path.lstrip("/")
        fs = _read(d / "fs_diff.json") or {}
        if path not in {f["path"] for k in ("added", "changed") for f in fs.get(k) or []}:
            raise NotFound(path)
        if diff:
            return mask((fs.get("patches") or {}).get(path) or "").encode(), "text/plain; charset=utf-8"
        try:
            with gzip.open(d / "snapshots" / "after.tar.gz", "rb") as fh, tarfile.open(fileobj=io.BytesIO(fh.read())) as tar:
                for m in tar:
                    if m.isfile() and "/" + m.name.lstrip("./") == path:
                        data = tar.extractfile(m).read()
                        kind = file_kind(path)
                        if kind in ("image", "binary", "font"):
                            return data, MIME.get(Path(path).suffix.lower(), "application/octet-stream")
                        text = mask(data.decode("utf-8", "replace"))
                        return text.encode(), MIME.get(Path(path).suffix.lower(), "text/plain") + "; charset=utf-8"
        except (OSError, tarfile.TarError, EOFError):
            pass
        raise NotFound(path)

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

    def subjects(self, notes: dict[str, str] | None = None) -> list[dict]:
        """Every subject with its series, oldest first, and what each series did in each room. `notes` maps a
        campaign id to the note it was launched with."""
        return self.series_index(notes)[0]

    def series_index(self, notes: dict[str, str] | None = None) -> tuple[list[dict], dict[str, tuple[dict, dict, list[dict]]]]:
        """(subjects as `subjects` gives them, {series sid: (subject, series, its runs oldest first)})."""
        groups: dict[str, list[dict]] = {}
        for s in self.runs():
            if not s["lost"] and not s["stopped"] and s["task"]:
                groups.setdefault(s["who"]["key"], []).append(s)
        out, index = [], {}
        for k, rs in groups.items():
            who = rs[0]["who"]
            sers, their_runs = [], []
            for ser in subjectsmod.series(rs):
                rooms: dict[str, dict] = {}
                for r in ser["runs"]:  # oldest first, so `run` ends as the room's newest attempt
                    c = rooms.setdefault(r["task"], {"n": 0, "cleared": 0, "best": None, "live": False, "run": None, "attempts": []})
                    c["run"] = r["run_id"]
                    c["attempts"].append({"run": r["run_id"], "passed": None if r["live"] else r["passed"], "score": r["score"],
                                          "agent_s": r["agent_s"], "failure_class": r["failure_class"], "live": r["live"],
                                          "comparable": r["comparable"]})
                    if r["live"]:
                        c["live"] = True
                        continue
                    c["n"] += 1
                    c["cleared"] += 1 if r["passed"] else 0
                    if r["score"] is not None:
                        c["best"] = max(c["best"] or 0, r["score"])
                done = [r for r in ser["runs"] if not r["live"]]
                cost = sum(r["cost_usd"] or 0 for r in done)
                t = subjectsmod.tally([r for r in ser["runs"] if subjectsmod.counted(r)])
                row = {"id": ser["id"], "sid": ser["sid"], "campaign": ser["campaign"], "label": ser["label"], "trial": ser["trial"],
                       "started": ser["runs"][0]["started"], "started_ts": ser["started_ts"],
                       "last_ts": max(r["ended_ts"] or r["started_ts"] or 0 for r in ser["runs"]),
                       "note": (notes or {}).get(ser["campaign"] or "") or None,
                       "runs": len(done), "live": any(r["live"] for r in ser["runs"]),
                       "entered": sum(1 for c in rooms.values() if c["n"]),
                       "cleared": sum(1 for c in rooms.values() if c["n"] and c["cleared"] == c["n"]),
                       "repeat": max([c["n"] for c in rooms.values()] or [0]),
                       **{f: t[f] for f in ("attempts", "passed", "clean", "any", "mean_score", "score_sd")},
                       "mode": subjectsmod.one(r["mode"] for r in ser["runs"]),
                       "sandbox_revs": sorted({r["sandbox_rev"] for r in ser["runs"]}),
                       "kits": sorted({r["kit"] for r in ser["runs"] if r.get("kit")}),
                       "observe_versions": sorted({r["observe"] for r in ser["runs"] if r.get("observe") is not None}),
                       "comparable": all(r["comparable"] for r in ser["runs"]),
                       "cost_usd": round(cost, 4) or None,
                       "tokens": sum(r["tokens"] or 0 for r in done) or None,
                       "agent_s": round(sum(r["agent_s"] or 0 for r in done), 1), "rooms": rooms,
                       "report": ser["campaign"] if ser["campaign"] and self._filed(ser["campaign"]) else None}
                sers.append(row)
                their_runs.append(ser["runs"])
            n = 0
            for ser in sers:
                if not ser["trial"]:
                    n += 1
                    ser["number"] = n
            live = next((r for r in rs if r["live"]), None)
            cls = subjectsmod.classes(rs)
            labels = sorted({r["label"] for r in rs if r["label"]})
            mine = [k for k in (_subject_report(x) for x in labels) if k and self._filed(k)]
            sub = {**{f: who[f] for f in ("key", "name", "harness", "model", "setup", "baseline", "guessed")},
                   "labels": labels, "series": sers,
                   "report": max(mine, key=lambda k: (self.runs_dir / "_reports" / k / "report.json").stat().st_mtime_ns) if mine else None,
                   "class": cls[0] if len(cls) == 1 else None, "classes": cls,
                   "modes": sorted({r["mode"] for r in rs if r["mode"]}),
                   "last_ts": max(s["last_ts"] for s in sers), "live": live and {"run_id": live["run_id"], "task": live["task"]}}
            out.append(sub)
            index.update((row["sid"], (sub, row, runs)) for row, runs in zip(sers, their_runs))
        out.sort(key=lambda x: (x["baseline"], -(x["last_ts"] or 0)))
        return out, index

    def _filed(self, key: str) -> bool:
        return (self.runs_dir / "_reports" / key / "report.json").is_file()

    def names_table(self) -> list[dict]:
        """Each label in the archive with the parts it is filed under, for correcting by hand."""
        seen: dict[str, dict] = {}
        for s in self.runs():
            if s["label"] and not s["baseline"] and s["label"] not in seen:
                seen[s["label"]] = {"label": s["label"], **{f: s["who"][f] for f in ("key", "name", "harness", "model", "setup", "trial", "guessed")},
                                    "command": s["agent"].get("command")}
        return sorted(seen.values(), key=lambda x: x["key"])

    # ---------------- tasks ----------------
    def _load_tasks(self) -> list[taskmod.Task]:
        from .. import onefile
        sig = tuple(sorted((p.parent.name, p.stat().st_mtime_ns) for p in self.tasks_dir.glob("*/task.yaml")))
        added_sig = tuple(sorted((str(p.relative_to(self.rooms_dir)), p.stat().st_mtime_ns)
                                 for pat in ("*/task.yaml", "*" + onefile.SUFFIX) for p in self.rooms_dir.glob(pat))) \
            if self.rooms_dir.is_dir() else ()
        if self._tasks and self._tasks[0] == (sig, added_sig):
            return self._tasks[1]
        tasks = []
        for name, _ in sig:
            try:
                tasks.append(taskmod.load(self.tasks_dir / name, origin="stock"))
            except taskmod.TaskError:
                continue  # a broken task must not take the interface down; `hypercube list` reports it
        self.room_problems: list[dict] = []
        tasks += taskmod.added(self.rooms_dir, {t.id for t in tasks}, self.room_problems)   # broken ones: `room list`
        self._rooms = roomsmod.numbers(tasks, self.rooms_dir)   # unnumbered: stock from 1; added keep a number from 101
        tasks.sort(key=lambda t: (self._rooms[t.id], t.id))
        self._tasks = ((sig, added_sig), tasks)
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
            "id": t.id, "room": self.room(t.id), "origin": t.origin, "template": t.template, "all": t.in_all,
            "form": t.form, "provenance": roomsmod.state(t), "title": t.spec["title"], "summary": t.spec.get("summary"), "category": t.spec["category"],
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
        if t.grading.get("shots") or any(r["shots"] for r in mine):  # what each attempt built; where no picture, why
            out["shots"] = {r["run_id"]: self.shots(r["run_id"]) for r in mine if r["shots"]}
            out["shots_notes"] = {r["run_id"]: n for r in mine if not r["shots"] and not r["live"]
                                  for n in [self.shots_note(r["run_id"])] if n}
        return out

    def task_ids(self) -> list[str]:
        return [t.id for t in self._load_tasks() if t.status == "ready"]

    def catalog(self) -> "roomsmod.Catalog":
        """What `all`, `added` and room names choose from (hypercube/rooms.py `select`), with each added room's proof."""
        return roomsmod.Catalog.from_tasks(self._load_tasks())


def _subject_report(label: str) -> str | None:
    """The key a subject report on this label is filed under, or None if it cannot have one."""
    from .reports import key_for   # reports reads through the store, so it is imported when needed
    try:
        return key_for(label=label)
    except NotFound:
        return None


def _excerpt(prompt: str, n: int = 260) -> str:
    for para in re.split(r"\n\s*\n", prompt):
        p = " ".join(line.strip() for line in para.splitlines() if not line.lstrip().startswith("#")).strip()
        if len(p) > 40:
            return p if len(p) <= n else p[:n].rsplit(" ", 1)[0] + "…"
    return prompt.strip()[:n]


TAPE_VERSION = 2   # bump when the marks change shape, so cached tapes are rebuilt
TAPES_HELD = 2000  # finished tapes kept in memory; a few hundred runs' worth is a few megabytes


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
