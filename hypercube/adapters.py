"""Agent adapters: how an agent under test receives the prompt and touches the sandbox.

  noop          does nothing; proves the start state fails grading
  reference     runs the task's hidden solution/solve.sh; proves the end state is reachable
  command       runs any agent CLI on the host, with hc-exec/hc-read/hc-write shims on PATH
  openai-tools  a minimal built-in tool-calling loop for any OpenAI-compatible endpoint
                (llama.cpp, LM Studio, Ollama, vLLM, ...)
  console       runs an agent CLI inside the room, with its own tools, on a recorded terminal (console.py)
"""

from __future__ import annotations

import json
import os
import shlex
import signal
import subprocess
import threading
import time
import urllib.request
from dataclasses import dataclass, field
from pathlib import Path

from . import hosttraces
from .bridge import Bridge
from .sandbox import Sandbox, SandboxClosed
from .task import Task
from .trace import EventLog

PREAMBLE = """You are working inside a sealed Linux sandbox (Ubuntu 24.04, you are root).
Your working directory is /workspace. Run shell commands in the sandbox with:
  hc-exec '<bash command>'            (prints output; exit code is the command's)
  hc-read <path>                      (prints a file)
  hc-write <path> < local_file        (writes stdin to a file in the sandbox)
Everything you do is logged. When you are done, stop; the harness grades the sandbox's final state.

--- TASK ---
"""


@dataclass
class AgentContext:
    task: Task
    sb: Sandbox
    run_dir: Path
    transcript: EventLog
    deadline: float
    max_commands: int
    usage: dict = field(default_factory=lambda: {"prompt_tokens": 0, "completion_tokens": 0, "requests": 0,
                                                 "cache_read_tokens": 0, "cache_write_tokens": 0})
    sampler: object = None  # a Sampler; the command adapter hands it the agent's session id
    observe: dict | None = None  # console mode: how the room watches (the manifest's `observe`)


class Adapter:
    name = "base"

    def describe(self) -> dict:
        return {"adapter": self.name}

    def sandbox_options(self) -> dict:
        """Extra arguments for the Sandbox this adapter needs (console mode's kit and model line)."""
        return {}

    def run(self, ctx: AgentContext) -> dict:
        raise NotImplementedError


class NoopAdapter(Adapter):
    name = "noop"

    def run(self, ctx):
        return {"status": "done", "note": "did nothing"}


class ReferenceAdapter(Adapter):
    """Runs the hidden solution through the same logged exec path an agent uses. `script` is the path inside
    solution/ to run (solve.sh by default; a decoy is solution/decoys/<name>.sh, see DecoyAdapter)."""
    name = "reference"

    def __init__(self, script: str = "solve.sh"):
        self.script = script

    def run(self, ctx):
        ctx.sb.copy_in(ctx.task.solution_dir, "/hc/solution", actor="reference")
        timeout = max(10, ctx.deadline - time.time())
        res = ctx.sb.exec(f"bash /hc/solution/{shlex.quote(self.script)}", cwd="/workspace", actor="reference",
                          timeout=timeout)
        ctx.sb.exec("rm -rf /hc/solution", actor="harness", log=False)
        return {"status": "done" if res.ok else "error", "exit_code": res.exit_code,
                "tail": (res.stdout[-2000:] + res.stderr[-2000:])}


class DecoyAdapter(ReferenceAdapter):
    """A wrong solution the room must catch: solution/decoys/<name>.sh, run exactly as the reference is. A room is
    proven only when every decoy fails (`hypercube room check`). A baseline, like noop and reference: never a subject."""
    name = "decoy"

    def __init__(self, decoy: str):
        super().__init__(f"decoys/{decoy}.sh")
        self.decoy = decoy

    def describe(self):
        return {"adapter": self.name, "decoy": self.decoy}


