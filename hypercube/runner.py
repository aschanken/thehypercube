"""Runs one task with one agent: build -> seal -> snapshot -> agent -> grade -> record."""

from __future__ import annotations

import json
import os
import platform
import secrets
import subprocess
import threading
import time
import traceback
from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
from pathlib import Path

from . import __version__
from . import docker as dk
from . import kitid
from . import metrics as metricsmod
from . import shots as shotsmod
from . import snapshot
from .adapters import Adapter, AgentContext
from .config import PACKAGE_DIR, settings
from .grading import GRADER_MOUNT, Grader, summarize
from .pausing import CALL_FILE
from .sandbox import SANDBOX_REV, Sandbox
from .sampler import Sampler
from .task import Task
from .trace import EventLog, Phases


# Set to ask every run in this process to wind down: the agent is stopped, grading is skipped, the sandbox is
# destroyed and the run is recorded as stopped. `hypercube run` sets it on SIGTERM (the control room's stop).
STOP = threading.Event()
STOP_REASON = "stopped"  # "paused" when the campaign was paused, "inference" when the model server stopped
                         # answering: either way the run is re-run when the campaign resumes
# The model server this process watches (hypercube/inference.py), set by `hypercube run`: an attempt during which it
# stopped answering is cut off and recorded as paused, never graded.
WATCH = None
_BUILD_LOCK = threading.Lock()  # parallel runs share image layers; build them one at a time


class CallWatch(threading.Thread):
    """Watches for CALL_FILE while the agent works (and only then). When it appears the clock is set to now, in the
    context the adapters poll and in the sandbox that refuses commands past it, so the agent ends as if its time
    had just run out and the attempt is graded as usual. `stop()` ends the watch and says what was called, if
    anything: once it returns the watcher can no longer fire."""

    def __init__(self, run_dir: Path, ctx, started: float, limit_s: float, poll: float = 1.0, on_call=None):
        super().__init__(daemon=True, name="call-watch")
        self.path, self.ctx, self.started, self.limit_s, self.poll, self.on_call = run_dir / CALL_FILE, ctx, started, limit_s, poll, on_call
        self.done, self.lock, self.called = threading.Event(), threading.Lock(), None

    def run(self) -> None:
        while not self.done.wait(self.poll):
            if self.path.exists():
                return self.fire()

    def fire(self) -> None:
        with self.lock:   # stop() takes the same lock: a call is either in before the agent phase ends, or never
            if self.done.is_set() or self.called:
                return
            now = time.time()
            self.ctx.deadline = self.ctx.sb.deadline = now
            self.called = {"at": now, "agent_s": round(now - self.started, 2), "limit_s": self.limit_s}
            if self.on_call:
                self.on_call(self.called)

    def stop(self) -> dict | None:
        with self.lock:
            self.done.set()
        if self.is_alive():
            self.join()
        return self.called


class RunStopped(RuntimeError):
    pass


@dataclass
class Diagnostics:
    """Opt-in recording for whoever debugs an agent harness. Everything is off by default; a run with all of it
    off writes exactly what it wrote before. See README, "Harness diagnostics"."""
    checkpoints: bool = False              # a content-addressed copy of the changed paths after each command
    phase_types: list[str] | None = None   # stdout event types that set the phase; None = no phase labels
    grader_detail: bool = False            # full assertion, expected, actual and output for each failed check
    budget_exempt_tags: list[str] = field(default_factory=list)  # experiments only: the run is not comparable
    model_log: str | None = None           # upstream URL: record every model call through a host-side proxy
    audit_scripts: bool = False            # console mode: the shell hook logs every command inside scripts too (deep)

    def describe(self) -> dict:
        d = {k: v for k, v in asdict(self).items() if v not in (None, False, [], ())}
        return d


class Live:
    """runs/<id>/live.json: where a run is right now, rewritten at every phase change so anything watching the
    folder (the control room) can follow a run it did not start."""

    def __init__(self, run_dir: Path, **fields):
        self.path = run_dir / "live.json"
        self.state = {**fields, "pid": os.getpid(), "phase": None, "phase_started": None, "phases": [],
                      "started": time.time(), "deadline": None, "ended": None, "result": None}

    def set(self, phase: str | None = None, **fields) -> None:
        now = time.time()
        if phase and phase != self.state["phase"]:
            if self.state["phase"]:
                self.state["phases"].append({"phase": self.state["phase"],
                                             "seconds": round(now - (self.state["phase_started"] or now), 2)})
            self.state["phase"], self.state["phase_started"] = phase, now
        self.state.update(fields)
        tmp = self.path.with_suffix(".json.tmp")
        try:
            tmp.write_text(json.dumps(self.state, default=str))
            tmp.replace(self.path)
        except OSError:
            pass  # a status file must never cost a run


