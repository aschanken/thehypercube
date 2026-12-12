"""Campaigns: one launch from the control room, which is `hypercube run` over some tasks for one subject.

A campaign runs as its own detached process, so it outlives the server and the browser. Its state is a JSON
file under runs/_campaigns/<id>/, and its runs are found by the campaign id each run records, so a restarted
server picks everything up again. Campaigns run one at a time, oldest first.

The cube can be held (paused): the running campaign finishes the attempt under way (or, paused "now", has it cut
off and re-run later), nothing new starts, and the hold outlives the control room and the machine. Released, the
paused campaign carries on from its first attempt without a verdict, ahead of anything queued. A campaign whose
process dies without being asked (the machine went down) is paused the same way and resumes by itself once
Docker answers again. A campaign whose model server stopped answering (hypercube/inference.py) is paused the same
way, its cut-off attempts are not verdicts, and it resumes by itself once that server answers again. See
hypercube/pausing.py.
"""

from __future__ import annotations

import json
import os
import re
import secrets
import signal
import subprocess
import sys
import threading
import time
from datetime import datetime, timezone
from pathlib import Path

from .. import inference, pausing
from .. import rooms as roomsmod
from ..config import REPO_ROOT
from . import subjects as subjectsmod
from .store import Store, pid_alive

ADAPTERS = ("command", "console", "openai-tools", "reference", "noop")
HOST = re.compile(r"^[A-Za-z0-9*]([A-Za-z0-9.*-]{0,251}[A-Za-z0-9])?$")
RELAY = re.compile(r"^\d{1,5}(=[A-Za-z0-9.-]{1,253}:\d{1,5})?$")
KIT = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._/:-]{0,127}$")
SIZE = re.compile(r"^\d{2,3}x\d{1,3}$")
LABEL = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,63}$")
ENV_NAME = re.compile(r"^[A-Z_][A-Z0-9_]{0,63}$")
MEMORY = re.compile(r"^\d+(\.\d+)?[kmgKMG]?[bB]?$")
STOP_GRACE = 45  # seconds a stopped campaign gets to tear its sandboxes down before it is killed
STRIKES = 3      # a campaign whose process keeps ending with nothing new graded is given up on after this many
MODEL_RECHECK = 15  # seconds between asking a paused campaign's model server whether it answers again
RESTARTS = 2        # times a campaign's model restart command is run, at most; after that it waits for a person
RESTART_AFTER = 20  # seconds a model server may stay silent before its restart command is run
RESTART_GAP = 300   # seconds a restarted server gets to load its model before the command is run again


def docker_ready() -> bool:
    """Whether Docker answers: after a reboot the control room can be up before it, and a run started then would
    be filed as a harness error instead of an attempt."""
    try:
        return subprocess.run(["docker", "version", "--format", "{{.Server.Version}}"], capture_output=True,
                              timeout=15).returncode == 0
    except (OSError, subprocess.TimeoutExpired):
        return False


class Refused(Exception):
    """A request the cube cannot honour now (the server answers 409 with this sentence)."""


class ConfigError(ValueError):
    def __init__(self, errors: dict[str, str]):
        super().__init__("; ".join(f"{k}: {v}" for k, v in errors.items()))
        self.errors = errors


def _num(v, lo, hi, kind=float):
    if v in (None, ""):
        return None
    try:
        n = kind(v)
    except (TypeError, ValueError):
        raise ValueError("must be a number")
    if not lo <= n <= hi:
        raise ValueError(f"must be between {lo} and {hi}")
    return n