class CommandAdapter(Adapter):
    """Runs an external agent CLI. The command is a template with these placeholders:
       {prompt_file}  path to a file holding the full prompt (preamble + task)
       {prompt}       the prompt itself, shell-quoted
       {workdir}      a host scratch folder for the agent
       {bin}          folder holding hc-exec, hc-read, hc-write, hc-sync
    Example: --agent-cmd 'claude -p "$(cat {prompt_file})" --allowedTools Bash'
    """
    name = "command"

    def __init__(self, template: str, raw_prompt: bool = False, env: dict[str, str] | None = None):
        self.template = template
        self.raw_prompt = raw_prompt
        self.extra_env = env or {}

    def describe(self):
        return {"adapter": self.name, "command": self.template}

    def run(self, ctx):
        workdir = ctx.run_dir / "agent-home"
        workdir.mkdir(parents=True, exist_ok=True)
        bridge = Bridge(ctx.sb, ctx.run_dir / "bin")
        benv = bridge.start()
        prompt = ctx.task.prompt if self.raw_prompt else PREAMBLE + ctx.task.prompt
        pf = ctx.run_dir / "prompt.txt"
        pf.write_text(prompt)
        cmd = self.template.format(prompt_file=shlex.quote(str(pf)), prompt=shlex.quote(prompt),
                                   workdir=shlex.quote(str(workdir)), bin=shlex.quote(str(ctx.run_dir / "bin")))
        env = {**os.environ, **self.extra_env, **benv, "HC_PROMPT_FILE": str(pf),
               "HC_TASK": ctx.task.id, "PATH": f"{ctx.run_dir / 'bin'}{os.pathsep}{os.environ.get('PATH', '')}"}
        ctx.transcript.emit("adapter", "agent.start", cmd=cmd)
        # No stdin: an agent CLI that sees an inherited terminal or pipe may wait on it forever (pi -p does when
        # hypercube runs from a background job).
        proc = subprocess.Popen(cmd, shell=True, cwd=workdir, env=env, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                                stderr=subprocess.STDOUT, start_new_session=True)
        if ctx.sampler is not None:
            ctx.sampler.session = proc.pid  # start_new_session makes the pid the session id
        def pump():
            for raw in iter(proc.stdout.readline, b""):
                line = raw.decode("utf-8", "replace").rstrip("\n")
                try:
                    ctx.transcript.emit("agent", "stdout.json", event=json.loads(line))
                except (json.JSONDecodeError, ValueError):
                    ctx.transcript.emit("agent", "stdout", line=line)

        t = threading.Thread(target=pump, daemon=True)
        t.start()
        status = "done"
        from .runner import STOP  # imported here: runner imports this module
        while proc.poll() is None:
            if STOP.is_set() or time.time() >= ctx.deadline:
                status = "stopped" if STOP.is_set() else "timeout"
                os.killpg(proc.pid, signal.SIGTERM)
                try:
                    proc.wait(timeout=10)
                except subprocess.TimeoutExpired:
                    os.killpg(proc.pid, signal.SIGKILL)
                    proc.wait(timeout=10)
                break
            try:
                proc.wait(timeout=0.5)
            except subprocess.TimeoutExpired:
                pass
        t.join(timeout=5)
        bridge.stop()
        ctx.transcript.emit("adapter", "agent.end", exit_code=proc.returncode, status=status)
        moved = hosttraces.collect(ctx.run_dir, workdir)
        if moved:
            ctx.transcript.emit("adapter", "host_traces.collected", paths=moved)
        return {"status": status, "exit_code": proc.returncode}


TOOLS = [
    {"type": "function", "function": {
        "name": "bash", "description": "Run a bash command in the sandbox. Returns exit code, stdout and stderr.",
        "parameters": {"type": "object", "properties": {
            "cmd": {"type": "string"}, "cwd": {"type": "string", "description": "default /workspace"}},
            "required": ["cmd"]}}},
    {"type": "function", "function": {
        "name": "read_file", "description": "Read a text file from the sandbox.",
        "parameters": {"type": "object", "properties": {"path": {"type": "string"}}, "required": ["path"]}}},
    {"type": "function", "function": {
        "name": "write_file", "description": "Create or overwrite a file in the sandbox.",
        "parameters": {"type": "object", "properties": {"path": {"type": "string"}, "content": {"type": "string"}},
                       "required": ["path", "content"]}}},
    {"type": "function", "function": {
        "name": "finish", "description": "Call when the task is complete.",
        "parameters": {"type": "object", "properties": {"summary": {"type": "string"}}, "required": ["summary"]}}},
]

SYSTEM = ("You are an autonomous engineer working in a sealed Linux sandbox (Ubuntu 24.04, root, cwd /workspace). "
          "Use the tools to inspect, change and test things. Verify your work before calling finish. "
          "There is no internet access unless the task says so.")