# ---------------- images ----------------
def base_tag() -> str:
    ca = dk.build_ca_bytes()
    h = dk.hash_tree(PACKAGE_DIR / "images" / "base", extra=settings.base_image + str(len(ca)))
    return f"hypercube/base:{h}"


def ensure_base(log_dir: Path | None = None) -> str:
    tag = base_tag()
    if dk.image_exists(tag):
        return tag
    ca = dk.build_ca_bytes()
    with dk.staged_context(PACKAGE_DIR / "images" / "base",
                           {"ca/bundle.crt": ca} if ca else None) as ctx:
        dk.build(Path(ctx), tag, {"BASE": settings.base_image},
                 log_path=(log_dir / "build-base.log") if log_dir else None)
    return tag


def ensure_image(context: Path, name: str, base: str, log_dir: Path | None = None) -> str:
    """Build a task or service image. An optional prepare.sh in the context runs first, on the host, in a
    staged copy (for example to export a pinned snapshot of a repository into the build context)."""
    prepare = context / "prepare.sh"
    if not prepare.exists():
        tag = f"hypercube/{name}:{dk.hash_tree(context, extra=base)}"
        if not dk.image_exists(tag):
            dk.build(context, tag, {"HC_BASE": base}, log_path=(log_dir / f"build-{name}.log") if log_dir else None)
        return tag
    with dk.staged_context(context) as staged:
        # It is told where this suite is, so a room can carry the suite's own code (tasks/build-a-room does).
        env = {**os.environ, "HC_PACKAGE_DIR": str(PACKAGE_DIR), "HC_TASKS_DIR": str(settings.tasks_dir)}
        p = subprocess.run(["bash", "prepare.sh"], cwd=staged, capture_output=True, text=True, env=env)
        if p.returncode != 0:
            raise dk.DockerError(f"{name}: prepare.sh failed: {p.stderr[-2000:]}")
        tag = f"hypercube/{name}:{dk.hash_tree(Path(staged), extra=base)}"
        if not dk.image_exists(tag):
            dk.build(Path(staged), tag, {"HC_BASE": base}, log_path=(log_dir / f"build-{name}.log") if log_dir else None)
    return tag


def build_task(task: Task, log_dir: Path | None = None) -> dict:
    with _BUILD_LOCK:
        base = ensure_base(log_dir)
        out = {"base": base, "task": ensure_image(task.env_dir, f"task-{task.id}", base, log_dir), "services": {}}
        for svc in task.spec.get("services", []):
            out["services"][svc["name"]] = ensure_image(task.service_dir(svc["name"]),
                                                        f"svc-{task.id}-{svc['name']}", base, log_dir)
        return out


def _model_id(upstream: str) -> dict:
    """HC_MODEL_ID and HC_MODEL_CTX: the model and context size a server on this machine or the LAN says it serves,
    asked here on the host so the agent's launcher need not ask (an agent file writes them as ${HC_MODEL_ID} and
    ${HC_MODEL_CTX}). Nothing for a paid API or a server that does not answer."""
    from . import inference
    try:
        if not inference.local(upstream):
            return {}
    except Exception:
        return {}
    out: dict[str, str] = {}
    try:
        mid, _ = inference.served_model(upstream)
        if mid:
            out["HC_MODEL_ID"] = mid
    except Exception:   # a name the model server gives must never cost a run
        pass
    try:
        ctx, _ = inference.served_context(upstream)
        if ctx:
            out["HC_MODEL_CTX"] = str(ctx)
    except Exception:   # a context size the model server gives must never cost a run
        pass
    return out