def validate(raw: dict, task_ids) -> dict:
    """A clean LaunchConfig, or ConfigError naming every field that is wrong (keys are form field paths). `task_ids`
    is what the rooms are chosen from: a rooms.Catalog (the store's), or a plain list of ready stock room ids."""
    raw = raw if isinstance(raw, dict) else {}
    err: dict[str, str] = {}
    out: dict = {}
    if isinstance(raw.get("agent"), dict) and "ref" in raw["agent"] and "adapter" not in raw["agent"]:
        # an installed agent by reference (agents.py): the console launch it stands for, or why it cannot be used
        from .. import agents as agentsmod
        try:
            raw = {**raw, "agent": agentsmod.resolve(raw["agent"])}
        except agentsmod.AgentError as e:
            err["agent.ref"] = str(e)
            raw = {**raw, "agent": {"adapter": None}}

    label = str(raw.get("label") or "").strip()
    given = raw.get("subject") if isinstance(raw.get("subject"), dict) else {}
    given = {k: v for k, v in given.items() if v not in (None, "", [])}
    out["subject"] = None
    if given.get("harness") and given.get("model"):
        try:
            out["subject"] = subjectsmod.clean(given)
            label = label or subjectsmod.label_for(out["subject"])
        except ValueError as e:
            err["subject." + str(e).split(":")[0]] = str(e).split(": ", 1)[-1]
    elif given:
        err["subject.model" if given.get("harness") else "subject.harness"] = "give both harness and model, or neither"

    tasks = raw.get("tasks") or []
    if isinstance(tasks, str):
        tasks = [tasks]
    catalog = task_ids if isinstance(task_ids, roomsmod.Catalog) else roomsmod.Catalog.from_ids(list(task_ids))
    sel = roomsmod.select([str(t) for t in tasks], catalog)   # `all`, `added`, names: the same as the CLI
    if not tasks:
        err["tasks"] = "choose at least one room"
    elif sel.problems():
        err["tasks"] = "; ".join(sel.problems())
    elif not sel.ids:
        err["tasks"] = "choose at least one room"
    out["tasks"] = sel.ids

    for key, lo, hi, kind, default in (("repeat", 1, 20, int, 1), ("parallel", 1, 4, int, 1)):
        try:
            out[key] = _num(raw.get(key), lo, hi, kind) or default
        except ValueError as e:
            err[key] = str(e)
    out["order"] = raw.get("order") if raw.get("order") in ("listed", "shuffled") else "listed"

    a = raw.get("agent") if isinstance(raw.get("agent"), dict) else {}
    adapter = a.get("adapter")
    agent: dict = {"adapter": adapter}
    if "agent.ref" in err:
        pass
    elif adapter not in ADAPTERS:
        err["agent.adapter"] = "one of " + ", ".join(ADAPTERS)
    elif adapter == "command":
        cmd = str(a.get("command") or "").strip()
        if not cmd:
            err["agent.command"] = "the command template is required"
        elif "{prompt_file}" not in cmd and "{prompt}" not in cmd and "HC_PROMPT_FILE" not in cmd:
            err["agent.command"] = "the template must use {prompt_file} or {prompt}, or the agent never sees the task"
        agent.update(command=cmd, raw_prompt=bool(a.get("raw_prompt")))
    elif adapter == "console":
        # the agent inside the room on a recorded terminal: its kit, and the one line out to its model
        cmd = str(a.get("command") or "").strip()
        if not cmd:
            err["agent.command"] = "the command template is required"
        elif "{prompt_file}" not in cmd and "{prompt}" not in cmd and "HC_PROMPT_FILE" not in cmd:
            err["agent.command"] = "the template must use {prompt_file} or {prompt}, or the agent never sees the task"
        kit = str(a.get("kit") or "").strip()
        if kit and not KIT.match(kit):
            err["agent.kit"] = "a kit's name, as given to `hypercube kit --name`"
        lists = {}
        for key, rx, what in (("allow", HOST, "host names, such as api.anthropic.com"), ("relay", RELAY, "a port, or PORT=HOST:PORT"),
                              ("env", ENV_NAME, "the NAMES of environment variables on this machine, never their values")):
            v = a.get(key) or []
            v = [x.strip() for x in (v.split(",") if isinstance(v, str) else v) if str(x).strip()]
            if any(not rx.match(str(x)) for x in v):
                err[f"agent.{key}"] = what
            elif key == "env" and any(x not in os.environ for x in v):
                err["agent.env"] = ", ".join(x for x in v if x not in os.environ) + " is not set in the server's environment"
            lists[key] = [str(x) for x in v]
        size = str(a.get("size") or "").strip()
        if size and not SIZE.match(size):
            err["agent.size"] = "columns x rows, such as 120x36"
        agent.update(command=cmd, kit=kit or None, size=size or None, **lists)
        if isinstance(a.get("ref"), str) and isinstance(a.get("harness"), str):   # put there by agents.resolve
            agent.update(ref=a["ref"], harness=a["harness"], args=dict(a.get("args") or {}))
            dg = raw.get("diagnostics") if isinstance(raw.get("diagnostics"), dict) else {}
            if a.get("protocol") not in (None, "none") and not dg.get("model_log"):
                err["diagnostics.model_log"] = ("an installed agent reaches its model through the model recorder: give the "
                                                "model server as the model log")
    elif adapter == "openai-tools":
        endpoint, model = str(a.get("endpoint") or "").strip(), str(a.get("model") or "").strip()
        if not re.match(r"^https?://", endpoint):
            err["agent.endpoint"] = "an http(s) base URL such as http://localhost:1234/v1"
        if not model:
            err["agent.model"] = "the model name is required"
        key_env = str(a.get("api_key_env") or "").strip()
        if key_env and not ENV_NAME.match(key_env):
            err["agent.api_key_env"] = "the NAME of an environment variable on this machine, not the key"
        elif key_env and key_env not in os.environ:
            err["agent.api_key_env"] = f"{key_env} is not set in the server's environment"
        agent.update(endpoint=endpoint, model=model, api_key_env=key_env or None)
        try:
            agent["max_steps"] = _num(a.get("max_steps"), 1, 5000, int) or 200
        except ValueError as e:
            err["agent.max_steps"] = str(e)
    out["agent"] = agent
    # what the command and the label say by themselves; with no name given at all, that is the subject
    read = subjectsmod.derive(label if not out["subject"] else None, agent)
    known = not read["baseline"] and "unknown" not in (read["harness"], read["model"])
    out["subject_read"] = {k: read[k] for k in ("harness", "model", "setup")} if known or read["baseline"] else None
    if not label and not out["subject"] and known and not given:
        try:
            out["subject"] = subjectsmod.clean(read)
            label = subjectsmod.label_for(out["subject"])
        except ValueError:
            pass
    if not label and agent.get("adapter") in subjectsmod.BASELINE:
        label = agent["adapter"]
    if not label:
        err.setdefault("label", "give a nickname, or a harness and a model")
    elif not LABEL.match(label):
        err["label"] = "letters, digits, dot, dash or underscore, up to 64 characters"
    out["label"] = label

    lim = raw.get("limits") if isinstance(raw.get("limits"), dict) else {}
    res = raw.get("resources") if isinstance(raw.get("resources"), dict) else {}
    out["limits"], out["resources"] = {}, {}
    for box, src, key, lo, hi, kind in ((out["limits"], lim, "timeout_minutes", 0.5, 720, float),
                                        (out["limits"], lim, "max_commands", 1, 100000, int),
                                        (out["resources"], res, "cpus", 0.25, 64, float)):
        try:
            box[key] = _num(src.get(key), lo, hi, kind)
        except ValueError as e:
            err[f"{'limits' if box is out['limits'] else 'resources'}.{key}"] = str(e)
    mem = str(res.get("memory") or "").strip()
    if mem and not MEMORY.match(mem):
        err["resources.memory"] = "a Docker size such as 2g or 512m"
    out["resources"]["memory"] = mem or None

    # harness diagnostics: off unless asked for, exactly as on `hypercube run`
    dg = raw.get("diagnostics") if isinstance(raw.get("diagnostics"), dict) else {}
    out["diagnostics"] = {k: bool(dg.get(k)) for k in ("checkpoints", "phases", "grader_detail", "audit_scripts")}
    upstream = str(dg.get("model_log") or "").strip()
    if upstream and not re.match(r"^https?://", upstream):
        err["diagnostics.model_log"] = "the model server's http(s) address, such as http://127.0.0.1:8091"
    out["diagnostics"]["model_log"] = upstream or None
    ms = str(raw.get("model_server") or "").strip()
    if ms and ms.lower() not in inference.OFF and not re.match(r"^https?://[^\s]+$", ms):
        err["model_server"] = "the model server's http(s) address, such as http://127.0.0.1:8091, or off"
    out["model_server"] = ms or None
    mr = str(raw.get("model_restart") or "").strip()
    if len(mr) > 1000:
        err["model_restart"] = "up to 1000 characters"
    out["model_restart"] = mr or None
    out["keep"] = bool(raw.get("keep"))
    w = raw.get("warden") if isinstance(raw.get("warden"), dict) else {}
    out["warden"] = {"enabled": bool(w.get("enabled", True))}
    r = raw.get("reader") if isinstance(raw.get("reader"), dict) else {}
    out["reader"] = {"enabled": bool(r.get("enabled", False))}
    out["notes"] = str(raw.get("notes") or "")[:2000]
    if err:
        raise ConfigError(err)
    return out


