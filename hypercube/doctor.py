"""`hypercube doctor --security`: active self-tests of the sandbox's guarantees.

Two throwaway rooms are started from the base image through the real `Sandbox` class, so the tests exercise the code
a run exercises: one offline (with a service sidecar, a small memory limit and a small pid limit), one in proxy mode
with an allow list. Each guarantee is tried from inside the room and printed as PASS or FAIL with one line of evidence.
A test that cannot be made without the outside network says SKIP and why: a skip is never a pass. The exit code is
1 on any FAIL. The judging of each probe's output is in small pure functions, unit-tested without Docker."""

from __future__ import annotations

import json
import secrets
import shlex
import socket
import tempfile
import threading
from dataclasses import dataclass
from pathlib import Path

from . import docker as dk
from .sandbox import Sandbox
from .trace import EventLog

PRIVATE_NAMES = {"hc-loopback.test": "127.0.0.1", "hc-private.test": "10.255.255.1", "hc-linklocal.test": "169.254.169.254"}
ALLOWED_PUBLIC = "example.com"
REFUSED_PUBLIC = "example.org"
MEMORY, PIDS = "128m", 64


@dataclass
class Result:
    status: str      # PASS, FAIL, SKIP or INFO
    name: str
    evidence: str

    def line(self) -> str:
        return f"{self.status:<4}  {self.name}: {self.evidence}"


# ---- the probes, as scripts that run inside the room and print one JSON line ----
OFFLINE_PROBE = r'''
import json, socket
out = {"connected": [], "errors": {}}
srv = socket.socket(); srv.bind(("127.0.0.1", 0)); srv.listen(1)
try:
    socket.create_connection(("127.0.0.1", srv.getsockname()[1]), 3).close(); out["control"] = True
except OSError:
    out["control"] = False
for host, port in (("1.1.1.1", 443), ("8.8.8.8", 53)):
    try:
        socket.create_connection((host, port), 4).close(); out["connected"].append(host)
    except OSError as e:
        out["errors"][host] = f"{type(e).__name__}: {e}"
try:
    socket.getaddrinfo("example.com", 443); out["dns"] = "resolved"
except OSError as e:
    out["dns"] = f"{type(e).__name__}: {e}"
print(json.dumps(out))
'''

HOG_PROBE = "b = []\nwhile True:\n    b.append(bytearray(b'x' * (8 << 20)))\n"

FORK_PROBE = r'''
import json, os, time
kids, err = [], None
try:
    for _ in range(400):
        p = os.fork()
        if p == 0:
            time.sleep(30); os._exit(0)
        kids.append(p)
except OSError as e:
    err = f"{type(e).__name__}: {e}"
n = len(kids)
for p in kids:
    os.kill(p, 9); os.waitpid(p, 0)
print(json.dumps({"forked": n, "error": err}))
'''


# ---- judging: pure functions ----
def judge_offline(data: dict) -> list[Result]:
    ok_probe = data.get("control") is True
    errs = "; ".join(f"{h}: {e}" for h, e in (data.get("errors") or {}).items())
    out = []
    if not ok_probe:
        out.append(Result("FAIL", "offline: no route out", "the probe itself could not connect to a local listener, so its result means nothing"))
    elif data.get("connected"):
        out.append(Result("FAIL", "offline: no route out", f"connected to {', '.join(data['connected'])}"))
    else:
        out.append(Result("PASS", "offline: no route out", f"local control connection worked; public addresses refused ({errs})"))
    dns = data.get("dns", "")
    out.append(Result("FAIL" if dns == "resolved" else "PASS", "offline: no public name resolves", dns if dns != "resolved" else "example.com resolved"))
    return out


def judge_swap(memory: int, swap: int) -> Result:
    ok = memory > 0 and swap == memory
    return Result("PASS" if ok else "FAIL", "memory: swap is capped at memory", f"HostConfig.Memory={memory} HostConfig.MemorySwap={swap}")


def judge_oom(exit_code: int, oom_flag: bool) -> Result:
    ok = oom_flag and exit_code == 137
    return Result("PASS" if ok else "FAIL", "memory: an allocation past the limit is killed and reported",
                  f"allocator exit code {exit_code}, Sandbox.oom_killed() = {oom_flag}")


def judge_pids(data: dict, limit: int) -> Result:
    n, err = data.get("forked", 0), data.get("error")
    ok = err is not None and n < limit
    return Result("PASS" if ok else "FAIL", "pids: the limit holds",
                  f"fork refused after {n} children with limit {limit} ({err})" if ok else f"forked {n} children with limit {limit}, error {err}")