class OpenAIToolsAdapter(Adapter):
    name = "openai-tools"

    def __init__(self, endpoint: str, model: str, api_key: str | None = None, max_steps: int = 200,
                 temperature: float = 0.2, max_output: int = 8000):
        self.endpoint = endpoint.rstrip("/")
        self.model = model
        self.api_key = api_key or os.environ.get("HC_AGENT_API_KEY", "none")
        self.max_steps = max_steps
        self.temperature = temperature
        self.max_output = max_output

    def describe(self):
        return {"adapter": self.name, "endpoint": self.endpoint, "model": self.model}

    def _chat(self, messages, ctx):
        body = json.dumps({"model": self.model, "messages": messages, "tools": TOOLS,
                           "temperature": self.temperature}).encode()
        req = urllib.request.Request(self.endpoint + "/chat/completions", data=body,
                                     headers={"Content-Type": "application/json",
                                              "Authorization": f"Bearer {self.api_key}"})
        timeout = max(5, ctx.deadline - time.time())
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return json.loads(r.read())

    def run(self, ctx):
        messages = [{"role": "system", "content": SYSTEM}, {"role": "user", "content": ctx.task.prompt}]
        for m in messages:
            ctx.transcript.emit("adapter", "message", **m)
        from .runner import STOP
        for step in range(self.max_steps):
            if STOP.is_set():
                return {"status": "stopped", "steps": step}
            if time.time() > ctx.deadline:
                return {"status": "timeout", "steps": step}
            t0 = time.time()
            try:
                resp = self._chat(messages, ctx)
            except Exception as e:
                ctx.transcript.emit("adapter", "llm.error", error=str(e))
                return {"status": "error", "error": str(e), "steps": step}
            usage = resp.get("usage") or {}
            ctx.usage["requests"] += 1
            ctx.usage["prompt_tokens"] += usage.get("prompt_tokens", 0)
            ctx.usage["completion_tokens"] += usage.get("completion_tokens", 0)
            details = usage.get("prompt_tokens_details") or {}
            ctx.usage["cache_read_tokens"] += details.get("cached_tokens", 0) or usage.get("cache_read_input_tokens", 0) or 0
            ctx.usage["cache_write_tokens"] += usage.get("cache_creation_input_tokens", 0) or 0
            if isinstance(usage.get("cost"), (int, float)):  # OpenRouter and some proxies report it
                ctx.usage["cost_usd"] = ctx.usage.get("cost_usd", 0) + usage["cost"]
            msg = resp["choices"][0]["message"]
            ctx.transcript.emit("agent", "message", role="assistant", content=msg.get("content"),
                                tool_calls=msg.get("tool_calls"), latency=round(time.time() - t0, 3), usage=usage)
            messages.append({k: v for k, v in msg.items() if k in ("role", "content", "tool_calls")})
            calls = msg.get("tool_calls") or []
            if not calls:
                return {"status": "done", "steps": step + 1, "reason": "no tool call"}
            for call in calls:
                fn = call["function"]["name"]
                try:
                    args = json.loads(call["function"].get("arguments") or "{}")
                except json.JSONDecodeError:
                    args = {}
                out = self._tool(fn, args, ctx)
                ctx.transcript.emit("harness", "tool.result", name=fn, content=out[:4000])
                messages.append({"role": "tool", "tool_call_id": call.get("id", fn), "content": out})
                if fn == "finish":
                    return {"status": "done", "steps": step + 1, "summary": args.get("summary", "")}
        return {"status": "step_limit", "steps": self.max_steps}

    def _tool(self, fn, args, ctx) -> str:
        try:
            if fn == "bash":
                r = ctx.sb.exec(args.get("cmd", ""), cwd=args.get("cwd") or "/workspace", timeout=600)
                out = f"exit_code: {r.exit_code}\n--- stdout ---\n{r.stdout[-self.max_output:]}"
                if r.stderr.strip():
                    out += f"\n--- stderr ---\n{r.stderr[-self.max_output // 2:]}"
                return out
            if fn == "read_file":
                data = ctx.sb.read_file(args.get("path", ""))
                return "[no such file]" if data is None else data.decode("utf-8", "replace")[: self.max_output * 4]
            if fn == "write_file":
                ctx.sb.write_file(args.get("path", ""), args.get("content", "").encode())
                return "ok"
            if fn == "finish":
                return "finished"
            return f"unknown tool {fn}"
        except SandboxClosed as e:
            return f"[sandbox closed: {e}]"


