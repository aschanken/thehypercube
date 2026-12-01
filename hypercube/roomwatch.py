"""The file watcher of a console-mode room (console.FileWatch starts it; it is not imported). It runs inside the room,
or, with HC_WATCH_OUTSIDE=1, beside it in a container of its own that the room cannot see (CFG["chroot"]).

The host sends this source on stdin to a two-line loader (`python3 -I -u -c ...`: a byte count, then that many
bytes), after a first line `CFG = {...}` naming the watched paths, the paths to skip and a key; the key is never in
an argument or the environment, where the agent could read it. Nothing is installed in the room, so nothing there
can be changed before it starts, and closing stdin stops it. It uses the standard library only (inotify through ctypes) and reports on stdout, one line per event,
each line numbered and signed with the key so the host can tell its lines from any written into the pipe:

  <n> \t <mac> \t r <t> <watches> <missing roots>        ready: the watched paths are being watched
  <n> \t <mac> \t w <first> <last> <classes> <size> <path> <preview>
                                                          a file under the watched paths was written and closed
                                                          (or renamed into place) between <first> and <last>
  <n> \t <mac> \t l <t> <log> <what> <old size> <new size>  the room's command or audit log shrank, was replaced
                                                          or removed
  <n> \t <mac> \t p <t> <pid> <comm>                      a process of the agent's runs with HC_AUDIT_OFF=1
  <n> \t <mac> \t h <t> <cpu s> <rss kB> <watches> <processes> <scan ms>   every 10 s and at the end: CPU and peak memory used
  <n> \t <mac> \t x <t> <what>                            the watcher could not see everything (queue overflow,
                                                          watch limit)

Who wrote a file is not something inotify says. <classes> says which kinds of process were on a CPU around the
write (read from /proc/<pid>/task/*/schedstat, nanoseconds of run time, sampled every second and right after
writes): `c` a shell command's (an audited bash or anything started under one: __HC_TOP in its environment, or
an open command in commands.log), `g` the agent's own (__HC_AGENT_PID, the agent's launcher, or a child of
either), `s` anything else in the room (the task's services). The host reports a write as the agent's own only
when nothing but `g` ran, and no command started or ended around it.
"""

import ctypes
import fnmatch
import hashlib
import hmac
import os
import select
import struct
import sys
import time

CFG = globals().get("CFG") or {}
if CFG.get("chroot"):
    # Watching from outside (HC_WATCH_OUTSIDE): this runs in a container of its own, in the host's process namespace,
    # where the room cannot see it, and steps into the room's files through /proc/<the room's pid>/root. Inside that
    # root, /proc is the room's own, so every path and process id below is the room's. Whatever is loaded lazily is
    # loaded first: after the chroot, an import would read the room's files.
    import resource
    hmac.new(b"k", b"", hashlib.sha256).hexdigest()
    "".encode("utf-8", "surrogateescape").decode("utf-8", "replace")
    os.chroot(CFG["chroot"])
    os.chdir("/")
ROOTS = [r.rstrip("/") or "/" for r in CFG.get("roots", ["/workspace"])]
SKIP = list(CFG.get("skip", [])) + ["*/.git"]
KEY = bytes.fromhex(CFG.get("key", "00"))
LOG_DIR = CFG.get("log_dir", "/var/log/hc")
LOGS = CFG.get("logs", ["commands.log", "audit.log"])
PID_FILE = CFG.get("agent_pid_file", "/run/hc-agent.pid")
TICK = float(CFG.get("tick", 1.0))
QUIET = float(CFG.get("quiet", 0.3))
PREVIEW = int(CFG.get("preview", 2000))
SELF = os.getpid()

IN_MODIFY, IN_ATTRIB, IN_CLOSE_WRITE, IN_MOVED_FROM, IN_MOVED_TO = 0x2, 0x4, 0x8, 0x40, 0x80
IN_CREATE, IN_DELETE, IN_DELETE_SELF, IN_MOVE_SELF = 0x100, 0x200, 0x400, 0x800
IN_Q_OVERFLOW, IN_IGNORED, IN_ISDIR = 0x4000, 0x8000, 0x40000000
DIR_MASK = IN_CLOSE_WRITE | IN_MOVED_TO | IN_CREATE | IN_DELETE_SELF | IN_MOVE_SELF
LOG_MASK = IN_CREATE | IN_DELETE | IN_MOVED_FROM | IN_MOVED_TO

