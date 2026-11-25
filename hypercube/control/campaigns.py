"""Campaigns: one launch from the control room, which is `hypercube run` over some tasks for one subject.

A campaign runs as its own detached process, so it outlives the server and the browser. Its state is a JSON
file under runs/_campaigns/<id>/, and its runs are found by the campaign id each run records, so a restarted
server picks everything up again. Campaigns run one at a time, oldest first.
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


def validate(raw: dict, task_ids: list[str]) -> dict:
    """A clean LaunchConfig, or ConfigError naming every field that is wrong (keys are form field paths)."""
    raw = raw if isinstance(raw, dict) else {}
    err: dict[str, str] = {}
    out: dict = {}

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
    if tasks == ["all"]:
        tasks = list(task_ids)
    unknown = [t for t in tasks if t not in task_ids]
    if not tasks:
        err["tasks"] = "choose at least one room"
    elif unknown:
        err["tasks"] = "unknown or unready: " + ", ".join(map(str, unknown))
    out["tasks"] = list(dict.fromkeys(tasks))

    for key, lo, hi, kind, default in (("repeat", 1, 20, int, 1), ("parallel", 1, 4, int, 1)):
        try:
            out[key] = _num(raw.get(key), lo, hi, kind) or default
        except ValueError as e:
            err[key] = str(e)
    out["order"] = raw.get("order") if raw.get("order") in ("listed", "shuffled") else "listed"

    a = raw.get("agent") if isinstance(raw.get("agent"), dict) else {}
    adapter = a.get("adapter")
    agent: dict = {"adapter": adapter}
    if adapter not in ADAPTERS:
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
    out["diagnostics"] = {k: bool(dg.get(k)) for k in ("checkpoints", "phases", "grader_detail")}
    upstream = str(dg.get("model_log") or "").strip()
    if upstream and not re.match(r"^https?://", upstream):
        err["diagnostics.model_log"] = "the model server's http(s) address, such as http://127.0.0.1:8091"
    out["diagnostics"]["model_log"] = upstream or None
    out["keep"] = bool(raw.get("keep"))
    w = raw.get("warden") if isinstance(raw.get("warden"), dict) else {}
    out["warden"] = {"enabled": bool(w.get("enabled", True))}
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
    cmd += [f for f, k in (("--checkpoints", "checkpoints"), ("--phases", "phases"), ("--grader-detail", "grader_detail")) if dg.get(k)]
    cmd += ["--model-log", dg["model_log"]] if dg.get("model_log") else []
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


class Campaigns:
    def __init__(self, store: Store, python: str = sys.executable, cwd: Path = REPO_ROOT):
        self.store, self.python, self.cwd = store, python, Path(cwd)
        self.dir = store.runs_dir / "_campaigns"
        self._procs: dict[str, subprocess.Popen] = {}
        self._lock = threading.RLock()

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
    def _view(self, c: dict, with_runs: bool = False) -> dict:
        runs = self.store.runs(campaign=c["id"])
        done = [r for r in runs if not r["live"] and not r["lost"] and not r["stopped"]]   # graded attempts only
        total = len(c["config"]["tasks"]) * c["config"]["repeat"]
        out = {k: c.get(k) for k in ("id", "label", "status", "created", "started", "ended", "config", "error", "pid", "reported")}
        out.update(run_ids=[r["run_id"] for r in reversed(runs)],
                   current=[{"run_id": r["run_id"], "task": r["task"], "phase": r["phase"]} for r in runs if r["live"]],
                   progress={"total": total, "done": len(done), "passed": sum(1 for r in done if r["passed"]),
                             "failed": sum(1 for r in done if not r["passed"])},
                   score=round(sum(r["score"] or 0 for r in done) / len(done), 4) if done else None,
                   tokens=sum(r["tokens"] or 0 for r in done) or None,
                   cost_usd=round(sum(r["cost_usd"] or 0 for r in done), 4) or None,
                   stopping=bool(c.get("stop_requested")) and c["status"] == "running",
                   report=(self.store.runs_dir / "_reports" / c["id"] / "report.json").exists())
        if with_runs:
            out["runs"] = list(reversed(runs))
        return out

    def list(self) -> list[dict]:
        with self._lock:
            self.tick()
            return sorted((self._view(self._load(i)) for i in self._ids()), key=lambda c: c["created"], reverse=True)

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
        config = validate(raw, self.store.task_ids())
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
        d = self._path(c["id"]).parent
        env = {**os.environ, "HC_RUNS_DIR": str(self.store.runs_dir), "HC_TASKS_DIR": str(self.store.tasks_dir),
               "PYTHONUNBUFFERED": "1"}
        key_env = c["config"]["agent"].get("api_key_env")
        if key_env and os.environ.get(key_env):
            env["HC_AGENT_API_KEY"] = os.environ[key_env]
        cmd = argv(c["config"], c["id"], self.python)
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
        c.update(status="running", started=time.time(), pid=proc.pid)
        self._save(c)

    def mark(self, cid: str, **fields) -> None:
        """Note something on the campaign's record (the server uses it to send the Warden in once)."""
        with self._lock:
            c = self._load(cid)
            c.update(fields)
            self._save(c)

    def stop(self, cid: str) -> dict:
        with self._lock:
            c = self._load(cid)
            if c["status"] == "queued":
                c.update(status="stopped", ended=time.time())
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
                finished = [r for r in runs if not r["live"] and not r["lost"]]
                total = len(c["config"]["tasks"]) * c["config"]["repeat"]
                if c.get("stop_requested"):
                    status = "stopped"
                elif len(finished) >= total:
                    status = "done"
                else:
                    status = "failed"
                    c["error"] = f"the campaign process ended after {len(finished)} of {total} runs; see its console log"
                c.update(status=status, ended=time.time())
                self._save(c)
            if not any(c["status"] == "running" for c in cs):
                queued = sorted((c for c in cs if c["status"] == "queued"), key=lambda c: c["created"])
                if queued:
                    self._start(queued[0])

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
