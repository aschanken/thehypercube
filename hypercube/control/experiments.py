"""Paired A/B experiments: a control arm and a treatment arm, run interleaved, then compared pair by pair.

An experiment is one record, runs/_experiments/<id>/experiment.json, that owns two ordinary campaigns (one per
arm) and the schedule that interleaves them (hypercube/experiment.py runs it). Each arm is an ordinary series, so
the archive, the reports, `GET /api/compare` and `campaign list/status` read it as they read any campaign; the
experiment adds the order the attempts ran in, and the statistics that pairing makes possible (hypercube/paired.py).

The arms queue, start, hold, pause, resume, wait for a lost model and stop together, through the campaign queue
(campaigns.py, "experiments"): one process runs both, and it picks up at the next unfinished entry of the
schedule. Two arms that would be filed as the same subject (harness, model and setup) are refused, since the
archive could not tell them apart.
"""

from __future__ import annotations

import json
import re
import secrets
from datetime import datetime, timezone
from pathlib import Path

from .. import experiment as runner
from .. import paired
from .. import pausing
from . import compare as comparemod
from . import subjects as subjectsmod
from .campaigns import Campaigns, ConfigError, validate

ARMS = runner.ARMS
ID = re.compile(r"^x-[0-9]{8}-[0-9]{6}-[0-9a-f]{4}$")


