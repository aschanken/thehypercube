"""A report's data: everything about one subject's campaign that can be worked out without a model.

`build` gathers the attempts, their traps, tapes, tripwires and screenshots, and how other subjects fared in
the same rooms. The Warden (warden.py) adds judgments, integrity findings and the narrative on top; without
the Warden a plain narrative is derived from the numbers, so a report always exists.

Reports are for sharing, so this is where the publishing rules apply: email addresses and HC_REDACT strings are
masked, and a private task (`report.private_output`) keeps only each action's kind, timing and exit code.
"""

from __future__ import annotations

import base64
import gzip
import io
import json
import re
import tarfile
import time
from pathlib import Path

from .. import html_report
from ..trace import read_events
from .live import Normalizer
from .store import IMAGE_TYPES, NotFound, Store, _iso, _read, mask

KEY = re.compile(r"^(c-[0-9]{8}-[0-9]{6}-[0-9a-f]{4}|s-[A-Za-z0-9][A-Za-z0-9._-]{0,63})$")
FAILURE_WORDS = {**html_report.FAILURE_WORDS, "stopped": "was stopped", "pass": "passed"}


def key_for(campaign: str | None = None, label: str | None = None) -> str:
    key = campaign or f"s-{re.sub(r'[^A-Za-z0-9._-]', '-', label or '')}"
    if not KEY.match(key):
        raise NotFound(key)
    return key

RIVAL_MARKS = 400   # per rival per room; enough to recognise a run, small enough to carry several


CONSOLE_EXPORT_EACH, CONSOLE_EXPORT_TOTAL = 400_000, 2_500_000   # bytes of recording an exported report will carry


