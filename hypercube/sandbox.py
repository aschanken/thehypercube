"""One sealed Docker sandbox per run: a private network, optional service sidecars, an optional
egress proxy, and the task container itself. Every command goes through `exec`, which logs it."""

from __future__ import annotations

import base64
import io
import json
import re
import shlex
import subprocess
import tarfile
import threading
import time
from dataclasses import dataclass
from pathlib import Path

from . import docker as dk
from .config import PACKAGE_DIR, settings
from .tags import command_tag
from .trace import EventLog, clip

BUDGET_SPENT = "command budget spent"
# hc-sync: a driver's read-only snapshot of the room (see Sandbox.snapshot). Free: it can't change anything.
SYNC_MAX_BYTES = 48 * 1024 * 1024
SYNC_PRUNE = (".git", "node_modules", "__pycache__", ".pytest_cache", ".mypy_cache", ".ruff_cache", ".venv", "venv",
              ".cache", ".npm")
SYNC_NAME_RE = re.compile(r"^[A-Za-z0-9._-]{1,64}$")
SYNC_MARK = "@@HC-TAR@@"

# What the room's limits were when a run was made; written into every manifest as `sandbox_rev` (a manifest
# without it is revision 1). Runs of different revisions are not strictly comparable on memory-heavy rooms.
#   1  memory capped, but Docker allowed as much swap again; sidecars had no cpu or pid limits
#   2  swap capped at memory for the task container and the sidecars; service sidecars and the proxy have
#      cpu, memory and pid limits
#   3  what the room holds while it is watched: an interactive bash carries the suite's PS0 and PROMPT_COMMAND
#      entries and an EXIT trap (so a typed line has its own exit code and duration); a console room runs one
#      extra process while the agent works, the file watcher (python3, about 17 MB, one inotify instance), which
#      the agent can see in ps; a checkpoint lists the files once more after copying them
SANDBOX_REV = 3

SERVICE_DEFAULTS = {"cpus": 1, "memory": "512m", "pids": 512}
PROXY_LIMITS = {"cpus": 1, "memory": "256m", "pids": 256}


def limit_args(cpus, memory, pids) -> list[str]:
    """Docker flags for one container; swap is capped at memory so the memory limit is the limit."""
    return ["--cpus", str(cpus), "--memory", str(memory), "--memory-swap", str(memory), "--pids-limit", str(pids)]


@dataclass
class ExecResult:
    exit_code: int
    stdout: str
    stderr: str
    duration: float
    timed_out: bool = False

    @property
    def ok(self) -> bool:
        return self.exit_code == 0

    def as_dict(self) -> dict:
        return {"exit_code": self.exit_code, "stdout": self.stdout, "stderr": self.stderr,
                "duration": round(self.duration, 3), "timed_out": self.timed_out}


class SandboxClosed(RuntimeError):
    pass