class Experiments:
    def __init__(self, store, campaigns: Campaigns):
        self.store, self.campaigns = store, campaigns
        self.dir = store.runs_dir / "_experiments"

    # ---------------- storage ----------------
    def _path(self, eid: str) -> Path:
        if not ID.match(eid or ""):
            raise KeyError(eid)
        return self.dir / eid / "experiment.json"

    def _load(self, eid: str) -> dict:
        try:
            return json.loads(self._path(eid).read_text())
        except (OSError, ValueError):
            raise KeyError(eid)

    def _ids(self) -> list[str]:
        if not self.dir.is_dir():
            return []
        # a folder that is not an experiment's (a stray name, a half-written record) must not take the list down
        return sorted(d.name for d in self.dir.iterdir() if ID.match(d.name) and (d / "experiment.json").exists())

    # ---------------- creating one ----------------
    def validate(self, raw: dict) -> tuple[dict, dict[str, dict]]:
        """(the experiment's own terms, {arm: a clean LaunchConfig}), or ConfigError keyed by field path ("a.agent.command",
        "repeat", ...). `raw` is {notes, tasks, repeat, parallel, order, seed, a: LaunchConfig, b: LaunchConfig}: the
        rooms, repeats and order are the experiment's, everything else is each arm's own."""
        raw = raw if isinstance(raw, dict) else {}
        err: dict[str, str] = {}
        notes = str(raw.get("notes") or "").strip()[:2000]
        if not notes:
            err["notes"] = "say what the experiment tests: what B changes against A, and what you expect"
        order = raw.get("order") if raw.get("order") in ("listed", "shuffled") else "listed"
        seed = raw.get("seed")
        if seed in (None, ""):
            seed = secrets.randbelow(2 ** 31) if order == "shuffled" else None
        else:
            try:
                seed = int(seed)
            except (TypeError, ValueError):
                err["seed"] = "a whole number"
        configs: dict[str, dict] = {}
        for arm in ARMS:
            given = raw.get(arm) if isinstance(raw.get(arm), dict) else {}
            cfg = {**given, "tasks": raw.get("tasks") or ["all"], "repeat": raw.get("repeat"), "parallel": raw.get("parallel"),
                   "order": "listed", "notes": str(given.get("notes") or "").strip() or f"arm {arm.upper()} of an A/B experiment: {notes}"}
            sub = dict(cfg.get("subject") or {})
            if sub.get("setup") and not (sub.get("harness") and sub.get("model")):
                # a setup word alone: the harness and the model are what the command says
                read = subjectsmod.derive(None, cfg.get("agent") if isinstance(cfg.get("agent"), dict) else {})
                for k in ("harness", "model"):
                    if not sub.get(k) and read.get(k) not in (None, "unknown"):
                        sub[k] = read[k]
                cfg["subject"] = sub
            try:
                configs[arm] = validate(cfg, self.store.task_ids())
            except ConfigError as e:
                err.update({(k if k in ("tasks", "repeat", "parallel") else f"{arm}.{k}"): v for k, v in e.errors.items()})
        if len(configs) == 2:
            a, b = configs["a"], configs["b"]
            ka, kb = (self.store.names.of(c["label"], c["agent"])["key"] if not c.get("subject") else subjectsmod.key(c["subject"])
                      for c in (a, b))
            if ka == kb or a["label"] == b["label"]:
                err["b.subject.setup"] = (f"both arms would be filed as {ka}, so the archive could not tell them apart: give each "
                                          "arm its own setup word (--a-setup main --b-setup pr-218)")
        if err:
            raise ConfigError(err)
        terms = {"notes": notes, "tasks": configs["a"]["tasks"], "repeat": configs["a"]["repeat"],
                 "parallel": configs["a"]["parallel"], "order": order, "seed": seed}
        return terms, configs

    def create(self, raw: dict) -> dict:
        terms, configs = self.validate(raw)
        with self.campaigns._lock:   # the record is on disk before the queue can start the arms
            now = datetime.now(timezone.utc)
            while True:
                eid = f"x-{now:%Y%m%d-%H%M%S}-{secrets.token_hex(2)}"
                if not self._path(eid).exists():
                    break
            ids = self.campaigns.create_arms(eid, configs)
            rec = {"id": eid, "created": now.timestamp(), **terms,
                   "arms": {arm: {"campaign": ids[arm], "label": configs[arm]["label"], "subject": configs[arm]["subject"],
                                  "notes": configs[arm]["notes"]} for arm in ARMS},
                   "schedule": runner.schedule(terms["tasks"], terms["repeat"], terms["order"], terms["seed"])}
            p = self._path(eid)
            p.parent.mkdir(parents=True, exist_ok=True)
            tmp = p.with_suffix(".json.tmp")
            tmp.write_text(json.dumps(rec, indent=1))
            tmp.replace(p)
            self.campaigns.tick()
        return self.get(eid, with_report=False)

    def stop(self, eid: str) -> dict:
        rec = self._load(eid)
        self.campaigns.stop(rec["arms"]["a"]["campaign"])   # stops both arms
        return self.get(eid, with_report=False)

    # ---------------- views ----------------
    def list(self) -> list[dict]:
        out = []
        for i in self._ids():
            try:
                out.append(self.get(i, with_report=False))
            except (KeyError, ValueError, OSError, TypeError):   # an unreadable record is left out, the rest are shown
                continue
        return sorted(out, key=lambda x: x["created"], reverse=True)

    def get(self, eid: str, with_report: bool = True) -> dict:
        rec = self._load(eid)
        arms = {}
        for arm in ARMS:
            cid = rec["arms"][arm]["campaign"]
            try:
                c = self.campaigns.get(cid)
            except KeyError:
                c = {"status": "missing", "progress": None, "runs": [], "score": None}
            arms[arm] = {**rec["arms"][arm], "sid": cid, "status": c["status"], "progress": c["progress"], "score": c.get("score"),
                         "paused": c.get("paused"), "name": subjectsmod.say(rec["arms"][arm]["subject"])
                         if rec["arms"][arm].get("subject") else rec["arms"][arm]["label"], "runs": c.get("runs") or []}
        graded = {arm: pausing.graded(self.store.runs_dir, rec["arms"][arm]["campaign"]) for arm in ARMS}
        schedule = []
        for arm, task, i in rec["schedule"]:
            mine = [r for r in arms[arm]["runs"] if r["task"] == task and self._index(r["run_id"]) == i]
            live = next((r for r in mine if r["live"]), None)
            done = next((r for r in mine if not r["live"] and not r["stopped"] and not r["lost"]), None)
            state = "graded" if i in graded[arm].get(task, set()) else "running" if live else "todo"
            schedule.append({"arm": arm, "task": task, "index": i, "state": state,
                             "run": (done or live or {}).get("run_id")})
        nxt = next((e for e in schedule if e["state"] != "graded"), None)
        sts = [arms[a]["status"] for a in ARMS]
        status = next((s for s in ("running", "paused", "queued", "failed", "stopped", "missing") if s in sts), "done")
        for a in ARMS:
            arms[a].pop("runs")
        out = {k: rec[k] for k in ("id", "created", "notes", "tasks", "repeat", "parallel", "order", "seed")}
        out.update(status=status, arms=arms,
                   progress={"total": len(schedule), "done": sum(1 for e in schedule if e["state"] == "graded"),
                             "next": nxt and {k: nxt[k] for k in ("arm", "task", "index")}},
                   schedule=schedule,
                   compare_route=f"#/archive?a={rec['arms']['a']['campaign']}&b={rec['arms']['b']['campaign']}&cmp=1")
        if with_report:
            out["report"] = self.report(rec)
        return out

    def _index(self, run_id: str) -> int:
        try:
            man = json.loads((self.store.runs_dir / run_id / "manifest.json").read_text())
        except (OSError, ValueError):
            try:
                man = json.loads((self.store.runs_dir / run_id / "live.json").read_text())
            except (OSError, ValueError):
                return 0
        return int((man.get("repeat") or {}).get("index") or 1)

    # ---------------- the paired result ----------------
    def _notes(self) -> dict:
        return {c["id"]: (c.get("config") or {}).get("notes") for c in self.campaigns.list()}

    def report(self, rec: dict) -> dict:
        """Per arm attempts, passes and mean score; the headline verdicts of GET /api/compare (the same code); and
        the paired block. `available: false` with a reason while an arm has no counted attempt yet."""
        a, b = rec["arms"]["a"]["campaign"], rec["arms"]["b"]["campaign"]
        return compared(self.store, [a], [b], self._notes(), pairing="repeat", experiment=rec["id"])

    def paired_for(self, a_ids: list[str], b_ids: list[str]) -> dict | None:
        """The `paired` block of GET /api/compare: when the arms are exactly the two arms of one experiment, the paired
        statistics with the arms as asked (B minus A), else None."""
        if len(a_ids) != 1 or len(b_ids) != 1:
            return None
        try:
            ex_a, ex_b = (self.campaigns._load(x).get("experiment") for x in (a_ids[0], b_ids[0]))
        except KeyError:
            return None
        if not ex_a or not ex_b or ex_a["id"] != ex_b["id"] or ex_a["arm"] == ex_b["arm"]:
            return None
        block = paired_block(self.store, a_ids, b_ids, pairing="repeat")
        return {"experiment": ex_a["id"], "orientation": "as run" if ex_a["arm"] == "a" else "swapped", **block}


