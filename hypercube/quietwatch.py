"""The quiet tier's command watcher (console.QuietWatch starts it; it is not imported).

It runs beside a console-mode room, in a privileged container of its own in the host's process and network
namespaces, and sees the room's commands from the kernel: the proc connector (a netlink socket every Linux kernel
with CONFIG_PROC_EVENTS has) reports each fork, exec and exit on the machine, with the exit code. Nothing runs in the
room to watch it: no shell hook, no trap, no process of the suite's. The host sends this source on stdin to the
same two-line loader as roomwatch.py, after a first line `CFG = {...}`:

  room      /proc/<pid> of the room's first process, as the host sees it
  pid_file  the agent's pid file inside the room (console.PID_PATH)

and reads, on stdout, the room's command log in the shell hook's own format (images/base/audit.sh), so
console.CommandLog takes it unchanged:

  R <t> <room pid namespace>                      ready: listening
  S <t> <pid> <ppid> <cwd> <command>              a top-level `sh -c ...` or script the agent started
  E <t> <pid> <exit code>                         it ended
  H <t> <cpu s> <events> <lost>                   every 10 s and at the end: the watcher's own CPU, the events it read,
                                                  and commands whose text was gone before it could be read

A command is what the hook counts as one: a shell started with -c, or a shell script, anywhere under the agent's
process, and not inside another such command; the agent's own launcher script (a script run straight from the
agent's first process) is the agent, not a command. Pids are the room's. What a shell runs without starting a
process (a builtin, `cd`) is part of its command and never a command of its own, as with the hook.
"""

import os
import select
import socket
import struct
import sys
import time

CFG = globals().get("CFG") or {}
ROOM = CFG.get("room")   # None when imported (by the tests): nothing runs
PID_FILE = CFG.get("pid_file", "/run/hc-agent.pid")
SHELLS = {"bash", "sh", "dash", "zsh", "ash", "ksh", "mksh", "busybox"}
OFFSET = time.time() - time.monotonic()   # the connector stamps events with the monotonic clock

PROC_EVENT_FORK, PROC_EVENT_EXEC, PROC_EVENT_EXIT = 0x1, 0x2, 0x80000000


def out(*fields):
    sys.stdout.write("\t".join(str(f) for f in fields) + "\n")
    sys.stdout.flush()


def esc(s):
    return s[:8000].replace("\\", "\\\\").replace("\n", "\\n").replace("\t", "\\t")


def read(path, n=-1):
    try:
        with open(path, "rb") as fh:
            return fh.read(n)
    except OSError:
        return None


def ns_of(pid):
    try:
        return os.readlink(f"/proc/{pid}/ns/pid")
    except OSError:
        return None


ROOM_NS = ns_of(ROOM.rsplit("/", 1)[-1]) if ROOM else None
inner = {}       # host pid -> the room's pid
parent = {}      # host pid -> host parent pid, for the room's processes
roots = {}       # host pid -> the room's pid of an open command, for the processes that started one
under = {}       # host pid -> host pid of the command it is inside (for processes inside one)
agent = None     # host pid of the agent's first process
events = lost = 0


def room_pid(host):
    if host not in inner:
        for line in (read(f"/proc/{host}/status") or b"").splitlines():
            if line.startswith(b"NSpid:"):
                inner[host] = int(line.split()[-1])
                break
    return inner.get(host)


def ppid_of(host):
    st = read(f"/proc/{host}/stat")
    if not st:
        return None
    try:
        return int(st[st.rindex(b")") + 2:].split()[1])
    except (ValueError, IndexError):
        return None


def find_agent():
    global agent
    raw = read(f"{ROOM}/root{PID_FILE}")
    if not raw or not raw.strip().isdigit():
        return
    want = int(raw.strip())
    for name in os.listdir("/proc"):
        if name.isdigit() and ns_of(name) == ROOM_NS and room_pid(int(name)) == want:
            agent = int(name)
            return


def in_agent(host):
    """Whether a process is the agent's or under it, and the command it is inside, if any."""
    p, seen = host, 0
    while p and seen < 64:
        if p in under:
            return True, under[p]
        if p == agent:
            return True, None
        p = parent.get(p) or ppid_of(p)
        seen += 1
    return False, None