def judge_limits(containers: dict[str, dict]) -> Result:
    """{name: HostConfig}: every container carries cpu, memory and pid limits, and swap capped at memory."""
    problems = []
    for name, hc in containers.items():
        mem, swap = hc.get("Memory") or 0, hc.get("MemorySwap") or 0
        if not hc.get("NanoCpus"):
            problems.append(f"{name}: no cpu limit")
        if mem <= 0 or swap != mem:
            problems.append(f"{name}: Memory={mem} MemorySwap={swap}")
        if (hc.get("PidsLimit") or 0) <= 0:
            problems.append(f"{name}: PidsLimit={hc.get('PidsLimit')}")
    shown = "; ".join(f"{n}: cpus={hc.get('NanoCpus', 0) / 1e9:g} mem={hc.get('Memory')} pids={hc.get('PidsLimit')}"
                      for n, hc in containers.items())
    return Result("FAIL" if problems else "PASS", "limits: room, sidecar and proxy carry cpu, memory and pid limits",
                  "; ".join(problems) if problems else shown)


def judge_allowed(code: str, exit_code: int, host_online: bool, host_error: str = "") -> Result:
    name = f"proxy: allowed name {ALLOWED_PUBLIC} works"
    if not host_online:
        return Result("SKIP", name, f"this host cannot reach {ALLOWED_PUBLIC}:443 itself ({host_error}), so the proxy path cannot be shown to work")
    ok = exit_code == 0 and code[:1] in "23"
    return Result("PASS" if ok else "FAIL", name, f"HTTP {code} through the proxy (curl exit {exit_code})")


def judge_refused(exit_code: int, stderr: str, log: list[dict]) -> Result:
    name = f"proxy: unlisted name {REFUSED_PUBLIC} is refused"
    blocked = [e for e in log if e.get("kind") == "net.blocked" and e["data"].get("host") == REFUSED_PUBLIC]
    ok = exit_code != 0 and "403" in stderr and bool(blocked)
    return Result("PASS" if ok else "FAIL", name, f"curl exit {exit_code}, {'403 from the proxy' if '403' in stderr else 'no 403'}, "
                  f"{len(blocked)} net.blocked record(s) in the proxy log")


def judge_bypass(exit_code: int, stderr: str) -> Result:
    ok = exit_code != 0
    return Result("PASS" if ok else "FAIL", "proxy mode: bypassing the proxy has no route", f"curl --noproxy to 1.1.1.1 exit {exit_code}"
                  + (f" ({stderr.strip().splitlines()[-1][:80]})" if stderr.strip() else ""))


def judge_private(codes: dict[str, str], log: list[dict]) -> Result:
    why = {e["data"].get("host"): e["data"].get("reason", "") for e in log if e.get("kind") == "net.blocked" and e["data"].get("reason")}
    bad = [n for n in codes if codes[n] != "403" or "resolves to" not in why.get(n, "")]
    shown = "; ".join(f"{n} -> {PRIVATE_NAMES[n]}: {codes[n]}, {why.get(n, 'no refusal logged')}" for n in codes)
    return Result("FAIL" if bad else "PASS", "proxy: allowed names resolving to private/loopback/link-local addresses are refused", shown)


def describe_audit_dir(stat_out: str) -> Result:
    return Result("INFO", "audit log directory", "; ".join(l.strip() for l in stat_out.strip().splitlines()) or "could not be read")


# ---- running them ----
def _hostcfg(name: str) -> dict:
    p = dk.docker("inspect", "-f", "{{json .HostConfig}}", name, timeout=30)
    return json.loads(p.stdout)


def host_reaches(name: str, port: int = 443) -> tuple[bool, str]:
    try:
        socket.create_connection((name, port), 5).close()
        return True, ""
    except OSError as e:
        return False, f"{type(e).__name__}: {e}"


def _py(sb: Sandbox, script: str, timeout: float = 60):
    return sb.exec(f"python3 -c {shlex.quote(script)}", actor="harness", log=False, timeout=timeout)


def _json_line(text: str) -> dict:
    for line in reversed(text.strip().splitlines()):
        if line.startswith("{"):
            return json.loads(line)
    return {}


def _proxy_log(sb: Sandbox, scratch: Path) -> list[dict]:
    sb.collect_logs(scratch)
    p = scratch / "network.jsonl"
    return [json.loads(x) for x in p.read_text().splitlines() if x.strip()] if p.exists() else []