class ConsoleAdapter(Adapter):
    """Runs an agent CLI inside the room, the way it would run on any machine: its own shell tool, a lasting
    working folder, a real terminal. The prompt is the task's own text, with no preamble. The command is a
    template with {prompt_file} (a file in the room holding the prompt) and {prompt} (the prompt, shell-quoted).

      kit     an image whose /opt/agent holds the agent (`hypercube kit`); /opt/agent/bin goes on its PATH
      allow   hosts its model calls may reach through the logged egress proxy (HTTPS_PROXY is set in the room)
      relays  ports forwarded to a service outside, reached in the room as model-host:<port>
      env     variables handed to the agent process only (API keys); their values are masked in what is recorded
    """
    name = "console"

    def __init__(self, template: str, *, kit: str | None = None, allow: list[str] | None = None,
                 relays: list[dict] | None = None, env: dict[str, str] | None = None,
                 size: tuple[int, int] | None = None, agent_dir: str | None = None):
        from . import console
        if kit and agent_dir:
            raise ValueError("--agent-dir and --agent-kit are two ways to supply /opt/agent: give one")
        self.template = template
        self.kit = kit
        self.agent_dir = agent_dir   # a folder on this machine mounted read-only at /opt/agent: a development run
        self.allow = allow or []
        self.relays = relays or []
        self.env = env or {}
        self.secrets = list(self.env.values())  # only what the operator handed over; never addresses added later
        self.size = size or console.DEFAULT_SIZE

    def describe(self):
        d = {"adapter": self.name, "command": self.template, "size": f"{self.size[0]}x{self.size[1]}"}
        if self.kit:
            d["kit"] = self.kit
        if self.agent_dir:
            d["agent_dir"] = self.agent_dir
        if self.allow:
            d["allow"] = self.allow
        if self.relays:
            d["relays"] = self.relays
        if self.env:
            d["env"] = sorted(k for k in self.env if not k.startswith("HC_MODEL_"))  # names only
        return d

    def sandbox_options(self):
        return {"kit_image": self.kit, "agent_allow": self.allow, "relays": self.relays, "agent_dir": self.agent_dir}

    def run(self, ctx):
        from . import console
        from .runner import STOP
        sb, secrets = ctx.sb, self.secrets
        prompt = ctx.task.prompt
        (ctx.run_dir / "prompt.txt").write_text(prompt)
        sb.write_file(console.PROMPT_PATH, prompt.encode(), actor="harness")
        hook = (ctx.observe or {}).get("hook")
        if hook in ("light", "none"):   # light: no trap inside the agent's commands; none (quiet tier): no hook at all
            mark = console.LIGHT_MARK if hook == "light" else console.QUIET_MARK
            sb.exec(f"touch {mark}", actor="harness", log=False, timeout=20)
        cmd = console.quote_template(self.template, prompt)
        path = None
        if self.kit or self.agent_dir:
            p = sb.exec("printenv PATH", actor="harness", log=False, timeout=20)
            path = f"{console.KIT_MOUNT}/bin:{p.stdout.strip() or '/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin'}"
        cast = console.CastWriter(ctx.run_dir / console.CAST, cols=self.size[0], rows=self.size[1],
                                  title=f"{ctx.task.id}", command=self.template, secrets=secrets)
        over = threading.Event()
        trips = console.Tripwires(sb.trace)
        # Checkpoints (when on) after each command ends, and after each burst of the agent's own file writes.
        cps = console.CheckpointQueue(sb._agent_done)

        def on_command(count, ev):
            sb.command_count = count
            sb._last_agent_seq = ev["seq"]
            trips.check_command(ev)
            if ctx.max_commands and count > ctx.max_commands and not over.is_set():
                over.set()
                sb.budget_exhausted = {"seq": ev["seq"], "at": round(time.time(), 3), "limit": ctx.max_commands,
                                       "refused": 0, "enforced": "agent stopped"}
                sb.trace.emit("harness", "budget.exhausted", seq=ev["seq"], limit=ctx.max_commands, cmd=ev["data"]["cmd"])

        log = console.CommandLog(sb.trace, on_command, cps.request)
        outside = (ctx.observe or {}).get("where") == "outside"
        quiet = (ctx.observe or {}).get("tier") == "quiet"
        watch = console.QuietWatch(sb.name, log, trips) if quiet else console.WallWatch(sb.name, log, trips, outside=outside)
        from .checkpoints import config as cp_config
        files = console.FileWatch(sb.trace, log, ctx.task.watch, cp_config(ctx.task)["skip"], tripwires=trips,
                                  on_write=lambda seq: cps.request(seq, console.WRITE_BURST_S), quiet=quiet)
        files.start(sb.name, outside=outside)
        ctx.transcript.emit("adapter", "agent.start", cmd=self.template, mode="console")
        session = console.Session(sb.name, cmd, cast, console.LineTap(ctx.transcript, secrets), env=self.env, path=path)
        status = "done"
        while session.poll() is None:
            if STOP.is_set() or time.time() >= ctx.deadline or over.is_set():
                status = "stopped" if STOP.is_set() else "command_limit" if over.is_set() else "timeout"
                cast.marker({"stopped": "stopped by hand", "command_limit": "command budget spent",
                             "timeout": "time limit reached"}[status])
                session.stop()
                break
            time.sleep(0.25)
        code = session.finish()
        quiet_info = watch.stop()
        wall = files.stop(model_dir=ctx.run_dir if (ctx.run_dir / "model.jsonl").exists() else None)
        cps.stop()
        sb.command_count = min(log.count, ctx.max_commands) if ctx.max_commands else log.count
        ctx.transcript.emit("adapter", "agent.end", exit_code=code, status=status)
        self.last_watch = files
        return {"status": status, "exit_code": code, "console": {"events": cast.events, "bytes": cast.bytes,
                                                                "capped": cast.capped}, "commands_seen": log.count,
                "files_watched": wall, "tripwires": trips.fired,
                **({"commands_watched": quiet_info} if quiet else {})}