class Sandbox:
    def __init__(self, run_id: str, image: str, trace: EventLog, *, resources: dict,
                 network_mode: str = "offline", allow_hosts: list[str] | None = None,
                 services: list[dict] | None = None, base_image: str | None = None,
                 env: dict[str, str] | None = None, run_dir: Path | None = None,
                 kit_image: str | None = None, agent_allow: list[str] | None = None,
                 relays: list[dict] | None = None,
                 labels: dict[str, str] | None = None, agent_dir: str | None = None, hostname: str | None = None,
                 needs: list[tuple[str, str]] | None = None):
        self.run_id = run_id
        self.needs = needs or []      # (host folder, path in the room): fetched tools, read-only (needs.py)
        self.image = image
        self.trace = trace
        self.resources = resources
        self.network_mode = network_mode
        self.allow_hosts = allow_hosts or []
        self.services = services or []
        self.base_image = base_image
        self.env = env or {}
        self.run_dir = run_dir
        # Console mode (console.py): the agent lives in the room. Its kit is an image whose /opt/agent volume is
        # mounted read-only; `agent_allow` are the hosts of its model line, added to the egress allowlist; `relays`
        # ({port, host, to_port}) forward a port on the sidecar to one service outside, such as a model server
        # on the host. All three are empty for every other adapter, and then nothing here differs.
        self.kit_image = kit_image
        # A development run's harness: a folder on this machine, bind-mounted read-only at /opt/agent in place of a kit.
        self.agent_dir = agent_dir
        self.hostname = hostname or "sandbox"   # console mode: the room's id, an ordinary name (console.room_hostname)
        self.labels = labels or {}   # extra labels on the task container (a rebuilt room says what it was rebuilt from)
        self.agent_allow = agent_allow or []
        self.relays = relays or []
        self.name = f"hc-{run_id}"
        self.net = f"hc-net-{run_id}"
        self.sidecars: list[str] = []
        self.ip: str | None = None
        self._open_for_agent = False
        self._lock = threading.Lock()
        self.deadline: float | None = None
        self.command_count = 0
        self.max_commands: int | None = None
        # Commands with these tags don't count toward the budget (an experiment; such a run is not comparable).
        self.budget_exempt_tags: set[str] = set()
        self.exempt_count = 0
        self.budget_exhausted: dict | None = None  # {seq, at, refused}: when the first command was refused
        self.after_agent_command = None  # callable(seq): called after each agent command (checkpoints)
        self._last_agent_seq: int | None = None
        self._oom = False

    # ---------- lifecycle ----------
    def start(self) -> None:
        dk.docker("network", "create", "--internal", "--label", "hypercube=1", self.net, timeout=60)
        self.trace.emit("harness", "network.create", name=self.net, internal=True, mode=self.network_mode)
        for svc in self.services:
            name = f"{self.name}-{svc['name']}"
            lim = {k: svc.get(k, v) for k, v in SERVICE_DEFAULTS.items()}
            dk.docker("run", "-d", "--name", name, "--label", "hypercube=1", "--network", self.net,
                      "--network-alias", svc["name"], *limit_args(lim["cpus"], lim["memory"], lim["pids"]),
                      svc["image"], *svc.get("command", []), timeout=120)
            self.sidecars.append(name)
            self.trace.emit("harness", "service.start", name=svc["name"], image=svc["image"])
        env = dict(self.env)
        if self.network_mode == "proxy" or self.agent_allow or self.relays:
            self._start_proxy()
        if self.network_mode == "proxy" or self.agent_allow:
            env.update({"HTTP_PROXY": "http://proxy:3128", "HTTPS_PROXY": "http://proxy:3128",
                        "http_proxy": "http://proxy:3128", "https_proxy": "http://proxy:3128",
                        "NO_PROXY": ",".join(["localhost", "127.0.0.1", "proxy", "model-host",
                                              *(s["name"] for s in self.services)])})
        kit = []
        if self.kit_image:
            name = f"{self.name}-kit"
            dk.docker("create", "--name", name, "--label", "hypercube=1", self.kit_image, "true", timeout=120)
            self.sidecars.append(name)
            kit = ["--volumes-from", f"{name}:ro"]
            self.trace.emit("harness", "kit.mount", image=self.kit_image, at="/opt/agent")
        if self.agent_dir:
            kit = ["-v", f"{self.agent_dir}:/opt/agent:ro"]
            self.trace.emit("harness", "kit.mount", dir=self.agent_dir, at="/opt/agent")
        args = ["run", "-d", "--name", self.name, "--hostname", self.hostname, "--label", "hypercube=1",
                *(x for k, v in self.labels.items() for x in ("--label", f"{k}={v}")),
                "--network", self.net, "--network-alias", "sandbox",
                *limit_args(self.resources.get("cpus", 2), self.resources.get("memory", "2g"),
                            self.resources.get("pids", 1024)), *kit,
                *(x for host, at in self.needs for x in ("-v", f"{host}:{at}:ro"))]
        for k, v in env.items():
            args += ["-e", f"{k}={v}"]
        args.append(self.image)
        dk.docker(*args, timeout=120)
        self.ip = self._inspect_ip()
        self.trace.emit("harness", "container.start", name=self.name, image=self.image, ip=self.ip,
                        resources=self.resources)

    def _start_proxy(self) -> None:
        name = f"{self.name}-proxy"
        hosts = [*(self.allow_hosts if self.network_mode == "proxy" else []), *self.agent_allow]
        allow = ",".join(dict.fromkeys(hosts)) or "-"
        extra = ["--network-alias", "model-host", "--add-host", "host.docker.internal:host-gateway"] if self.relays else []
        dk.docker("run", "-d", "--name", name, "--label", "hypercube=1", "--network", self.net,
                  "--network-alias", "proxy", *limit_args(**PROXY_LIMITS), *extra, "-e", "HC_AUDIT_OFF=1", "--entrypoint", "sleep",
                  self.base_image, "infinity", timeout=120)
        dk.docker("network", "connect", "bridge", name, timeout=60)
        proxy_src = (PACKAGE_DIR / "proxy.py").read_bytes()
        self._put_bytes(name, "/hc/proxy.py", proxy_src)
        relay = [x for r in self.relays for x in ("--relay", f"{r['port']}={r['host']}:{r['to_port']}")]
        dk.docker("exec", "-d", name, "python3", "/hc/proxy.py", "--port", "3128", "--allow", allow,
                  "--log", "/var/log/hc/network.jsonl", "--run", self.run_id, *relay, timeout=30)
        self.sidecars.append(name)
        self.trace.emit("harness", "proxy.start", allow=list(dict.fromkeys(hosts)),
                        **({"agent_allow": self.agent_allow} if self.agent_allow else {}),
                        **({"relays": self.relays} if self.relays else {}))

    def _inspect_ip(self) -> str | None:
        p = dk.docker("inspect", "-f", "{{json .NetworkSettings.Networks}}", self.name, timeout=30)
        nets = json.loads(p.stdout or b"{}")
        net = nets.get(self.net) or next(iter(nets.values()), {})
        return net.get("IPAddress") or None

    def oom_killed(self) -> bool:
        """Whether the kernel's out-of-memory killer has hit the task container. Docker clears its flag when the
        container restarts (grading may restart it), so a kill seen once is remembered. Call before destroy."""
        if not self._oom:
            p = dk.docker("inspect", "-f", "{{.State.OOMKilled}}", self.name, check=False, timeout=30)
            self._oom = p.returncode == 0 and p.stdout.decode().strip() == "true"
        return self._oom

    def restart(self) -> None:
        dk.docker("restart", "-t", "5", self.name, timeout=120)
        self.ip = self._inspect_ip()
        self.trace.emit("harness", "container.restart", ip=self.ip)

    def collect_logs(self, dest: Path) -> None:
        """Copy in-container logs (audit hook, services, proxy) into the run folder."""
        dest.mkdir(parents=True, exist_ok=True)
        for container, src, name in [(self.name, "/var/log/hc/audit.log", "audit.log"),
                                     (self.name, "/var/log/hc/commands.log", "commands.log"),
                                     (self.name, "/var/log/hc/services.log", "services.log"),
                                     (f"{self.name}-proxy", "/var/log/hc/network.jsonl", "network.jsonl")]:
            if container not in (self.name, *self.sidecars):
                continue
            data = self._get_bytes(container, src)
            if data is not None:
                (dest / name).write_bytes(data)

    def destroy(self) -> None:
        # with the watchers beside the room (console.OUTSIDE_SUFFIXES), if any are left
        for c in [self.name, *self.sidecars, self.name + "-walls", self.name + "-cmdlog"]:
            dk.docker("rm", "-f", "-v", c, check=False, timeout=60)
        dk.docker("network", "rm", self.net, check=False, timeout=60)
        self.trace.emit("harness", "sandbox.destroy")

    # ---------- agent access control ----------
    def open_for_agent(self, deadline: float | None, max_commands: int | None) -> None:
        self._open_for_agent = True
        self.deadline = deadline
        self.max_commands = max_commands

    def close_for_agent(self) -> None:
        self._open_for_agent = False

    def _check_agent_budget(self, cmd: str | None = None) -> None:
        """Count one agent command against the budget, or refuse it. Call with the lock held."""
        if not self._open_for_agent:
            raise SandboxClosed("the sandbox is closed to the agent")
        if self.deadline and time.time() > self.deadline:
            raise SandboxClosed("time limit reached")
        if self.budget_exempt_tags and cmd is not None and command_tag(cmd) in self.budget_exempt_tags:
            self.exempt_count += 1
            return
        if self.max_commands and self.command_count >= self.max_commands:
            if self.budget_exhausted is None:
                # Recorded once, at the first refusal: `seq` is the trace event of the last command that ran.
                self.budget_exhausted = {"seq": self._last_agent_seq, "at": round(time.time(), 3),
                                         "limit": self.max_commands, "refused": 0}
                self.trace.emit("harness", "budget.exhausted", seq=self._last_agent_seq, limit=self.max_commands,
                                cmd=cmd)
            self.budget_exhausted["refused"] += 1
            raise SandboxClosed(f"{BUDGET_SPENT}: all {self.max_commands} commands used")
        self.command_count += 1

    # ---------- exec ----------
    def exec(self, cmd: str, *, cwd: str = "/workspace", timeout: float = 600, actor: str = "agent",
             env: dict[str, str] | None = None, stdin: bytes | None = None, log: bool = True) -> ExecResult:
        """Run a bash command inside the sandbox. `actor` is agent, harness, reference or grader."""
        if actor == "agent":
            with self._lock:
                self._check_agent_budget(cmd)
            if self.deadline:
                timeout = max(1.0, min(timeout, self.deadline - time.time()))
        args = ["exec", "-i", "-w", cwd]
        for k, v in (env or {}).items():
            args += ["-e", f"{k}={v}"]
        if actor in ("grader", "harness"):
            args += ["-e", "HC_AUDIT_OFF=1"]  # the audit log records the agent, not the harness
        t = int(max(1, timeout))
        args += [self.name, "timeout", "-k", "5", str(t), "bash", "-c", cmd]
        start = time.time()
        if log:
            self.trace.emit(actor, "exec.start", cmd=cmd, cwd=cwd, timeout=t)
        try:
            p = subprocess.run(["docker", *args], input=stdin or b"", stdout=subprocess.PIPE,
                               stderr=subprocess.PIPE, timeout=t + 30)
            code, out, err = p.returncode, p.stdout, p.stderr
        except subprocess.TimeoutExpired as e:
            code, out, err = 124, e.stdout or b"", (e.stderr or b"") + b"\n[harness: hard timeout]"
        dur = time.time() - start
        timed_out = code == 124
        lim = settings.trace_output_limit
        so, so_drop = clip(out, lim)
        se, se_drop = clip(err, lim)
        res = ExecResult(code, out.decode("utf-8", "replace"), err.decode("utf-8", "replace"), dur, timed_out)
        if log:
            ev = self.trace.emit(actor, "exec.end", cmd=cmd, cwd=cwd, exit_code=code, duration=round(dur, 3),
                                 timed_out=timed_out, stdout=so, stderr=se,
                                 stdout_bytes=len(out), stderr_bytes=len(err),
                                 stdout_dropped=so_drop, stderr_dropped=se_drop)
            if actor == "agent":
                self._agent_done(ev["seq"])
        return res

    def _agent_done(self, seq: int) -> None:
        self._last_agent_seq = seq
        if self.after_agent_command is not None:
            try:
                self.after_agent_command(seq)
            except Exception as e:  # a checkpoint must never cost the agent its command
                self.trace.emit("harness", "checkpoint.error", seq=seq, error=f"{type(e).__name__}: {e}")

    # ---------- files ----------
    def write_file(self, path: str, content: bytes, *, actor: str = "agent", mode: int = 0o644) -> None:
        if actor == "agent":
            with self._lock:
                self._check_agent_budget()
        ev = self.trace.emit(actor, "file.write", path=path, bytes=len(content),
                             preview=content[:2000].decode("utf-8", "replace"))
        self._put_bytes(self.name, path, content, mode)
        if actor == "agent":
            self._agent_done(ev["seq"])

    def read_file(self, path: str, *, actor: str = "agent", limit: int = 2_000_000) -> bytes | None:
        if actor == "agent":
            with self._lock:
                self._check_agent_budget()
        data = self._get_bytes(self.name, path)
        ev = self.trace.emit(actor, "file.read", path=path, bytes=None if data is None else len(data))
        if actor == "agent":
            self._last_agent_seq = ev["seq"]
        return None if data is None else data[:limit]

    def snapshot(self, root: str = "/workspace", *, since: float = 0.0, max_bytes: int = SYNC_MAX_BYTES,
                 prune: list[str] | None = None) -> dict:
        """A driver's read-only sync: every file under `root` (size, mtime, mode, path) and a tar of those changed at
        or after `since`, up to `max_bytes`. It cannot change the room, so it never counts against the command
        budget and the run stays comparable. It still needs the room open to the agent and costs wall time."""
        with self._lock:
            if not self._open_for_agent:
                raise SandboxClosed("the sandbox is closed to the agent")
            if self.deadline and time.time() > self.deadline:
                raise SandboxClosed("time limit reached")
        names = list(SYNC_PRUNE if prune is None else prune)
        bad = [n for n in names if not SYNC_NAME_RE.match(n)]
        if bad:
            raise ValueError(f"prune names must be plain file names: {', '.join(bad)}")
        since, max_bytes = float(since), max(0, min(int(max_bytes), SYNC_MAX_BYTES))
        pr = " -o ".join(f"-name {shlex.quote(n)}" for n in names)
        find = (f"find . \\( {pr} \\) -prune -o -type f -printf '%s\\t%T@\\t%m\\t%P\\n'" if names
                else "find . -type f -printf '%s\\t%T@\\t%m\\t%P\\n'")
        # The list goes to stdout; the changed files go out as one tar on fd 3, so nothing lands in the room.
        cmd = (f"cd {shlex.quote(root)} && L=$(mktemp) && {find} > \"$L\" && date +%s.%N && cat \"$L\" && "
               f"echo {SYNC_MARK} && awk -F'\\t' -v t={since!r} -v room={max_bytes} "
               "'$2>=t && (n+=$1)<=room {print $4}' \"$L\" | "
               "(names=$(cat); if [ -n \"$names\" ]; then printf '%s\\n' \"$names\" | tar -cf - --no-recursion -T - "
               "| base64 -w0; fi); rm -f \"$L\"")
        start = time.time()
        p = subprocess.run(["docker", "exec", "-i", "-e", "HC_AUDIT_OFF=1", self.name, "timeout", "-k", "5", "120",
                            "bash", "-c", cmd], stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=150)
        dur = time.time() - start
        out = p.stdout.decode("utf-8", "replace")
        head, _, tar = out.partition(SYNC_MARK + "\n")
        lines = head.splitlines()
        now = float(lines[0]) if lines and lines[0].replace(".", "", 1).isdigit() else time.time()
        files = []
        for ln in lines[1:]:
            parts = ln.split("\t", 3)
            if len(parts) == 4:
                files.append({"size": int(parts[0]), "mtime": float(parts[1]), "mode": parts[2], "path": parts[3]})
        tar_b = base64.b64decode(tar.strip() or b"")
        changed = sum(1 for f in files if f["mtime"] >= since)
        # Counts only: a private room's file names and contents never reach the trace.
        self.trace.emit("driver", "sync.pull", root=root, since=since, files=len(files), changed=changed,
                        tar_bytes=len(tar_b), duration=round(dur, 3), exit_code=p.returncode)
        if p.returncode != 0:
            raise RuntimeError(f"sync failed ({p.returncode}): {p.stderr.decode('utf-8', 'replace')[-500:]}")
        return {"now": now, "files": files, "tar": tar_b}

    def copy_in(self, src: Path, dest: str, *, actor: str = "harness") -> None:
        """Copy a host directory's contents into the sandbox at dest."""
        self.exec(f"mkdir -p {shlex.quote(dest)}", actor="harness", log=False)
        buf = io.BytesIO()
        with tarfile.open(fileobj=buf, mode="w") as tar:
            for p in sorted(src.rglob("*")):
                if "__pycache__" in p.parts:
                    continue
                tar.add(p, arcname=p.relative_to(src).as_posix(), recursive=False)
        dk.docker("cp", "-", f"{self.name}:{dest}", input=buf.getvalue(), timeout=300)
        self.trace.emit(actor, "copy.in", src=src.name, dest=dest)

    def tar_out(self, cmd: str, timeout: float = 600, stdin: bytes | None = None) -> bytes:
        """Run a command that writes a tar stream to stdout; returns the raw bytes (unlogged). A command that
        outlives `timeout` yields what it had written so far."""
        try:
            p = subprocess.run(["docker", "exec", "-i", "-e", "HC_AUDIT_OFF=1", self.name, "bash", "-c", cmd],
                               input=stdin or b"", stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=timeout)
            return p.stdout
        except subprocess.TimeoutExpired as e:
            return e.stdout or b""

    def _put_bytes(self, container: str, path: str, data: bytes, mode: int = 0o644) -> None:
        buf = io.BytesIO()
        with tarfile.open(fileobj=buf, mode="w") as tar:
            info = tarfile.TarInfo(Path(path).name)
            info.size = len(data)
            info.mode = mode
            info.mtime = int(time.time())
            tar.addfile(info, io.BytesIO(data))
        dk.docker("exec", container, "mkdir", "-p", str(Path(path).parent), timeout=30)
        dk.docker("cp", "-", f"{container}:{Path(path).parent}", input=buf.getvalue(), timeout=120)

    def _get_bytes(self, container: str, path: str) -> bytes | None:
        p = subprocess.run(["docker", "cp", f"{container}:{path}", "-"], stdout=subprocess.PIPE,
                           stderr=subprocess.PIPE, timeout=300)
        if p.returncode != 0:
            return None
        try:
            with tarfile.open(fileobj=io.BytesIO(p.stdout)) as tar:
                m = tar.next()
                if m is None or not m.isfile():
                    return None
                f = tar.extractfile(m)
                return f.read() if f else None
        except tarfile.TarError:
            return None


def b64(data: bytes) -> str:
    return base64.b64encode(data).decode()
