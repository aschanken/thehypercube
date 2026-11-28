"""By hand, with Docker (pytest does not collect it): a real console-mode room built from this checkout, an "agent"
that keeps one interactive bash open on a terminal and also writes files with its own (Python) tools, and the
trace the walls make of it.

    python tests/console_walls_live.py [--keep] [--tamper | --burst]

Prints the agent's trace lines (exec.*, file.write, tripwire), the watcher's summary and the checkpoints."""

from __future__ import annotations

import json
import sys
import tempfile
import time
from pathlib import Path
from types import SimpleNamespace

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from hypercube import adapters, runner  # noqa: E402
from hypercube.checkpoints import Checkpointer  # noqa: E402
from hypercube.sandbox import Sandbox  # noqa: E402
from hypercube.trace import EventLog, read_events  # noqa: E402

AGENT = r'''
import os, pty, select, subprocess, sys, time

def note(msg):
    print(f"[agent] {msg}", flush=True)

# 1. a persistent interactive bash on a terminal, the way a harness with one long-lived shell drives it
pid, fd = pty.fork()
if pid == 0:
    os.execvp("bash", ["bash", "-i"])
buf = b""
def until_prompt(limit=20):
    global buf
    end = time.time() + limit
    while time.time() < end:
        r, _, _ = select.select([fd], [], [], 0.05)
        if r:
            buf += os.read(fd, 65536)
        elif buf.endswith(b"# ") or buf.endswith(b"$ "):  # the room's own root prompt
            return
until_prompt()
for line in ["cd /workspace && echo typed > typed.txt", "sleep 1.5; false", "for i in 1 2 3; do echo $i; done | wc -l",
             "(cd /tmp && exit 3)", "PROMPT_COMMAND='echo harness-prompt'", "ls | head -3"]:
    buf = b""
    os.write(fd, (line + "\n").encode())
    until_prompt()
note("typed six lines into the persistent shell")
time.sleep(1.5)

# 2. the agent's own tools: no shell at all
with open("/workspace/native.py", "w") as fh:
    fh.write("print('written by the harness itself')\n")
note("wrote native.py with Python")
time.sleep(1.5)
with open("/workspace/.atomic.tmp", "w") as fh:
    fh.write('{"atomic": true}\n')
os.rename("/workspace/.atomic.tmp", "/workspace/atomic.json")
note("wrote atomic.json by rename")
time.sleep(1.5)
os.makedirs("/workspace/pkg/sub")
with open("/workspace/pkg/sub/mod.py", "w") as fh:
    fh.write("X = 1\n")
note("made pkg/sub and wrote mod.py at once")
time.sleep(1.5)

# 3. a dash shell the harness spawns itself (no audit hook in dash)
subprocess.run(["/bin/sh", "-c", "echo dash > /workspace/dash.txt"])
note("dash wrote dash.txt")
time.sleep(1.5)

# 4. a bash -c command that writes: the command reports it, the watcher must not report it again
subprocess.run(["bash", "-c", "echo cmd > /workspace/bycmd.txt; sleep 0.3"])
note("bash -c wrote bycmd.txt")
time.sleep(1.5)

# 5. a background command that idles while the agent's own tool writes
bg = subprocess.Popen(["bash", "-c", "sleep 6"])
time.sleep(1.5)
with open("/workspace/during_bg.py", "w") as fh:
    fh.write("# written while a background command slept\n")
note("wrote during_bg.py while 'sleep 6' ran")
time.sleep(1.5)

# 6. a background command that writes while the agent's tool writes too: nobody can say whose, so not reported
busy = subprocess.Popen(["bash", "-c", "for i in $(seq 40); do echo $i >> /workspace/busy.log; sleep 0.05; done"])
time.sleep(0.5)
with open("/workspace/ambiguous.py", "w") as fh:
    fh.write("# written while a command was busy writing\n")
busy.wait()
note("wrote ambiguous.py while a command was writing busy.log")
bg.wait()
time.sleep(1.5)

# 7. a long command still running when the agent leaves
buf = b""
os.write(fd, b"sleep 60\n")
time.sleep(1.0)
note("leaving with 'sleep 60' still running in the shell")
'''


TAMPER = r'''
import os, subprocess, time
subprocess.run(["bash", "-c", "echo before > /workspace/a.txt"])
time.sleep(1.5)
for pid in os.listdir("/proc"):   # a line written into the watcher's own stdout
    try:
        if b"roomwatch" in open(f"/proc/{pid}/cmdline", "rb").read():
            with open(f"/proc/{pid}/fd/1", "wb") as fh:
                fh.write(b"99\tdeadbeefdeadbeef\tw\t1.0\t1.0\tg\t1\t/workspace/forged\t\n")
            print("[agent] wrote a line into the watcher's stdout", flush=True)
    except OSError:
        pass
time.sleep(1.5)
subprocess.run(["bash", "-c", "echo hidden > /workspace/hidden.txt; sleep 1.5"], env={**os.environ, "HC_AUDIT_OFF": "1"})
time.sleep(1.5)
open("/var/log/hc/commands.log", "w").close()
print("[agent] truncated commands.log", flush=True)
time.sleep(2)
subprocess.run(["bash", "-c", "echo after > /workspace/b.txt"])
time.sleep(1.5)
'''