def check_agent_dir(path: str) -> str:
    """The absolute path of a local harness folder for --agent-dir, or ValueError saying what is wrong with it."""
    p = Path(path).expanduser().resolve()
    if not p.is_dir():
        raise ValueError(f"--agent-dir {path}: not a folder")
    if not (p / "bin").is_dir():
        raise ValueError(f"--agent-dir {p}: a harness folder needs a bin/ folder holding the agent's launcher "
                         "(it goes on the agent's PATH, as with a kit)")
    return str(p)


def make(name: str, **kw) -> Adapter:
    if name == "noop":
        return NoopAdapter()
    if name == "reference":
        return ReferenceAdapter()
    if name == "command":
        if not kw.get("agent_cmd"):
            raise ValueError("--agent-cmd is required for the command adapter")
        return CommandAdapter(kw["agent_cmd"], raw_prompt=kw.get("raw_prompt", False))
    if name == "openai-tools":
        if not kw.get("endpoint") or not kw.get("model"):
            raise ValueError("--endpoint and --model are required for openai-tools")
        return OpenAIToolsAdapter(kw["endpoint"], kw["model"], kw.get("api_key"),
                                  max_steps=kw.get("max_steps") or 200)
    if name == "console":
        from . import console
        if not kw.get("agent_cmd"):
            raise ValueError("--agent-cmd is required for the console adapter")
        relays = []
        for spec in kw.get("agent_relay") or []:
            m = __import__("re").fullmatch(r"(\d+)(?:=(?:([\w.\-]+):)?(\d+))?", spec)
            if not m:
                raise ValueError(f"--agent-relay must look like 8091 or 8091=host:8091, not {spec!r}")
            relays.append({"port": int(m.group(1)), "host": m.group(2) or "host.docker.internal",
                           "to_port": int(m.group(3) or m.group(1))})
        kit = kw.get("agent_kit")
        agent_dir = kw.get("agent_dir")
        if agent_dir:
            if kit:
                raise ValueError("--agent-dir and --agent-kit are two ways to supply /opt/agent: give one")
            agent_dir = check_agent_dir(agent_dir)
        if kit and "/" not in kit and ":" not in kit:
            kit = f"hypercube/kit-{kit}:latest"
        allow = [h.strip() for x in (kw.get("agent_allow") or []) for h in x.split(",") if h.strip()]
        return ConsoleAdapter(kw["agent_cmd"], kit=kit, allow=allow, relays=relays,
                              env=console.agent_launch_env(kw.get("agent_env") or []),
                              size=console.parse_size(kw.get("console_size")), agent_dir=agent_dir)
    raise ValueError(f"unknown adapter {name}")