def argv(config: dict, campaign_id: str, python: str = sys.executable) -> list[str]:
    a = config["agent"]
    cmd = [python, "-m", "hypercube.cli", "run", *config["tasks"], "--agent", a["adapter"], "--label", config["label"],
           "--repeat", str(config["repeat"]), "--parallel", str(config["parallel"]), "--campaign", campaign_id]
    if a["adapter"] == "command":
        cmd += ["--agent-cmd", a["command"]] + (["--raw-prompt"] if a.get("raw_prompt") else [])
    elif a["adapter"] == "console":
        cmd += ["--agent-cmd", a["command"]]
        cmd += ["--agent-kit", a["kit"]] if a.get("kit") else []
        cmd += ["--console-size", a["size"]] if a.get("size") else []
        for flag, key in (("--agent-allow", "allow"), ("--agent-relay", "relay"), ("--agent-env", "env")):
            for v in a.get(key) or []:
                cmd += [flag, v]
    elif a["adapter"] == "openai-tools":
        cmd += ["--endpoint", a["endpoint"], "--model", a["model"], "--max-steps", str(a["max_steps"])]
    dg = config.get("diagnostics") or {}          # a campaign saved before diagnostics has none
    cmd += [f for f, k in (("--checkpoints", "checkpoints"), ("--phases", "phases"), ("--grader-detail", "grader_detail"),
                                 ("--audit-scripts", "audit_scripts")) if dg.get(k)]
    cmd += ["--model-log", dg["model_log"]] if dg.get("model_log") else []
    cmd += ["--model-server", config["model_server"]] if config.get("model_server") else []
    if config["order"] == "shuffled":
        cmd.append("--shuffle")
    if config["keep"]:
        cmd.append("--keep")
    for flag, value in (("--timeout", config["limits"].get("timeout_minutes")),
                        ("--max-commands", config["limits"].get("max_commands")),
                        ("--cpus", config["resources"].get("cpus")), ("--memory", config["resources"].get("memory"))):
        if value:
            cmd += [flag, str(value)]
    return cmd