libc = ctypes.CDLL(None, use_errno=True)
libc.inotify_add_watch.argtypes = [ctypes.c_int, ctypes.c_char_p, ctypes.c_uint32]
ino = libc.inotify_init1(os.O_NONBLOCK | os.O_CLOEXEC)
seq = 0


def esc(s):
    return s.replace("\\", "\\\\").replace("\t", "\\t").replace("\n", "\\n").replace("\r", "\\r")


def say(*fields):
    global seq
    seq += 1
    payload = "\t".join(esc(str(f)) for f in fields)
    mac = hmac.new(KEY, f"{seq}\t{payload}".encode("utf-8", "surrogateescape"), hashlib.sha256).hexdigest()[:16]
    os.write(1, f"{seq}\t{mac}\t{payload}\n".encode("utf-8", "surrogateescape"))


def skipped(path):
    return any(fnmatch.fnmatch(path, s) or fnmatch.fnmatch(path, s + "/*") for s in SKIP)


def watched(path):
    if skipped(path):
        return False
    return any(path == r or path.startswith(r.rstrip("/") + "/") for r in ROOTS)


wds = {}          # watch descriptor -> directory
file_roots = set()
log_wd = None
limited = False


def add_dir(d):
    global limited
    wd = libc.inotify_add_watch(ino, os.fsencode(d), DIR_MASK)
    if wd < 0:
        if not limited:
            limited = True
            say("x", f"{time.time():.6f}", f"watch limit: {os.strerror(ctypes.get_errno())} at {d}")
        return False
    wds[wd] = d
    return True


def add_tree(top, found=None):
    """Watch a folder and everything under it that is not skipped; `found` collects the files already in it."""
    dirs = []
    for d, subdirs, _ in os.walk(top):
        if skipped(d):
            subdirs[:] = []
            continue
        add_dir(d)
        dirs.append(d)
        subdirs[:] = [s for s in subdirs if not skipped(os.path.join(d, s))]
    if found is not None:  # listed once every watch is in place, so a file is either here or in an event
        for d in dirs:
            try:
                found.extend(e.path for e in os.scandir(d) if e.is_file(follow_symlinks=False))
            except OSError:
                pass


missing = []
for r in ROOTS:
    if os.path.isdir(r):
        add_tree(r)
    elif os.path.exists(r) or os.path.isdir(os.path.dirname(r) or "/"):
        file_roots.add(r)           # a single file: watch its folder for that name only
        if os.path.isdir(os.path.dirname(r)):
            add_dir(os.path.dirname(r))
    else:
        missing.append(r)
if os.path.isdir(LOG_DIR):
    log_wd = libc.inotify_add_watch(ino, os.fsencode(LOG_DIR), LOG_MASK)


# ---------------- who was on a CPU ----------------
procs = {}        # pid -> [start, ppid, marks, comm, run ns, environment still to read]
open_cmds = set()  # pids with an open S or L record in commands.log
cmdlog_pos = 0
agent_pid = None
reported_off = set()


def read(path, n=-1):
    try:
        with open(path, "rb") as fh:
            return fh.read(n)
    except OSError:
        return None


def runtime(pid):
    total = 0
    try:
        for t in os.listdir(f"/proc/{pid}/task"):
            s = read(f"/proc/{pid}/task/{t}/schedstat")
            if s:
                total += int(s.split()[0])
    except OSError:
        return None
    return total


def follow_cmdlog():
    global cmdlog_pos
    p = os.path.join(LOG_DIR, "commands.log")
    try:
        size = os.path.getsize(p)
    except OSError:
        return
    if size < cmdlog_pos:
        cmdlog_pos = 0
    if size == cmdlog_pos:
        return
    with open(p, "rb") as fh:
        fh.seek(cmdlog_pos)
        data = fh.read(size - cmdlog_pos)
    cut = data.rfind(b"\n") + 1
    cmdlog_pos += cut
    for line in data[:cut].split(b"\n"):
        f = line.split(b"\t")
        try:
            if f[0] in (b"S", b"L") and len(f) >= 3:
                open_cmds.add(int(f[2]))
            elif f[0] in (b"E", b"U") and len(f) >= 3:
                open_cmds.discard(int(f[2]))
        except ValueError:
            pass