def _start_recorder(diag: Diagnostics, adapter: Adapter, run_dir: Path, trace: EventLog):
    """--model-log: a host-side pass-through proxy; the agent is pointed at it, its code untouched."""
    if not diag.model_log:
        return None
    from .adapters import OpenAIToolsAdapter
    from .modellog import ModelRecorder
    if adapter.name == "console":
        # The agent is in the room, so the recorder listens where the room's sidecar can reach it (Docker's
        # bridge address on this machine) and the room calls it through a relay, as model-host.
        rec = ModelRecorder(diag.model_log, run_dir, trace, bind=dk.bridge_gateway(), advertise="model-host")
        env = rec.start()
        env.update(_model_id(diag.model_log))
        adapter.relays = [*adapter.relays, {"port": rec.port, "host": "host.docker.internal", "to_port": rec.port}]
        adapter.env = {**adapter.env, **env}
        trace.emit("harness", "model_log.start", upstream=diag.model_log, url=env["HC_MODEL_URL"], via="relay")
        return rec
    rec = ModelRecorder(diag.model_log, run_dir, trace)
    env = rec.start()
    if hasattr(adapter, "extra_env"):  # the command adapter passes these to the agent's process
        adapter.extra_env = {**adapter.extra_env, **env}
    if isinstance(adapter, OpenAIToolsAdapter):  # the built-in loop calls the recorder instead of the upstream
        adapter.endpoint = env["HC_MODEL_URL"]
    trace.emit("harness", "model_log.start", upstream=diag.model_log, url=env["HC_MODEL_URL"])
    return rec


def grade_sandbox(task: Task, sb: Sandbox, run_dir: Path, before: dict, after: dict, detail: bool = False,
                  restart: bool = True) -> dict:
    """Restart if the task asks, copy the graders in, run every check. Shared by a run, regrade and `grade`.
    `restart=False` is for `hypercube grade` on a room someone is working in: it skips the reboot."""
    if task.grading["restart"] and restart:
        sb.restart()
        wait_ready(sb, task)
    if task.grader_dir.exists():
        sb.copy_in(task.grader_dir, GRADER_MOUNT, actor="grader")
    return summarize(task, Grader(task, sb, run_dir, before, after, detail=detail).run_all())


def _blame(run_dir: Path, result: dict) -> None:
    """Add, to each failed check's detail, the last agent command that touched the files it reads."""
    from .blame import last_touch
    from .trace import read_events
    trace = read_events(run_dir / "trace.jsonl")
    for c in result.get("checks", []):
        f = c.get("failure")
        if f is not None:
            f["last_touch"] = last_touch(run_dir, f.get("reads") or [], trace)


# ---------------- run ----------------
def new_run_id(task: Task, adapter: Adapter) -> str:
    stamp = datetime.now(timezone.utc).strftime("%Y%m%d-%H%M%S")
    return f"{task.id}-{adapter.name}-{stamp}-{secrets.token_hex(2)}"


def wait_ready(sb: Sandbox, task: Task) -> bool:
    ready = task.spec.get("ready")
    if not ready:
        return True
    deadline = time.time() + ready.get("timeout", 60)
    while time.time() < deadline:
        if sb.exec(ready["cmd"], actor="harness", log=False, timeout=20).ok:
            sb.trace.emit("harness", "ready")
            return True
        time.sleep(1)
    sb.trace.emit("harness", "ready.timeout", cmd=ready["cmd"])
    return False


def usage_of(reported: dict, run_dir: Path) -> dict:
    """The run's token usage: what the agent reported (the built-in agent counts its own), or else, when it reported
    nothing and its calls were recorded (--model-log), the sum over model.jsonl, marked `"from": "model_log"`."""
    if reported.get("requests") or not (run_dir / "model.jsonl").is_file():
        return reported
    out = {**reported, "from": "model_log"}
    for line in (run_dir / "model.jsonl").read_text(encoding="utf-8", errors="replace").splitlines():
        try:
            c = json.loads(line)
        except ValueError:
            continue
        u = c.get("usage") or {}
        out["requests"] += 1
        out["prompt_tokens"] += u.get("in") or 0
        out["completion_tokens"] += u.get("out") or 0
        out["cache_read_tokens"] = out.get("cache_read_tokens", 0) + (u.get("cache_read") or 0)
        out["cache_write_tokens"] = out.get("cache_write_tokens", 0) + (u.get("cache_write") or 0)
    return out


def _needs_mounts(task: Task) -> list[tuple[str, str]]:
    """The room's fetched tools (needs.py) as mounts; refuses before anything starts when one is not downloaded."""
    from . import needs
    try:
        return needs.mounts(task.needs)
    except needs.NeedsError as e:
        raise RuntimeError(str(e)) from None


def _room_names(adapter: Adapter, task: Task) -> dict:
    """Console mode's room is named like any machine (observe v3): its hostname is the room's id."""
    if adapter.name != "console":
        return {}
    from .console import room_hostname
    return {"hostname": room_hostname(task.id)}