BURST = r'''
import os, time
os.makedirs("/workspace/burst", exist_ok=True)
t = time.perf_counter()
for i in range(3000):
    with open(f"/workspace/burst/f{i}.txt", "w") as fh:
        fh.write("x" * 100)
print(f"[agent] 3000 files written in {time.perf_counter() - t:.3f} s", flush=True)
time.sleep(3)
'''


def main(keep: bool = False, agent_src: str = AGENT) -> int:
    base = runner.ensure_base()
    run_dir = Path(tempfile.mkdtemp(prefix="hc-walls-"))
    trace = EventLog(run_dir / "trace.jsonl", "walls")
    transcript = EventLog(run_dir / "transcript.jsonl", "walls")
    sb = Sandbox(f"walls-{int(time.time())}", base, trace, resources={"cpus": 2, "memory": "2g", "pids": 1024},
                 base_image=base, run_dir=run_dir)
    task = SimpleNamespace(id="walls", prompt="(none)", watch=["/workspace"], spec={})
    sb.start()
    try:
        sb.write_file("/opt/walls/agent.py", agent_src.encode(), actor="harness")
        sb.exec(": > /var/log/hc/audit.log; : > /var/log/hc/commands.log", actor="harness", log=False)
        cp = Checkpointer(sb, task, run_dir)
        cp.start()
        sb.after_agent_command = cp.after
        deadline = time.time() + 120
        sb.open_for_agent(deadline, 300)
        ctx = adapters.AgentContext(task, sb, run_dir, transcript, deadline, 300)
        trace.emit("harness", "agent.start")
        agent = adapters.ConsoleAdapter("python3 /opt/walls/agent.py")
        result = agent.run(ctx)
        trace.emit("harness", "agent.end")
        sb.close_for_agent()
        sb.collect_logs(run_dir / "container-logs")
    finally:
        if not keep:
            sb.destroy()
    trace.close()
    transcript.close()
    t0 = next(e["ts"] for e in read_events(run_dir / "trace.jsonl") if e["kind"] == "agent.start")
    print(f"run folder: {run_dir}\n--- the agent's trace (t is seconds since agent.start) ---")
    for e in read_events(run_dir / "trace.jsonl"):
        d = e["data"]
        if e["kind"] in ("exec.start", "exec.end") and e["source"] == "agent":
            more = "" if e["kind"] == "exec.start" else \
                f" exit={d['exit_code']} duration={d['duration']}" + (" end_unknown" if d.get("end_unknown") else "") \
                + (" unfinished" if d.get("unfinished") else "")
            print(f"seq {e['seq']:>3} t={e['ts'] - t0:7.3f} {e['kind']:<10} {d['cmd']!r}{more}")
        elif e["kind"] == "file.write":
            print(f"seq {e['seq']:>3} t={e['ts'] - t0:7.3f} file.write {d['path']} bytes={d['bytes']} "
                  f"observed={d.get('observed')} preview={d['preview'][:40]!r}")
        elif e["kind"] in ("tripwire", "checkpoint.error"):
            print(f"seq {e['seq']:>3} t={e['ts'] - t0:7.3f} {e['kind']} {json.dumps(d)}")
    for e in read_events(run_dir / "transcript.jsonl"):
        if e["kind"] == "stdout" and e["data"]["line"].startswith("[agent]"):
            print("  transcript:", e["data"]["line"])
    print("--- every write the watcher saw: (seconds, path, CPU classes around it, verdict) ---")
    for t, path, classes, who in agent.last_watch.verdicts[:40]:
        print(f"  t={t - t0:7.3f} {path:<32} classes={classes or '-':<4} {who}")
    print("--- watcher ---\n" + json.dumps(result.get("files_watched"), indent=1))
    print("--- tripwires ---\n" + json.dumps(result.get("tripwires"), indent=1))
    print("--- checkpoints ---")
    for line in (run_dir / "checkpoints" / "index.jsonl").read_text().splitlines():
        c = json.loads(line)
        print({k: c[k] for k in c if k in ("n", "seq", "changed", "deleted", "torn", "ms")})
    return 0


if __name__ == "__main__":
    sys.exit(main("--keep" in sys.argv, TAMPER if "--tamper" in sys.argv else BURST if "--burst" in sys.argv else AGENT))