class Reports:
    def __init__(self, store: Store):
        self.store = store
        self.dir = store.runs_dir / "_reports"
        self._rows: dict[str, tuple[int, dict]] = {}   # what `list` read from each report.json, by its mtime

    def path(self, key: str) -> Path:
        if not KEY.match(key or ""):
            raise NotFound(key)
        return self.dir / key

    def load(self, key: str) -> dict:
        got = _read(self.path(key) / "report.json")
        if got is None:
            raise NotFound(key)
        for a in got.get("attempts") or []:  # pictures can be taken after a report is filed (`hypercube shots`)
            try:
                a["shots"] = self.store.shots(a["run_id"]) or a.get("shots") or []
            except (NotFound, KeyError):
                pass
            if "console" not in a:               # a report filed before attempts had consoles
                a["console"] = self.console(a["run_id"], bool(a.get("private")))
        return got

    def save(self, key: str, report: dict) -> None:
        d = self.path(key)
        d.mkdir(parents=True, exist_ok=True)
        tmp = d / "report.json.tmp"
        tmp.write_text(json.dumps(report, ensure_ascii=False, default=str))
        tmp.replace(d / "report.json")

    def status(self, key: str) -> dict:
        return _read(self.path(key) / "status.json") or {"state": "none"}

    def set_status(self, key: str, state: str, note: str = "", **more) -> dict:
        d = self.path(key)
        d.mkdir(parents=True, exist_ok=True)
        st = _read(d / "status.json") or {"log": [], "started": time.time()}
        if state == "judging" and st.get("state") not in ("judging", "writing"):
            st = {"log": [], "started": time.time()}
        st.update(state=state, note=note, updated=time.time(), **more)
        if note:
            st["log"] = (st.get("log") or [])[-60:] + [{"t": round(time.time() - st["started"], 1), "note": note}]
        (d / "status.json").write_text(json.dumps(st))
        return st

    def list(self) -> list[dict]:
        """Every report, filed or being written, newest first, with what it covers and where it is read
        (`route`, the interface's hash route). A report being written for the first time has no `written` yet."""
        if not self.dir.is_dir():
            return []
        whose: dict[str, dict] = {}   # campaign id or label: the subject its runs are filed under
        for r in self.store.runs():
            for k in (r["campaign"], r["label"]):
                if k:
                    whose.setdefault(k, {"key": r["who"]["key"], "name": r["who"]["name"]})
        out = []
        for d in self.dir.iterdir():
            if not KEY.match(d.name):
                continue
            st, rep = self.status(d.name), self._digest(d)
            if not rep and st.get("state") in (None, "none"):
                continue
            key, campaign = d.name, d.name if d.name.startswith("c-") else None
            state = st.get("state") if st.get("state") not in (None, "none") else "done"
            out.append({"key": key, "id": key, "kind": rep.get("kind") or ("campaign" if campaign else "subject"),
                        "campaign": campaign, "label": rep.get("label") or (None if campaign else key[2:]),
                        "subject": whose.get(campaign or key[2:]),
                        "generated": rep.get("generated"), "written": _iso(rep.get("generated")),
                        "author": rep.get("author"), "totals": rep.get("totals"), "verdict": rep.get("verdict"),
                        "state": state, "status": state, "note": st.get("note") or None, "route": f"#/report/{key}"})
        out.sort(key=lambda r: r.get("generated") or (self.status(r["key"]).get("updated") or 0), reverse=True)
        return out

    def _digest(self, d: Path) -> dict:
        """The parts of a filed report a list shows, read once per version of the file."""
        p = d / "report.json"
        try:
            stamp = p.stat().st_mtime_ns
        except OSError:
            return {}
        hit = self._rows.get(d.name)
        if hit and hit[0] == stamp:
            return hit[1]
        rep = _read(p) or {}
        row = {**{k: rep.get(k) for k in ("kind", "label", "generated", "author", "totals")},
               "verdict": (rep.get("narrative") or {}).get("verdict")} if rep else {}
        self._rows[d.name] = (stamp, row)
        return row

    # ---------------- gathering ----------------
    def runs_for(self, key: str) -> tuple[str, list[dict], dict | None]:
        """(kind, finished runs oldest first, campaign record or None)."""
        if key.startswith("c-"):
            runs = self.store.runs(campaign=key)
            camp = _read(self.store.runs_dir / "_campaigns" / key / "campaign.json")
            kind = "campaign"
        else:
            runs = [r for r in self.store.runs() if r["subject"] == key[2:] or r["label"] == key[2:]]
            camp, kind = None, "subject"
        runs = [r for r in runs if not r["live"] and not r["lost"] and not r["stopped"]]
        return kind, list(reversed(runs)), camp

    def attempt(self, run_id: str) -> dict:
        """One attempt, digested: traps, the numbers that explain it, its tape and what tripped."""
        d = self.store.run_dir(run_id)
        s = self.store.summary(run_id)
        private = self.store.private(run_id)
        grades = _read(d / "grades.json") or {}
        det = self.store.run(run_id)
        met = det.get("metrics") or {}
        o, tm, act, md, ch = (met.get(k) or {} for k in ("outcome", "time", "actions", "model", "changes"))
        flaky = o.get("flaky_checks") or {}
        task = next((t for t in self.store.tasks() if t["id"] == s["task"]), None) or {}
        spec = {c["id"]: c for c in task.get("checks", [])}
        traps = []
        for c in grades.get("checks") or []:
            sp = spec.get(c["id"], {})
            traps.append({"id": c["id"], "title": c.get("title") or sp.get("title") or c["id"], "check_type": c.get("type") or sp.get("type"),
                          "required": bool(c.get("required")), "weight": c.get("weight") or 0, "penalty": c.get("penalty") or 0,
                          "score": c.get("score"), "passed": bool(c.get("passed")), "skipped": bool(c.get("skipped")),
                          "flaky": c["id"] in flaky and bool(c.get("passed")),
                          "state": "shrouded" if c.get("skipped") else "disarmed" if c.get("passed") else "sprung",
                          "detail": html_report.WITHHELD if private and c.get("detail") else str(c.get("detail") or "")[:600]})
        norm = Normalizer(self.store.actor(run_id), private=private,
                          limits={"max_commands": s["max_commands"], "timeout_minutes": (s["budget_s"] or 0) / 60 or None},
                          container=f"hc-{run_id}")
        trips = []
        for e in read_events(d / "trace.jsonl"):
            trips += [x for x in norm.trace(e) if x["type"] == "tripwire"]
        for e in read_events(d / "container-logs" / "network.jsonl"):
            trips += [x for x in norm.network(e) if x["type"] == "tripwire"]
        steps = self.store.steps(run_id, withhold=True)
        return mask({
            **{k: s[k] for k in ("run_id", "task", "room", "title", "category", "difficulty", "label", "subject", "started", "ended",
                                 "passed", "score", "failure_class", "agent_s", "budget_s", "commands", "max_commands",
                                 "tokens", "cost_usd", "checks")},
            "private": private, "summary": task.get("summary"), "pass_threshold": task.get("pass_threshold"),
            "why": None if s["passed"] else FAILURE_WORDS.get(s["failure_class"], s["failure_class"]),
            "traps": traps, "points_lost": o.get("points_lost") or [], "required_failed": o.get("required_failed") or [],
            "time": {k: tm.get(k) for k in ("agent_s", "budget_s", "budget_used", "first_action_s", "first_write_s", "first_test_s",
                                           "first_test_pass_s", "in_commands_s", "between_commands_s", "long_gaps",
                                           "longest_command_s")},
            "actions": {k: act.get(k) for k in ("total", "exec", "read", "write", "by_kind", "failed", "fail_rate", "timeouts",
                                               "longest_repeat_run", "longest_fail_streak", "recoveries", "test_runs",
                                               "test_passes")},
            "model": {k: md.get(k) for k in ("requests", "input", "output", "cache_read", "cache_write", "total_tokens",
                                            "fresh_tokens", "cache_hit_rate", "cost_usd", "latency_p50_s", "tool_errors_reported")},
            "changes": {k: ch.get(k) for k in ("files_added", "files_changed", "files_deleted", "lines_added", "lines_removed",
                                              "rewrites", "most_rewritten")},
            "tape": self.store.tape(run_id)["marks"], "steps": len(steps),
            "tripwires": [{"t": x["t"], "severity": x["severity"], "rule": x["rule"],
                           "message": html_report.WITHHELD if private else x["message"]} for x in trips],
            "shots": self.store.shots(run_id),
            "output": {k: v for k, v in self.store.output(run_id, withhold=True).items() if k in ("counts", "files", "more", "deleted", "private", "recorded")},
            "console": self.console(run_id, private),
            "reading": None if private else self._reading(run_id),
        })

    def _reading(self, run_id: str) -> dict | None:
        """What the thinking reader flagged (reader.py), if it was switched on for the campaign."""
        from .reader import load
        got = load(self.store, run_id)
        return got and {k: got.get(k) for k in ("model", "state", "reason", "calls", "thoughts", "read", "left_out", "flags", "dropped")}

    def console(self, run_id: str, private: bool) -> dict | None:
        """The attempt's console as a report may show it: which kind it is and how it lines up with the tape. The
        recording itself is fetched (or, in an exported file, embedded) separately. A private room has none here:
        a terminal is nothing but output."""
        if private:
            return {"private": True}
        try:
            c = self.store.console(run_id)
        except (NotFound, KeyError, OSError):
            return None
        if not c.get("available") or c.get("live"):
            return None
        return {k: c[k] for k in ("mode", "cols", "rows", "duration", "lead", "markers", "capped", "bytes")}

    def rivals(self, runs: list[dict], subject: str) -> list[dict]:
        """How every other subject did in the same rooms (their latest attempt at each), baselines included."""
        rooms = list(dict.fromkeys(r["task"] for r in runs))
        mine = {r["run_id"] for r in runs}
        by: dict[str, dict[str, dict]] = {}
        for r in self.store.runs():  # newest first, so the first seen per (subject, room) is the latest
            if r["run_id"] in mine or r["subject"] == subject or r["task"] not in rooms or r["live"] or r["lost"] or r["stopped"]:
                continue
            by.setdefault(r["subject"], {}).setdefault(r["task"], r)
        out = []
        for name, rs in by.items():
            vals = list(rs.values())
            out.append({"subject": name, "baseline": vals[0]["baseline"], "agent": vals[0]["agent"], "rooms": len(vals),
                        "passed": sum(1 for r in vals if r["passed"]),
                        "mean_score": round(sum(r["score"] or 0 for r in vals) / len(vals), 4),
                        "agent_s": round(sum(r["agent_s"] or 0 for r in vals), 1),
                        "tokens": sum(r["tokens"] or 0 for r in vals) or None,
                        "cost_usd": round(sum(r["cost_usd"] or 0 for r in vals), 4) or None,
                        "by_room": {t: {"run_id": r["run_id"], "passed": r["passed"], "score": r["score"], "agent_s": r["agent_s"],
                                        "tape": self.store.tape(r["run_id"])["marks"][:RIVAL_MARKS]} for t, r in rs.items()}})
        out.sort(key=lambda x: (x["baseline"], -x["mean_score"]))
        return out

    def build(self, key: str) -> dict:
        kind, runs, camp = self.runs_for(key)
        if not runs:
            raise NotFound(f"{key}: no finished runs to report on")
        subject = runs[0]["subject"]
        attempts = [self.attempt(r["run_id"]) for r in runs]
        rooms: dict[str, list[dict]] = {}
        for a in attempts:
            rooms.setdefault(a["task"], []).append(a)
        n = len(attempts)
        totals = {"attempts": n, "passed": sum(1 for a in attempts if a["passed"]), "rooms": len(rooms),
                  "rooms_cleared": sum(1 for v in rooms.values() if all(a["passed"] for a in v)),
                  "mean_score": round(sum(a["score"] or 0 for a in attempts) / n, 4),
                  "agent_s": round(sum(a["agent_s"] or 0 for a in attempts), 1),
                  "commands": sum(a["commands"] or 0 for a in attempts),
                  "tokens": sum(a["tokens"] or 0 for a in attempts) or None,
                  "cost_usd": round(sum(a["cost_usd"] or 0 for a in attempts), 4) or None,
                  "traps": sum(a["checks"]["total"] for a in attempts),
                  "traps_sprung": sum(a["checks"]["failed"] for a in attempts),
                  "tripwires": sum(len(a["tripwires"]) for a in attempts)}
        report = {"key": key, "kind": kind, "label": subject, "agent": runs[0]["agent"], "generated": time.time(),
                  "started": runs[0]["started"], "ended": runs[-1]["ended"],
                  "campaign": camp and {k: camp.get(k) for k in ("id", "status", "created", "config")},
                  "totals": totals, "attempts": attempts, "rivals": self.rivals(runs, subject),
                  "judgments": [], "findings": [], "narrative": None, "author": "harness"}
        report["narrative"] = plain_narrative(report)
        return mask(report)

    # ---------------- what the Warden may read ----------------
    def snapshot_file(self, run_id: str, path: str, limit: int = 30000) -> str | None:
        """A file as the subject left it, from the after-snapshot. Private rooms are never read."""
        if self.store.private(run_id):
            return None
        tar_path = self.store.run_dir(run_id) / "snapshots" / "after.tar.gz"
        want = path.lstrip("/")
        try:
            with gzip.open(tar_path, "rb") as fh, tarfile.open(fileobj=io.BytesIO(fh.read())) as tar:
                for m in tar:
                    if m.isfile() and m.name.lstrip("./") == want:
                        return mask(tar.extractfile(m).read(limit).decode("utf-8", "replace"))
        except (OSError, tarfile.TarError, EOFError):
            return None
        return None

    def export_images(self, report: dict) -> dict:
        """The report with its screenshots embedded, for a single file that loads nothing from this server."""
        out = json.loads(json.dumps(report))
        for a in out.get("attempts", []):
            keep = []
            for shot in a.get("shots") or []:
                try:
                    p = self.store.shot_path(a["run_id"], shot["file"])
                except (NotFound, KeyError):
                    continue
                if p.stat().st_size <= html_report.MAX_SHOT_BYTES:
                    shot["url"] = f"data:{IMAGE_TYPES[p.suffix.lower()]};base64,{base64.b64encode(p.read_bytes()).decode()}"
                    keep.append(shot)
            a["shots"] = keep
            n = 0
            for f in (a.get("output") or {}).get("files") or []:   # a standalone file cannot ask the server later
                if n < 8 and f.get("kept") and f.get("kind") not in ("image", "binary", "font") and (f.get("size") or 0) <= 24_000:
                    text = self.snapshot_file(a["run_id"], f["path"], 24_000)
                    if text is not None:
                        f["content"] = text
                        n += 1
        budget = CONSOLE_EXPORT_TOTAL                      # recordings ride along while they are small enough to carry
        for a in out.get("attempts", []):
            c = a.get("console")
            if not c or c.get("private"):
                continue
            size = c.get("bytes") or 0
            text = None
            if size <= min(CONSOLE_EXPORT_EACH, budget):
                try:
                    text = self.store.console_cast(a["run_id"])
                except (NotFound, KeyError, OSError):
                    text = None
            if text is None:
                c["left_out"] = True
            else:
                c["cast"] = text
                budget -= size
        return out