def command_of(argv):
    """(the command a shell was started for, whether it came with -c): the argument after -c, or the script and its
    arguments; None for anything else, or an interactive or long-lived shell, which is the agent's own."""
    if not argv or os.path.basename(argv[0]).lstrip("-") not in SHELLS:
        return None
    args = argv[1:]
    if os.path.basename(argv[0]) == "busybox":
        if not args or args[0] not in SHELLS:
            return None
        args = args[1:]
    for i, a in enumerate(args):
        if a.startswith("-") and not a.startswith("--") and "c" in a[1:] and i + 1 < len(args):
            return args[i + 1], True
        if not a.startswith("-"):
            return " ".join(args[i:]), False
    return None


def on_exec(host, at):
    global lost
    if agent is None:
        find_agent()
    if agent is None or host == agent:
        return
    inside, cmd_root = in_agent(host)
    if not inside or cmd_root is not None:
        return
    raw = read(f"/proc/{host}/cmdline")
    argv = [a.decode("utf-8", "replace") for a in raw.split(b"\0") if a] if raw else []
    p = parent.get(host) or ppid_of(host)
    if not argv:
        lost += 1
        argv = ["sh", "-c", "(gone before its command could be read)"]
    got = command_of(argv)
    if got is None:
        return
    text, with_c = got
    if p == agent and not with_c:
        return  # the agent's own launcher script
    try:
        cwd = os.readlink(f"/proc/{host}/cwd")
    except OSError:
        cwd = "/"
    rp = room_pid(host) or host
    roots[host] = rp
    under[host] = host
    out("S", f"{at:.6f}", rp, room_pid(p) if p else 0, esc(cwd), esc(text))


def on_fork(ppid, child):
    if ppid in parent or ppid == agent or ns_of(child) == ROOM_NS:
        parent[child] = ppid
        if ppid in under:
            under[child] = under[ppid]


def on_exit(host, code, at):
    if host in roots:
        status = (code >> 8) & 0xFF if not code & 0x7F else 128 + (code & 0x7F)
        out("E", f"{at:.6f}", roots.pop(host), status)
    parent.pop(host, None)
    under.pop(host, None)
    inner.pop(host, None)


def main():
    global events
    s = socket.socket(socket.AF_NETLINK, socket.SOCK_DGRAM, 11)  # NETLINK_CONNECTOR
    s.bind((os.getpid(), 1))                                      # CN_IDX_PROC
    op = struct.pack("I", 1)                                      # PROC_CN_MCAST_LISTEN
    cn = struct.pack("IIIIHH", 1, 1, 0, 0, len(op), 0) + op
    s.send(struct.pack("IHHII", 16 + len(cn), 3, 0, 0, os.getpid()) + cn)
    s.setblocking(False)
    find_agent()
    out("R", f"{time.time():.6f}", ROOM_NS)

    last_beat = time.time()
    while True:
        r, _, _ = select.select([s, sys.stdin], [], [], 1.0)
        if sys.stdin in r and not os.read(sys.stdin.fileno(), 4096):
            break   # the host closed stdin: the run is over
        if s in r:
            while True:
                try:
                    d = s.recv(65536)
                except BlockingIOError:
                    break
                off = 0
                while off + 16 <= len(d):
                    length = struct.unpack_from("I", d, off)[0]
                    if length < 16:
                        break
                    body = d[off + 16 + 20: off + length]   # past nlmsghdr and cn_msg
                    off += (length + 3) & ~3
                    if len(body) < 16:
                        continue
                    what, _cpu, ts = struct.unpack_from("IIQ", body, 0)
                    at = ts / 1e9 + OFFSET
                    events += 1
                    if what == PROC_EVENT_FORK and len(body) >= 32:
                        _pp, ptgid, cpid, ctgid = struct.unpack_from("iiii", body, 16)
                        if cpid == ctgid:
                            on_fork(ptgid, ctgid)
                    elif what == PROC_EVENT_EXEC and len(body) >= 24:
                        pid, tgid = struct.unpack_from("ii", body, 16)
                        if pid == tgid:
                            on_exec(tgid, at)
                    elif what == PROC_EVENT_EXIT and len(body) >= 32:
                        pid, tgid, code, _sig = struct.unpack_from("iiII", body, 16)
                        if pid == tgid:
                            on_exit(tgid, code, at)
        now = time.time()
        if now - last_beat >= 10:
            t = os.times()
            out("H", f"{now:.6f}", f"{t.user + t.system:.3f}", events, lost)
            last_beat = now
    t = os.times()
    out("H", f"{time.time():.6f}", f"{t.user + t.system:.3f}", events, lost)


if ROOM:
    main()