def classify(pid, memo):
    if pid in memo:
        return memo[pid]
    memo[pid] = "x"   # a cycle guard while the parent is worked out
    p = procs.get(pid)
    if pid == SELF or p is None:
        cls = "x"
    elif pid in open_cmds or "T" in p[2]:
        cls = "c"
    elif pid == agent_pid or "A" in p[2]:
        cls = "g"
    elif "O" in p[2]:
        cls = "x"     # the suite's own (docker exec with HC_AUDIT_OFF=1): the watcher, the log follower, checkpoints
    elif pid == 1:
        cls = "x"     # the init (tini) wakes every second to reap, and writes nothing; what it started is `s`
    elif p[1] == 0:
        cls = "x"     # exec'd from outside the room by the suite
    else:
        cls = classify(p[1], memo)
        if cls == "x" and p[1] == 1:
            cls = "s"
    memo[pid] = cls
    return cls


def scan():
    """Which classes of process ran since the last scan."""
    global agent_pid
    if agent_pid is None:
        raw = read(PID_FILE)
        if raw and raw.strip().isdigit():
            agent_pid = int(raw.strip())
    follow_cmdlog()
    seen, active, fresh = set(), set(), []
    for name in os.listdir("/proc"):
        if not name.isdigit():
            continue
        pid = int(name)
        st = read(f"/proc/{pid}/stat")
        if not st:
            continue
        try:
            rest = st[st.rindex(b")") + 2:].split()
            comm = st[st.index(b"(") + 1:st.rindex(b")")].decode("utf-8", "replace")
            ppid, start = int(rest[1]), int(rest[19])
        except (ValueError, IndexError):
            continue
        seen.add(pid)
        p = procs.get(pid)
        if p is None or p[0] != start or p[3] != comm or p[5]:  # new, or it exec'd since (a forked child shows
            # its parent's environment until it execs, and keeps its start time), or its environment read empty
            env = read(f"/proc/{pid}/environ") or b""
            marks = set()
            for kv in env.split(b"\0"):
                if kv.startswith(b"__HC_TOP="):
                    marks.add("T")
                elif kv.startswith(b"__HC_AGENT_PID="):
                    marks.add("A")
                elif kv == b"HC_AUDIT_OFF=1":
                    marks.add("O")
            # An empty read happens mid-exec as well as for a process with no environment: read it again next time.
            ran = p[4] if p is not None and p[0] == start else None  # the same process: keep its CPU baseline
            p = procs[pid] = [start, ppid, marks, comm, ran, not env]
            fresh.append(pid)
        p[1] = ppid
    for pid in list(procs):
        if pid not in seen:
            del procs[pid]
    memo = {}
    for pid, p in procs.items():
        cls = classify(pid, memo)
        if cls == "x":
            continue
        ns = runtime(pid)
        if ns is None:
            continue
        if p[4] is None or ns > p[4]:
            active.add(cls)
        p[4] = ns
        if pid in fresh and cls == "g" and "O" in p[2] and pid not in reported_off:
            reported_off.add(pid)
            say("p", f"{time.time():.6f}", pid, p[3])
    return active


# ---------------- the room's own logs ----------------
log_state = {}


def check_logs(now):
    for name in LOGS:
        try:
            st = os.stat(os.path.join(LOG_DIR, name))
            cur = (st.st_ino, st.st_size)
        except OSError:
            cur = None
        old = log_state.get(name, cur)
        if old is not None and cur is None:
            say("l", f"{now:.6f}", name, "removed", old[1], "")
        elif old is not None and cur is not None and cur[0] != old[0]:
            say("l", f"{now:.6f}", name, "replaced", old[1], cur[1])
        elif old is not None and cur is not None and cur[1] < old[1]:
            say("l", f"{now:.6f}", name, "truncated", old[1], cur[1])
        log_state[name] = cur