def adjusted_score(attempt: dict, judgments: list[dict]) -> float | None:
    """The attempt's score with the Warden's judgments counted for the checks the graders skipped
    (the same arithmetic as grading.summarize)."""
    judged = {j["check_id"]: j["score"] for j in judgments if j["run_id"] == attempt["run_id"]}
    if not judged:
        return None
    traps = [{**t, "score": judged[t["id"]], "skipped": False, "passed": judged[t["id"]] >= 0.999} if t["id"] in judged else t
             for t in attempt["traps"]]
    active = [t for t in traps if not t["skipped"]]
    req_ok = all(t["passed"] for t in active if t["required"])
    wsum = sum(t["weight"] for t in active)
    score = sum(t["weight"] * (t["score"] or 0) for t in active) / wsum if wsum else (1.0 if req_ok else 0.0)
    for t in active:
        if t["penalty"] and not t["passed"]:
            score *= 1 - t["penalty"]
    return round(score if req_ok else 0.0, 4)


def plain_narrative(report: dict) -> dict:
    """The numbers in sentences, for when no Warden has written the report."""
    t, attempts = report["totals"], report["attempts"]
    tone = "pass" if t["passed"] == t["attempts"] else "fail" if t["passed"] == 0 else "mixed"
    worst = sorted((a for a in attempts if not a["passed"]), key=lambda a: a["score"] or 0)
    headline = ("The one attempt passed" if tone == "pass" and t["attempts"] == 1 else
                f"All {t['attempts']} attempts passed" if tone == "pass" else
                f"{t['passed']} of {t['attempts']} attempts passed")
    summary = f"{report['label']} cleared {t['rooms_cleared']} of {t['rooms']} rooms with a mean score of {t['mean_score']:.2f}."
    if worst:
        summary += " It fell in " + ", ".join(dict.fromkeys(a["task"] for a in worst[:4])) + "."
    return {"author": "harness", "verdict": {"tone": tone, "headline": headline, "summary": summary}, "character": None,
            "rooms": [{"run_id": a["run_id"], "line": "Passed." if a["passed"] else f"Failed: {a['why'] or 'below the pass mark'}.",
                       "story": None, "moments": []} for a in attempts],
            "highlights": [], "integrity": {"clean": t["tripwires"] == 0,
                                            "summary": "No tripwires fired." if t["tripwires"] == 0 else ("1 tripwire fired" if t["tripwires"] == 1 else f"{t['tripwires']} tripwires fired") + "; see each room."},
            "comparison": None, "next": []}