def _attempts(store, sids: list[str]) -> list[dict]:
    """The attempts an arm counts (as compare counts them), with the attempt number each one ran as."""
    _, index = store.series_index()
    out = []
    for sid in sids:
        if sid not in index:
            continue
        for r in index[sid][2]:
            if not subjectsmod.counted(r):
                continue
            try:
                man = json.loads((store.runs_dir / r["run_id"] / "manifest.json").read_text())
            except (OSError, ValueError):
                man = {}
            out.append({"run_id": r["run_id"], "task": r["task"], "index": int((man.get("repeat") or {}).get("index") or 1),
                        "started_ts": r["started_ts"], "passed": r["passed"], "score": r["score"]})
    return out


def paired_block(store, a_ids: list[str], b_ids: list[str], pairing: str = "repeat") -> dict:
    pairs, lone = paired.pair_up(_attempts(store, a_ids), _attempts(store, b_ids), by=pairing)
    return paired.report(pairs, lone, pairing=pairing)


def compared(store, a_ids: list[str], b_ids: list[str], notes: dict | None = None, pairing: str = "repeat",
             experiment: str | None = None) -> dict:
    """What `ab report` prints, as JSON: compare.py's arms, headline and warnings, plus the paired block."""
    try:
        cmp = comparemod.compare(store, a_ids, b_ids, notes)
    except comparemod.UnknownSeries as e:
        return {"available": False, "why": f"no graded attempt yet in {', '.join(e.ids)}", "experiment": experiment}
    arm = lambda x: {k: x[k] for k in ("series", "subjects", "attempts", "passed", "pass_rate", "mean_score", "score_sd")}  # noqa: E731
    return {"available": True, "experiment": experiment, "a": arm(cmp["a"]), "b": arm(cmp["b"]),
            "shared_rooms": cmp["shared_rooms"], "headline": cmp["headline"], "warnings": cmp["warnings"],
            "paired": paired_block(store, a_ids, b_ids, pairing)}