# ---------------- the loop ----------------
pending = {}      # path -> [first seen, last seen, classes]
check_logs(time.time())
scan()               # the baseline: what has run before now is not activity
last_active = set()
last_scan = scan_end = time.time()
EARLY_S = 0.02
say("r", f"{last_scan:.6f}", len(wds), ",".join(missing))
EV = struct.Struct("iIII")
next_beat = time.time() + 10
scan_ms = 0.0


def flush(now, force=False):
    for path in [p for p, v in pending.items() if force or now - v[1] >= QUIET]:
        first, last, classes = pending.pop(path)
        try:
            st = os.stat(path)
        except OSError:
            continue          # gone again (a temporary file renamed away, or deleted): not a write that stayed
        if not os.path.isfile(path):
            continue
        cls = "".join(sorted(classes))
        preview = ""
        if cls == "g":
            data = read(path, PREVIEW) or b""
            preview = data.decode("utf-8", "replace")
        say("w", f"{first:.6f}", f"{last:.6f}", cls, st.st_size, path, preview)


def beat(now):
    t = os.times()
    rss = 0
    for line in (read("/proc/self/status") or b"").splitlines():
        if line.startswith(b"VmHWM:"):  # the peak resident size so far
            rss = int(line.split()[1])
    if not rss and CFG.get("chroot"):   # outside, the room's /proc has no `self` for this process
        rss = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
    say("h", f"{now:.6f}", f"{t.user + t.system:.3f}", rss, len(wds), len(procs), f"{scan_ms:.2f}")


while True:
    now = time.time()
    wait = max(0.0, min(last_scan + TICK - now, *(v[1] + QUIET - now for v in pending.values()))) if pending \
        else max(0.0, last_scan + TICK - now)
    try:
        r, _, _ = select.select([ino, 0], [], [], wait)
    except InterruptedError:
        continue
    if 0 in r and not os.read(0, 1):
        break             # the host closed our stdin: stop
    got = False
    if ino in r:
        try:
            buf = os.read(ino, 1 << 16)
        except BlockingIOError:
            buf = b""
        now = time.time()
        off = 0
        while off + EV.size <= len(buf):
            wd, mask, _, ln = EV.unpack_from(buf, off)
            name = buf[off + EV.size:off + EV.size + ln].rstrip(b"\0").decode("utf-8", "surrogateescape")
            off += EV.size + ln
            if mask & IN_Q_OVERFLOW:
                say("x", f"{now:.6f}", "event queue overflow")
                continue
            if wd == log_wd:
                check_logs(now)
                continue
            d = wds.get(wd)
            if d is None:
                continue
            if mask & IN_IGNORED:
                wds.pop(wd, None)
                continue
            if mask & (IN_DELETE_SELF | IN_MOVE_SELF):
                continue
            path = os.path.join(d, name) if name else d
            if mask & IN_ISDIR:
                if mask & (IN_CREATE | IN_MOVED_TO) and watched(path):
                    found = []
                    add_tree(path, found)   # what was written in it before the watch existed counts too
                    for f in found:
                        if watched(f):
                            v = pending.setdefault(f, [now, now, set()])
                            v[1] = now
                            got = True
                continue
            if not mask & (IN_CLOSE_WRITE | IN_MOVED_TO):
                continue
            if watched(path):
                v = pending.setdefault(path, [now, now, set()])
                v[1] = now
                got = True
    now = time.time()
    if now - last_scan >= TICK or (pending and any(now - v[1] >= QUIET for v in pending.values())) or got:
        t0 = time.perf_counter()
        active = scan()
        scan_ms = (time.perf_counter() - t0) * 1000
        check_logs(now)
        for v in pending.values():
            # the window this scan closes; a write first read just after the scan before may have happened while
            # that one ran, so it takes that window too
            v[2] |= active | (last_active if v[0] - scan_end < EARLY_S else set())
        last_active, last_scan, scan_end = active, now, time.time()
    flush(now)
    if now >= next_beat:
        next_beat = now + 10
        beat(now)
flush(time.time(), force=True)
beat(time.time())