def model_server(config: dict) -> str | None:
    """The model server a campaign's runs watch, exactly as `hypercube run` will choose it."""
    a = config.get("agent") or {}
    return inference.server_for(explicit=config.get("model_server"), model_log=(config.get("diagnostics") or {}).get("model_log"),
                                endpoint=a.get("endpoint"), command=a.get("command"), relays=a.get("relay"))


class Campaigns:
    def __init__(self, store: Store, python: str = sys.executable, cwd: Path = REPO_ROOT):
        self.store, self.python, self.cwd = store, python, Path(cwd)
        self.dir = store.runs_dir / "_campaigns"
        self._procs: dict[str, subprocess.Popen] = {}
        self._lock = threading.RLock()
        self.ready = docker_ready   # tests replace it
        self._ready_seen = (0.0, False)
        self.model_probe = lambda url: inference.probe(url, timeout=3)   # tests replace it
        self._model_seen: dict[str, tuple[float, bool, str]] = {}
        self._restarters: dict[str, subprocess.Popen] = {}
        self.busy = lambda: None   # why something else has the cube (a room's proof, control/proof.py): nothing starts

    # ---------------- storage ----------------
    def _path(self, cid: str) -> Path:
        if not re.match(r"^c-[0-9]{8}-[0-9]{6}-[0-9a-f]{4}$", cid or ""):
            raise KeyError(cid)
        return self.dir / cid / "campaign.json"

    def _load(self, cid: str) -> dict:
        try:
            return json.loads(self._path(cid).read_text())
        except (OSError, ValueError):
            raise KeyError(cid)

    def _save(self, c: dict) -> None:
        p = self._path(c["id"])
        p.parent.mkdir(parents=True, exist_ok=True)
        tmp = p.with_suffix(".json.tmp")
        tmp.write_text(json.dumps(c, indent=1))
        tmp.replace(p)

    def _ids(self) -> list[str]:
        if not self.dir.is_dir():
            return []
        return sorted(d.name for d in self.dir.iterdir() if (d / "campaign.json").exists())

    # ---------------- views ----------------
    @staticmethod
    def _queue_order(cs: list[dict]) -> list[dict]:
        """The queued campaigns in the order they will start: those moved to the front by hand first (the latest
        move first), then the rest, oldest first."""
        q = [c for c in cs if c["status"] == "queued"]
        return sorted(q, key=lambda c: (0, -c["bumped"], c["created"]) if c.get("bumped") else (1, 0, c["created"]))

    def _positions(self, cs: list[dict] | None = None) -> dict[str, int]:
        """{campaign id: 1-based place in the queue}, queued campaigns only. An experiment's arms start together, so
        they share one place."""
        pos, seen = {}, {}
        for c in self._queue_order([self._load(i) for i in self._ids()] if cs is None else cs):
            unit = c["experiment"]["id"] if c.get("experiment") else c["id"]
            pos[c["id"]] = seen.setdefault(unit, len(seen) + 1)
        return pos

    def _view(self, c: dict, with_runs: bool = False, runs: list[dict] | None = None, pos: dict[str, int] | None = None) -> dict:
        pos = self._positions() if pos is None else pos
        runs = self.store.runs(campaign=c["id"]) if runs is None else runs
        done = [r for r in runs if not r["live"] and not r["lost"] and not r["stopped"]]   # graded attempts only
        total = len(c["config"]["tasks"]) * c["config"]["repeat"]
        out = {k: c.get(k) for k in ("id", "label", "status", "created", "started", "ended", "config", "error", "pid", "reported", "read",
                                     "resumes", "resumed", "experiment")}
        out.update(queue=pos.get(c["id"]) if c["status"] == "queued" else None,
                   run_ids=[r["run_id"] for r in reversed(runs)],
                   current=[{"run_id": r["run_id"], "task": r["task"], "phase": r["phase"]} for r in runs if r["live"]],
                   progress={"total": total, "done": len(done), "passed": sum(1 for r in done if r["passed"]),
                             "failed": sum(1 for r in done if not r["passed"])},
                   score=round(sum(r["score"] or 0 for r in done) / len(done), 4) if done else None,
                   tokens=sum(r["tokens"] or 0 for r in done) or None,
                   cost_usd=round(sum(r["cost_usd"] or 0 for r in done), 4) or None,
                   stopping=bool(c.get("stop_requested")) and c["status"] == "running",
                   pausing=({"now": bool(c.get("pause_now")), "asked": c["pause_requested"]}
                            if c.get("pause_requested") and c["status"] == "running" and not c.get("stop_requested") else None),
                   paused=({"at": c.get("paused_at"), "reason": c.get("pause_reason") or "paused", "note": c.get("pause_note"),
                            **({"model": self._model_view(c)} if c.get("pause_reason") == "inference" else {})}
                           if c["status"] == "paused" else None),
                   model_server=model_server(c["config"]),
                   requeued=sum(1 for r in runs if r.get("paused") or (r["lost"] and c["status"] in ("paused", "running"))),
                   report=c["id"] if (self.store.runs_dir / "_reports" / c["id"] / "report.json").exists() else None)
        if with_runs:
            out["runs"] = list(reversed(runs))
        return out

    def _model_view(self, c: dict) -> dict:
        url = model_server(c["config"]) or (c.get("inference") or {}).get("url")
        seen = self._model_seen.get(url or "")
        rs = c.get("model_restarts") or []
        return {"url": url, "lost_at": (c.get("inference") or {}).get("at"), "detail": (c.get("inference") or {}).get("detail"),
                "cut": (c.get("inference") or {}).get("cut"), "answers": seen[1] if seen else None,
                "checked": seen[0] if seen else None, "seen": seen[2] if seen else None,
                "restart": ({"command": c["config"]["model_restart"], "used": len(rs), "max": RESTARTS,
                             "last": rs[-1]["at"] if rs else None, "code": rs[-1].get("code") if rs else None}
                            if c["config"].get("model_restart") else None)}

    def _restart_model(self, c: dict) -> bool:
        """Run a paused campaign's model restart command (once the server has been silent RESTART_AFTER seconds,
        at most RESTARTS times, RESTART_GAP apart). Its output goes to model-restart.log beside the campaign."""
        cmd = c["config"].get("model_restart")
        rs = c.setdefault("model_restarts", [])
        if rs and rs[-1].get("code") is None:      # the last one: still running?
            proc = self._restarters.get(c["id"])
            code = proc.poll() if proc else -1
            if code is None:
                return False
            rs[-1]["code"] = code
            self._restarters.pop(c["id"], None)
            self._save(c)
        now = time.time()
        if (not cmd or len(rs) >= RESTARTS or now - (c.get("paused_at") or now) < RESTART_AFTER
                or (rs and now - rs[-1]["at"] < RESTART_GAP)):
            return False
        d = self._path(c["id"]).parent
        try:
            with open(d / "model-restart.log", "ab") as log:
                log.write(f"\n--- {datetime.now(timezone.utc).isoformat()} $ {cmd}\n".encode())
                log.flush()
                proc = subprocess.Popen(cmd, shell=True, cwd=self.cwd, stdin=subprocess.DEVNULL, stdout=log,
                                        stderr=subprocess.STDOUT, start_new_session=True)
        except OSError as e:
            rs.append({"at": now, "code": -1, "error": str(e)})
            self._save(c)
            return False
        self._restarters[c["id"]] = proc
        rs.append({"at": now, "code": None, "pid": proc.pid})
        self._save(c)
        return True

    def _model_ok(self, c: dict) -> bool:
        """Whether a campaign's model server answers (asked at most every MODEL_RECHECK seconds). A campaign with no
        server to watch is always ready; an experiment's arm is ready when both arms' servers answer."""
        if c.get("experiment"):
            return all(self._model_ok({**x, "experiment": None}) for x in self._arms(c))
        url = model_server(c["config"]) or (c.get("inference") or {}).get("url")
        if not url:
            return True
        at, ok, what = self._model_seen.get(url, (0.0, False, ""))
        if time.time() - at > MODEL_RECHECK:
            ok, what = self.model_probe(url)
            self._model_seen[url] = (time.time(), ok, what)
        return ok

    def list(self) -> list[dict]:
        with self._lock:
            self.tick()
            # one walk of the runs folder for the whole list, not one a campaign: the list is asked for every two
            # seconds by the housekeeping loop, and a walk a campaign was tens of thousands of stats each time
            by: dict[str, list[dict]] = {}
            for r in self.store.runs():
                if r["campaign"]:
                    by.setdefault(r["campaign"], []).append(r)
            cs = [self._load(i) for i in self._ids()]
            pos = self._positions(cs)
            return sorted((self._view(c, runs=by.get(c["id"], []), pos=pos) for c in cs), key=lambda c: c["created"], reverse=True)

    def get(self, cid: str) -> dict:
        with self._lock:
            self.tick()
            return self._view(self._load(cid), with_runs=True)

    def console(self, cid: str, tail: int = 20000) -> str:
        p = self._path(cid).parent / "console.log"
        try:
            data = p.read_bytes()
        except OSError:
            return ""
        return data[-tail:].decode("utf-8", "replace")

    # ---------------- lifecycle ----------------
    def create(self, raw: dict) -> dict:
        config = validate(raw, self.store.catalog())
        with self._lock:
            now = datetime.now(timezone.utc)
            cid = f"c-{now:%Y%m%d-%H%M%S}-{secrets.token_hex(2)}"
            c = {"id": cid, "label": config["label"], "status": "queued", "created": now.timestamp(), "started": None,
                 "ended": None, "config": config, "pid": None, "error": None, "stop_requested": None}
            if config.get("subject"):
                self.store.names.put(config["label"], config["subject"])
            self._save(c)
            self.tick()
            return self._view(self._load(cid))

    def _start(self, c: dict) -> None:
        if c.get("experiment"):
            return self._start_arms(c)
        d = self._path(c["id"]).parent
        env = {**os.environ, "HC_RUNS_DIR": str(self.store.runs_dir), "HC_TASKS_DIR": str(self.store.tasks_dir),
               "HC_ROOMS_DIR": str(self.store.rooms_dir), "PYTHONUNBUFFERED": "1"}
        key_env = c["config"]["agent"].get("api_key_env")
        if key_env and os.environ.get(key_env):
            env["HC_AGENT_API_KEY"] = os.environ[key_env]
        resume = c["status"] == "paused"
        cmd = argv(c["config"], c["id"], self.python) + (["--resume"] if resume else [])
        pausing.pause_file(self.store.runs_dir, c["id"]).unlink(missing_ok=True)
        pausing.inference_file(self.store.runs_dir, c["id"]).unlink(missing_ok=True)
        try:
            log = open(d / "console.log", "ab")
            proc = subprocess.Popen(cmd, cwd=self.cwd, env=env, stdin=subprocess.DEVNULL, stdout=log,
                                    stderr=subprocess.STDOUT, start_new_session=True)
            log.close()
        except OSError as e:
            c.update(status="failed", ended=time.time(), error=f"could not start: {e}")
            self._save(c)
            return
        self._procs[c["id"]] = proc
        self._running(c, proc)

    def _running(self, c: dict, proc: subprocess.Popen) -> None:
        if c["status"] == "paused":
            c.update(resumes=(c.get("resumes") or 0) + 1, resumed=time.time(), paused_at=None, pause_reason=None,
                     pause_note=None)
        c.update(status="running", started=c.get("started") or time.time(), pid=proc.pid, graded_at_start=self._graded(c))
        self._save(c)

    def mark(self, cid: str, **fields) -> None:
        """Note something on the campaign's record (the server uses it to send the Warden in once)."""
        with self._lock:
            c = self._load(cid)
            c.update(fields)
            self._save(c)

    # ---------------- holding the cube ----------------
    def _hold_path(self) -> Path:
        return self.dir / "hold.json"

    def _hold(self) -> dict | None:
        try:
            return json.loads(self._hold_path().read_text())
        except (OSError, ValueError):
            return None

    def _hold_view(self) -> dict:
        h = self._hold()
        cs = [self._load(i) for i in self._ids()]
        running = [c["id"] for c in cs if c["status"] == "running"]
        return {"held": bool(h), "since": (h or {}).get("since"), "now": bool((h or {}).get("now")),
                "running": running,
                "paused": [c["id"] for c in sorted(cs, key=lambda c: c["created"]) if c["status"] == "paused"],
                "queued": sum(1 for c in cs if c["status"] == "queued"),
                "busy": self.busy(),   # a room's proof has the cube: queued campaigns wait for it
                # nothing is under way: the control room, and the machine, can go down without cutting anything off
                "quiet": not running and not self.busy()}

    def hold(self) -> dict:
        with self._lock:
            self.tick()
            return self._hold_view()

    def pause(self, now: bool = False) -> dict:
        """Hold the cube. The running campaign finishes the attempts under way and starts no new one; with `now`,
        they are cut off and recorded as paused, to be run again from the start when the cube is released."""
        with self._lock:
            h = self._hold() or {"since": time.time(), "now": False}
            h["now"] = bool(h.get("now") or now)
            self.dir.mkdir(parents=True, exist_ok=True)
            tmp = self._hold_path().with_suffix(".json.tmp")
            tmp.write_text(json.dumps(h))
            tmp.replace(self._hold_path())
            for cid in self._ids():
                c = self._load(cid)
                if c["status"] != "running" or c.get("stop_requested"):
                    continue
                pausing.pause_file(self.store.runs_dir, cid).touch()
                c["pause_requested"] = c.get("pause_requested") or time.time()
                if now and not c.get("pause_now"):
                    c["pause_now"] = time.time()
                    try:
                        os.kill(c["pid"], signal.SIGTERM)
                    except (OSError, TypeError):
                        pass
                self._save(c)
            self.tick()
            return self._hold_view()

    def resume(self) -> dict:
        """Release the cube: a campaign still finishing its attempts simply carries on, a paused one starts again
        from where it was, then the queue moves as before."""
        with self._lock:
            self._hold_path().unlink(missing_ok=True)
            for cid in self._ids():
                c = self._load(cid)
                if c["status"] == "running" and c.get("pause_requested") and not c.get("pause_now"):
                    pausing.pause_file(self.store.runs_dir, cid).unlink(missing_ok=True)
                    c["pause_requested"] = None
                    self._save(c)
            self.tick()
            return self._hold_view()

    def stop(self, cid: str) -> dict:
        with self._lock:
            for other in self._arms(self._load(cid)):   # an experiment's arms are stopped together
                if other["id"] != cid:
                    self._stop_one(other)
            return self._stop_one(self._load(cid))

    def next(self, cid: str) -> dict:
        """Move a queued campaign to the front of the queue (behind any paused campaign, which always resumes first).
        An experiment's arms move together."""
        with self._lock:
            c = self._load(cid)
            if c["status"] != "queued":
                raise Refused(f"only a queued campaign can be moved up; this one is {c['status']}")
            now = time.time()
            for x in self._arms(c):
                if x["status"] == "queued":
                    x["bumped"] = now
                    self._save(x)
            self.tick()
            return self._view(self._load(cid))

    def _stop_one(self, c: dict) -> dict:
        with self._lock:
            cid = c["id"]
            if c["status"] in ("queued", "paused"):
                c.update(status="stopped", ended=time.time())
                pausing.pause_file(self.store.runs_dir, cid).unlink(missing_ok=True)
                pausing.inference_file(self.store.runs_dir, cid).unlink(missing_ok=True)
            elif c["status"] == "running" and not c.get("stop_requested"):
                c["stop_requested"] = time.time()
                try:
                    os.kill(c["pid"], signal.SIGTERM)
                except (OSError, TypeError):
                    pass
            self._save(c)
            self.tick()
            return self._view(self._load(cid))

    def tick(self) -> None:
        """Bring every campaign's status in line with reality, then start the next queued one if the cube is free."""
        with self._lock:
            cs = [self._load(i) for i in self._ids()]
            for c in cs:
                if c["status"] != "running":
                    continue
                proc = self._procs.get(c["id"])
                code = proc.poll() if proc else None
                alive = (proc is not None and code is None) or (proc is None and pid_alive(c.get("pid")))
                if alive and c.get("stop_requested") and time.time() - c["stop_requested"] > STOP_GRACE:
                    self._kill(c)
                    alive = False
                if alive:
                    continue
                self._procs.pop(c["id"], None)
                runs = self.store.runs(campaign=c["id"])
                for r in runs:   # a process that died mid-run leaves its sandbox behind
                    if r["lost"] and not c.get("config", {}).get("keep"):
                        cleanup_sandbox(r["run_id"])
                graded = sum(map(len, pausing.graded(self.store.runs_dir, c["id"]).values()))
                total = len(c["config"]["tasks"]) * c["config"]["repeat"]
                now = time.time()
                lost = pausing.inference_lost(self.store.runs_dir, c["id"])
                if c.get("stop_requested"):
                    c.update(status="stopped", ended=now)
                elif graded >= total:
                    c.update(status="done", ended=now)
                elif lost:
                    # its model server stopped answering: the attempts it cut off are not verdicts. It waits for the
                    # server (or for the cube to be released, if it is also held), then runs them again.
                    c.update(status="paused", paused_at=now, pause_reason="inference", inference=lost,
                             pause_note=(f"{lost['cut']} attempt(s) cut off when" if lost.get("cut") else "no attempt started after")
                             + f" the model server at {lost.get('url')} stopped answering ({lost.get('detail') or 'no answer'})")
                    self._model_seen.pop(lost.get("url") or "", None)   # ask afresh before starting it again
                elif c.get("pause_requested"):
                    c.update(status="paused", paused_at=now, pause_reason="paused", pause_note=None)
                else:
                    # it ended with attempts left and nobody asked: the machine went down, or the process was
                    # killed. Pick it up again, unless it keeps ending without grading anything new.
                    c["strikes"] = 0 if self._graded(c) > (c.get("graded_at_start") or 0) else (c.get("strikes") or 0) + 1
                    if c["strikes"] >= STRIKES:
                        c.update(status="failed", ended=now,
                                 error=f"the campaign process ended {STRIKES} times in a row without grading an attempt "
                                       f"({graded} of {total} graded); see its console log")
                    else:
                        c.update(status="paused", paused_at=now, pause_reason="interrupted",
                                 pause_note=f"its process ended with {total - graded} of {total} attempts left")
                c.update(pause_requested=None, pause_now=None)
                if c["status"] != "paused":
                    pausing.pause_file(self.store.runs_dir, c["id"]).unlink(missing_ok=True)
                self._save(c)
            if not any(c["status"] == "running" for c in cs) and not self._hold() and not self.busy():
                # a paused campaign picks up again before anything queued after it
                waiting = sorted((c for c in cs if c["status"] == "paused"), key=lambda c: c["created"]) + self._queue_order(cs)
                # one waiting on a model server that does not answer yet is passed over (its restart command, if
                # it has one, is run): the next can go
                ready, arms_seen = [], set()
                for w in waiting:
                    if w.get("experiment"):   # an experiment's two arms start, wait and restart their model as one
                        if w["experiment"]["id"] in arms_seen:
                            continue
                        arms_seen.add(w["experiment"]["id"])
                    if self._model_ok(w):
                        ready.append(w)
                    elif w["status"] == "paused" and w.get("pause_reason") == "inference" and self._restart_model(w):
                        self._model_seen.pop(model_server(w["config"]) or "", None)
                waiting = ready
                if waiting and self._docker_ok():
                    self._start(waiting[0])

    # ---------------- experiments: the two arms of one A/B experiment, run by one process ----------------
    def _arms(self, c: dict) -> list[dict]:
        """The campaigns that start and stop with c: both arms of its experiment (hypercube/control/experiments.py),
        or c alone."""
        if not c.get("experiment"):
            return [c]
        return [self._load(x) for x in c["experiment"]["arms"].values()]

    def _graded(self, c: dict) -> int:
        """Attempts graded so far by c, or by both arms of its experiment (one process makes progress for both)."""
        return sum(len(s) for x in self._arms(c) for s in pausing.graded(self.store.runs_dir, x["id"]).values())

    def create_arms(self, eid: str, configs: dict[str, dict]) -> dict[str, str]:
        """Queue the arms of one experiment, already validated, as campaigns that start and stop together.
        Returns {arm: campaign id}."""
        with self._lock:
            now = datetime.now(timezone.utc)
            ids: dict[str, str] = {}
            for arm in configs:
                while True:
                    cid = f"c-{now:%Y%m%d-%H%M%S}-{secrets.token_hex(2)}"
                    if cid not in ids.values() and not self._path(cid).exists():
                        break
                ids[arm] = cid
            for arm, config in configs.items():
                c = {"id": ids[arm], "label": config["label"], "status": "queued", "created": now.timestamp(), "started": None,
                     "ended": None, "config": config, "pid": None, "error": None, "stop_requested": None,
                     "experiment": {"id": eid, "arm": arm, "arms": ids}}
                if config.get("subject"):
                    self.store.names.put(config["label"], config["subject"])
                self._save(c)
            return ids

    def _start_arms(self, c: dict) -> None:
        """Start an experiment: one process (hypercube/experiment.py) runs both arms' attempts in its schedule's
        order, and both arm campaigns are marked running under it."""
        ex = c["experiment"]
        arms = [x for x in self._arms(c) if x["status"] in ("queued", "paused")]
        d = self.store.runs_dir / "_experiments" / ex["id"]
        env = {**os.environ, "HC_RUNS_DIR": str(self.store.runs_dir), "HC_TASKS_DIR": str(self.store.tasks_dir),
               "HC_ROOMS_DIR": str(self.store.rooms_dir), "PYTHONUNBUFFERED": "1"}
        for x in arms:
            pausing.pause_file(self.store.runs_dir, x["id"]).unlink(missing_ok=True)
            pausing.inference_file(self.store.runs_dir, x["id"]).unlink(missing_ok=True)
        try:
            d.mkdir(parents=True, exist_ok=True)
            log = open(d / "console.log", "ab")
            proc = subprocess.Popen([self.python, "-m", "hypercube.experiment", ex["id"], "--python", self.python], cwd=self.cwd,
                                    env=env, stdin=subprocess.DEVNULL, stdout=log, stderr=subprocess.STDOUT, start_new_session=True)
            log.close()
        except OSError as e:
            for x in arms:
                x.update(status="failed", ended=time.time(), error=f"could not start: {e}")
                self._save(x)
            return
        for x in arms:
            self._procs[x["id"]] = proc
            self._running(x, proc)

    def _docker_ok(self) -> bool:
        at, ok = self._ready_seen
        if ok or time.time() - at > 20:   # asked again at most every 20 s while it is not answering
            ok = bool(self.ready())
            self._ready_seen = (time.time(), ok)
        return ok

    def _kill(self, c: dict) -> None:
        try:
            os.killpg(c["pid"], signal.SIGKILL)
        except (OSError, TypeError):
            pass
        for r in self.store.runs(campaign=c["id"]):
            if r["live"] or r["lost"]:
                cleanup_sandbox(r["run_id"])


def cleanup_sandbox(run_id: str) -> None:
    """Remove whatever a killed run left in Docker: its container, sidecars and network."""
    try:
        p = subprocess.run(["docker", "ps", "-aq", "--filter", f"name=^hc-{run_id}"], capture_output=True, text=True, timeout=30)
        ids = p.stdout.split()
        if ids:
            subprocess.run(["docker", "rm", "-f", "-v", *ids], capture_output=True, timeout=120)
        subprocess.run(["docker", "network", "rm", f"hc-net-{run_id}"], capture_output=True, timeout=60)
    except (OSError, subprocess.TimeoutExpired):
        pass