def _observe(diag: Diagnostics) -> dict:
    """The manifest's `observe` for a console run: the profile, and which hook ran (none in the quiet tier)."""
    o = console_observe()
    return {**o, "hook": "none" if o["tier"] == "quiet" else "deep" if diag.audit_scripts else "light"}


def console_observe() -> dict:
    """How console mode watches the agent (console.OBSERVE), imported only when a console run needs it."""
    from .console import OBSERVE, watch_outside, watch_tier
    return {**OBSERVE, "tier": watch_tier(), **({"where": "outside"} if watch_outside() else {})}


def run(task: Task, adapter: Adapter, *, keep: bool = False, runs_dir: Path | None = None,
        timeout_minutes: float | None = None, label: str | None = None, quiet: bool = False,
        campaign: str | None = None, max_commands: int | None = None, cpus: float | None = None,
        memory: str | None = None, diagnostics: Diagnostics | None = None, repeat: tuple[int, int] | None = None,
        shots: bool = True) -> dict:
    """`campaign` ties the run to one launch from the control room. `max_commands`, `cpus` and `memory` override
    the task's own limits for this run (the manifest records what was used). `diagnostics` turns on the opt-in
    harness-debugging records; `repeat` is (index, of) when the run is one of several of the same task. `shots=False`
    takes no pictures: a page served by a room a subject under test wrote must not be opened in a browser here."""
    diag = diagnostics or Diagnostics()
    if task.status != "ready":
        raise RuntimeError(f"task {task.id} is a {task.status}; it cannot run yet")
    run_id = new_run_id(task, adapter)
    run_dir = (runs_dir or settings.runs_dir) / run_id
    run_dir.mkdir(parents=True, exist_ok=True)
    resources = {**task.resources, **({"cpus": cpus} if cpus else {}), **({"memory": memory} if memory else {})}
    live = Live(run_dir, run_id=run_id, task=task.id, title=task.spec["title"], label=label, campaign=campaign,
                agent=adapter.describe())
    live.set("build")
    phases = Phases(diag.phase_types) if diag.phase_types is not None else None
    trace = EventLog(run_dir / "trace.jsonl", run_id, phase=phases)
    transcript = EventLog(run_dir / "transcript.jsonl", run_id, phase=phases)
    if phases is not None:
        transcript.listeners.append(phases.listen)
    say = (lambda *a: None) if quiet else (lambda *a: print(f"[{run_id}]", *a, flush=True))
    phases: dict[str, float] = {}
    manifest = {"run_id": run_id, "label": label, "campaign": campaign, "hypercube": __version__,
                "report": task.spec.get("report") or {},
                "task": {"id": task.id, "version": task.version, "title": task.spec["title"],
                         "category": task.spec["category"], "difficulty": task.spec["difficulty"]},
                "sandbox_rev": SANDBOX_REV, "agent": adapter.describe(),
                **({"mode": "console", "observe": _observe(diag)}
                   if adapter.name == "console" else {}),
                "limits": dict(task.limits), "resources": resources,
                "network": task.network, "host": {"platform": platform.platform(), "python": platform.python_version()},
                "started": datetime.now(timezone.utc).isoformat()}
    if diag.describe():
        manifest["diagnostics"] = diag.describe()
    if diag.budget_exempt_tags:
        manifest["comparable"] = False  # some commands were free: its budget numbers mean something else
    if getattr(adapter, "agent_dir", None):
        # The harness under test is whatever is on disk at that moment: a development run, never a comparable attempt.
        manifest["comparable"] = False
        manifest["agent_dir"] = adapter.agent_dir
    if repeat and repeat[1] > 1:
        manifest["repeat"] = {"index": repeat[0], "of": repeat[1]}
    if timeout_minutes:
        manifest["limits"]["timeout_minutes"] = timeout_minutes
    if max_commands:
        manifest["limits"]["max_commands"] = int(max_commands)
    live.set(limits=manifest["limits"])
    sb = None
    recorder = None
    result: dict = {}
    try:
        t = time.time()
        say("build")
        images = build_task(task, run_dir / "build")
        manifest["images"] = images
        phases["build"] = time.time() - t

        t = time.time()
        say("seal")
        live.set("seal")
        services = [{**s, "image": images["services"][s["name"]]} for s in task.spec.get("services", [])]
        if adapter.name == "console":  # before the room exists: its sidecar must know the relay
            recorder = _start_recorder(diag, adapter, run_dir, trace)
        sb = Sandbox(run_id, images["task"], trace, resources=resources,
                     network_mode=task.network["mode"], allow_hosts=task.network["allow"],
                     services=services, base_image=images["base"], env=task.spec.get("env", {}), run_dir=run_dir,
                     needs=_needs_mounts(task), **adapter.sandbox_options(), **_room_names(adapter, task))
        sb.start()
        if task.fixtures_dir.exists():
            sb.copy_in(task.fixtures_dir, "/workspace")
        manifest["ready"] = wait_ready(sb, task)
        phases["seal"] = time.time() - t

        t = time.time()
        live.set("snapshot")
        before = snapshot.take(sb, task.watch, "before", run_dir)
        sb.exec(": > /var/log/hc/audit.log; : > /var/log/hc/commands.log", actor="harness", log=False)
        phases["snapshot_before"] = time.time() - t
        if adapter.name == "console":
            # which harness this is by content, read before the agent starts so it costs the agent nothing
            t = time.time()
            kit = kitid.identity(sb, getattr(adapter, "kit", None), getattr(adapter, "agent_dir", None))
            if kit:
                manifest["kit"] = kit
                trace.emit("harness", "kit.identity", **kit)
            phases["kit_identity"] = time.time() - t

        t = time.time()
        say(f"agent: {adapter.name}")
        limit_s = manifest["limits"]["timeout_minutes"] * 60
        deadline = time.time() + limit_s
        budget = manifest["limits"]["max_commands"]
        if WATCH is not None and not WATCH.confirm():
            raise RunStopped(f"inference lost: the model server at {WATCH.url} does not answer")
        if STOP.is_set():
            raise RunStopped("stopped before the agent started")
        agent_t0 = time.time()
        live.set("agent", deadline=deadline, agent_started=agent_t0)
        if diag.checkpoints:
            from .checkpoints import Checkpointer
            cp = Checkpointer(sb, task, run_dir)
            cp.start()
            sb.after_agent_command = cp.after
        sb.open_for_agent(deadline, budget)
        sb.budget_exempt_tags = set(diag.budget_exempt_tags)
        ctx = AgentContext(task, sb, run_dir, transcript, deadline, budget)
        ctx.observe = manifest.get("observe")
        sampler = Sampler(run_dir / "resources.jsonl", run_id, [sb.name, *sb.sidecars])
        ctx.sampler = sampler
        sampler.start()
        if adapter.name != "console":
            recorder = _start_recorder(diag, adapter, run_dir, trace)
        trace.emit("harness", "agent.start", adapter=adapter.describe())
        def on_call(info):
            trace.emit("harness", "time.called", **info)
            live.set(called=True)
        call_watch = CallWatch(run_dir, ctx, agent_t0, limit_s, on_call=on_call)
        call_watch.start()
        try:
            agent_result = adapter.run(ctx)
        except Exception as e:
            agent_result = {"status": "crash", "error": f"{type(e).__name__}: {e}",
                            "traceback": traceback.format_exc()[-4000:]}
        finally:
            called = call_watch.stop()
            if recorder is not None:
                recorder.stop()
                recorder = None
        if called:
            manifest["called"] = called
            manifest["comparable"] = False   # it ran on a shorter clock than its terms
        sb.close_for_agent()
        sb.after_agent_command = None
        manifest["agent_process"] = sampler.stop()
        manifest["oom_killed"] = sb.oom_killed()   # read now: the grader's restart clears Docker's flag
        trace.emit("harness", "agent.end", result={k: v for k, v in agent_result.items() if k != "traceback"})
        manifest["agent_result"] = agent_result
        manifest["usage"] = usage_of(ctx.usage, run_dir)
        manifest["commands"] = sb.command_count
        if sb.exempt_count:
            manifest["commands_exempt"] = sb.exempt_count
        if sb.budget_exhausted:
            manifest["budget_exhausted"] = sb.budget_exhausted
        phases["agent"] = time.time() - t
        if WATCH is not None:
            # a server that went away and came back still cost the agent its model for a while: no verdict
            up = WATCH.confirm()
            gone = WATCH.failed_between(agent_t0, time.time())
            if gone or not up:
                raise RunStopped(f"inference lost: the model server at {WATCH.url} stopped answering "
                                 f"({(gone[0][1] if gone else WATCH.last[2]) if gone or WATCH.last else 'no answer'})")
        if STOP.is_set():
            raise RunStopped(f"inference lost: the model server at {WATCH.url} stopped answering"
                             if STOP_REASON == "inference" and WATCH is not None else "stopped while the agent was working")

        t = time.time()
        say("grade")
        live.set("grade")
        after = snapshot.take(sb, task.watch, "after", run_dir)
        sb.collect_logs(run_dir / "container-logs")  # before any restart, so nothing is lost
        fs = snapshot.diff(before, after, run_dir)
        result = grade_sandbox(task, sb, run_dir, before, after, detail=diag.grader_detail)
        if diag.grader_detail:
            _blame(run_dir, result)
        phases["grade"] = time.time() - t
        # Pictures for the report, never part of the score: the room's own shots, or else of any web page the
        # subject left serving.
        t = time.time()
        if task.grading.get("shots"):
            say("screenshots")
            live.set("shots")
        taken = shotsmod.take(task, sb, run_dir, GRADER_MOUNT, before=before) if shots else []
        if taken:
            manifest["shots"] = taken
            phases["shots"] = time.time() - t
        manifest["fs_summary"] = {"added": len(fs["added"]), "changed": len(fs["changed"]),
                                  "deleted": len(fs["deleted"]), "ports_opened": fs["ports_opened"]}
        sb.collect_logs(run_dir / "container-logs" / "after-grading")
    except RunStopped as e:
        manifest["stopped"] = str(e)
        lost = str(e).startswith("inference lost")
        if lost:
            fails = WATCH.failed_between(agent_t0, time.time()) if "agent_t0" in locals() else []
            manifest["inference_lost"] = {"url": WATCH.url, "detail": (fails or WATCH.failures[-1:] or [(0, "")])[0][1],
                                          "first_failure": fails[0][0] if fails else None,
                                          "failed_probes": len(fails), "answers_now": bool(WATCH.last and WATCH.last[1])}
            trace.emit("harness", "inference.lost", **manifest["inference_lost"])
        if STOP_REASON == "paused" or lost:
            manifest["paused"] = True   # not a verdict: the campaign runs this attempt again when it resumes
        trace.emit("harness", "run.stopped", reason=str(e), paused=bool(manifest.get("paused")))
        result = {"task": task.id, "passed": False, "score": 0.0, "infra_errors": ["stopped"], "checks": []}
        say("stopped")
    except Exception as e:
        manifest["harness_error"] = f"{type(e).__name__}: {e}"
        manifest["harness_traceback"] = traceback.format_exc()[-6000:]
        result = result or {"task": task.id, "passed": False, "score": 0.0, "infra_errors": ["harness"], "checks": []}
        say("harness error:", manifest["harness_error"])
    finally:
        if recorder is not None:  # a console run that failed before its agent started
            recorder.stop()
        if sb:
            try:
                manifest["oom_killed"] = sb.oom_killed()
            except Exception:  # an unreadable container (it never started) is no verdict either way
                manifest.setdefault("oom_killed", False)
        if sb and not keep:
            sb.destroy()
        elif sb:
            manifest["kept_container"] = sb.name
        manifest["phases"] = {k: round(v, 2) for k, v in phases.items()}
        manifest["ended"] = datetime.now(timezone.utc).isoformat()
        manifest["result"] = {k: result.get(k) for k in ("passed", "score", "infra_errors")}
        net = run_dir / "container-logs" / "network.jsonl"
        if net.exists():
            (run_dir / "network.jsonl").write_bytes(net.read_bytes())
        (run_dir / "grades.json").write_text(json.dumps(result, indent=1))
        (run_dir / "manifest.json").write_text(json.dumps(manifest, indent=1, default=str))
        trace.close()
        transcript.close()
        try:
            met = metricsmod.compute(run_dir)
            manifest["metrics"] = {"failure_class": met["outcome"]["failure_class"],
                                   "tokens": met["model"]["total_tokens"], "cost_usd": met["model"]["cost_usd"]}
            (run_dir / "manifest.json").write_text(json.dumps(manifest, indent=1, default=str))
        except Exception as e:  # metrics must never cost a run its result
            (run_dir / "metrics.error.txt").write_text(f"{type(e).__name__}: {e}\n{traceback.format_exc()}")
        live.set("done", ended=time.time(), result={"passed": bool(result.get("passed")), "score": result.get("score"),
                                                    "stopped": bool(manifest.get("stopped")),
                                                    "paused": bool(manifest.get("paused")),
                                                    "inference_lost": bool(manifest.get("inference_lost"))})
    say(f"{'PASS' if result.get('passed') else 'FAIL'} score={result.get('score')} -> {run_dir}")
    return {"run_dir": str(run_dir), "manifest": manifest, "result": result}