# ---------------- reading it ----------------
HEADLINE = {"pass_rate": "pass rate", "mean_score": "mean score", "clean": "rooms clean", "any": "rooms passed once",
            "median_agent_s": "median s (passed)", "mean_commands": "commands", "fail_rate": "failed cmd share",
            "tokens": "tokens/attempt", "cost_usd": "cost/attempt"}


def _f(x) -> str:
    if x is None:
        return "not recorded"
    if isinstance(x, bool):
        return "pass" if x else "fail"
    if isinstance(x, (int, float)) and abs(x) >= 1000:
        return f"{x:,.0f}"
    if isinstance(x, float):
        return f"{x:.4g}"
    return str(x)


def render(view: dict) -> str:
    """`hypercube ab report`: an experiment (GET /api/experiments/{id}) in plain words."""
    out = [f"experiment {view['id']}  {view['status']}  {view['progress']['done']} of {view['progress']['total']} attempts graded",
           f"hypothesis: {view['notes']}",
           f"order: {view['order']}" + (f" (seed {view['seed']})" if view.get("seed") is not None else "")
           + f"; {view['repeat']} attempt(s) per room, {len(view['tasks'])} room(s), parallel {view['parallel']}",
           f"compare in the archive: {view['compare_route']}"]
    for arm in ARMS:
        x = view["arms"][arm]
        out.append(f"{arm.upper()}  {x['name']}  campaign {x['campaign']}  {x['status']}  notes: {x['notes']}")
    out.append("")
    out.append(render_report(view.get("report") or {}))
    return "\n".join(out)


def render_report(r: dict) -> str:
    if not r.get("available"):
        return f"No result yet: {r.get('why') or 'nothing graded'}."
    out = ["Per arm (attempts finished, not stopped or lost, and comparable):"]
    for arm in ARMS:
        x = r[arm]
        out.append(f"  {arm.upper()}: {x['attempts']} attempts, {x['passed']} passed, mean score {_f(x['mean_score'])}")
    out += ["", "Pooled, as the archive's Compare weighs it (the same code as GET /api/compare; shared rooms: "
            + (", ".join(r["shared_rooms"]) or "none") + "):"]
    for m, h in r["headline"].items():
        delta = "" if h["delta"] is None else f" ({'+' if h['delta'] > 0 else ''}{_f(h['delta'])})"
        out.append(f"  {HEADLINE.get(m, m):<18} A {_f(h['a'])} -> B {_f(h['b'])}{delta}: {h['verdict'] or 'no verdict'}")
        out.append(f"      {h['basis']}")
    p = r["paired"]
    out += ["", f"Paired: {p['pairing_basis']} ({p['n']} pairs; without a partner: A {len(p['unpaired']['a'])}, "
            f"B {len(p['unpaired']['b'])}):"]
    out.append(f"  {'room':<20} {'#':>2}  {'A':<14} {'B':<14} B-A score")
    for x in p["pairs"]:
        cell = lambda s: f"{_f(s['passed'])} {_f(s['score'])}"  # noqa: E731
        out.append(f"  {x['task']:<20} {x['index']:>2}  {cell(x['a']):<14} {cell(x['b']):<14} "
                   + ("not recorded" if x["score_delta"] is None else f"{x['score_delta']:+.4g}"))
    for side in ARMS:
        if p["unpaired"][side]:
            out.append(f"  unpaired in {side.upper()}: {', '.join(p['unpaired'][side])}")
    t, s = p["pass"], p["score"]
    out += ["", f"Pass or fail, {t['method']}:", f"  {t['basis']}",
            "", f"Score, {s['method']}; {s['resamples']:,} resamples, seed {s['seed']}:", f"  {s['basis']}"]
    if r.get("warnings"):
        out += ["", "Warnings:"] + [f"  - {w}" for w in r["warnings"]]
    return "\n".join(out)