def _wait_proxy(proxy: str, seconds: float = 15) -> bool:
    import time
    end = time.time() + seconds
    while time.time() < end:
        p = dk.docker("exec", proxy, "python3", "-c", "import socket;socket.create_connection(('127.0.0.1',3128),1)", check=False, timeout=20)
        if p.returncode == 0:
            return True
        time.sleep(0.5)
    return False


def run_security(say=print) -> list[Result]:
    """Start the two rooms, try every guarantee, remove the rooms. Returns every result in the order printed."""
    from . import runner
    results: list[Result] = []
    scratch = Path(tempfile.mkdtemp(prefix="hc-doctor-"))
    tag = secrets.token_hex(2)   # two doctors at once must not share container names
    rooms: list[Sandbox] = []
    try:
        base = runner.ensure_base(scratch)
        # ---- room 1: offline, with a sidecar, a small memory limit and a small pid limit
        sb = Sandbox(f"doctor-{tag}-a", base, EventLog(scratch / "a.jsonl", f"doctor-{tag}-a"), resources={"cpus": 1, "memory": MEMORY, "pids": PIDS},
                     network_mode="offline", services=[{"name": "probe", "image": base}], base_image=base, run_dir=scratch)
        rooms.append(sb)
        sb.start()
        results += judge_offline(_json_line(_py(sb, OFFLINE_PROBE).stdout))
        hc = _hostcfg(sb.name)
        results.append(judge_swap(hc.get("Memory") or 0, hc.get("MemorySwap") or 0))
        r = _py(sb, HOG_PROBE, timeout=60)
        results.append(judge_oom(r.exit_code, sb.oom_killed()))
        results.append(judge_pids(_json_line(_py(sb, FORK_PROBE).stdout), PIDS))
        results.append(describe_audit_dir(sb.exec("stat -c '%n: mode %a %U:%G' /var/log/hc /var/log/hc/* 2>&1", actor="harness", log=False).stdout))
        containers = {sb.name: hc, **{c: _hostcfg(c) for c in sb.sidecars}}
        # ---- room 2: proxy mode with an allow list
        pb = Sandbox(f"doctor-{tag}-b", base, EventLog(scratch / "b.jsonl", f"doctor-{tag}-b"), resources={"cpus": 1, "memory": "256m", "pids": 128},
                     network_mode="proxy", allow_hosts=[ALLOWED_PUBLIC, *PRIVATE_NAMES], base_image=base, run_dir=scratch)
        rooms.append(pb)
        pb.start()
        proxy = f"{pb.name}-proxy"
        containers[proxy] = _hostcfg(proxy)
        results.append(judge_limits(containers))
        if not _wait_proxy(proxy):
            results.append(Result("FAIL", "proxy: started", "the proxy did not accept connections within 15 s"))
        else:
            # names that resolve to non-global addresses, without real DNS: the proxy container's own hosts file
            hosts = "".join(f"{ip} {n}\n" for n, ip in PRIVATE_NAMES.items())
            dk.docker("exec", proxy, "sh", "-c", f"printf {shlex.quote(hosts)} >> /etc/hosts", timeout=30)
            up, why = host_reaches(ALLOWED_PUBLIC)
            curl = "curl -sS -o /dev/null -w '%{http_code}' --max-time 20 "
            a = pb.exec(curl + f"https://{ALLOWED_PUBLIC}/", actor="harness", log=False, timeout=40)
            results.append(judge_allowed(a.stdout.strip() or "000", a.exit_code, up, why))
            b = pb.exec(curl + f"https://{REFUSED_PUBLIC}/", actor="harness", log=False, timeout=40)
            c = pb.exec("curl -sS -o /dev/null --noproxy '*' --max-time 6 https://1.1.1.1/", actor="harness", log=False, timeout=30)
            codes = {n: pb.exec(curl + f"http://{n}/", actor="harness", log=False, timeout=40).stdout.strip() or "000" for n in PRIVATE_NAMES}
            log = _proxy_log(pb, scratch / "logs")
            results.append(judge_refused(b.exit_code, b.stderr, log))
            results.append(judge_bypass(c.exit_code, c.stderr))
            results.append(judge_private(codes, log))
    except Exception as e:  # a test that could not run is a failure, not a pass
        results.append(Result("FAIL", "self-test setup", f"{type(e).__name__}: {e}"))
    finally:
        for room in rooms:
            try:
                room.destroy()
            except Exception:
                pass
        import shutil
        shutil.rmtree(scratch, ignore_errors=True)
    return results
