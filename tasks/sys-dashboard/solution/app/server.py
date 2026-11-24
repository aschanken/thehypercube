"""Reference sys-dashboard server: stdlib only. A sampler thread reads /proc once a second and keeps
10 minutes of history; the HTTP handlers only hand out what it last read."""

import collections
import json
import os
import socket
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

HERE = os.path.dirname(os.path.abspath(__file__))
TICK = os.sysconf("SC_CLK_TCK")
PAGE = os.sysconf("SC_PAGE_SIZE")
SKIP_FS = {"proc", "sysfs", "cgroup", "cgroup2", "devpts", "mqueue", "tmpfs", "devtmpfs", "securityfs", "debugfs",
           "tracefs", "pstore", "bpf", "nsfs", "fusectl", "configfs", "autofs", "hugetlbfs", "binfmt_misc"}


def read(path):
    with open(path) as f:
        return f.read()


def cpu_times():
    out = []
    for line in read("/proc/stat").splitlines():
        if not line.startswith("cpu"):
            break
        v = list(map(int, line.split()[1:9]))
        out.append((sum(v) - v[3] - v[4], sum(v)))
    return out  # [all, cpu0, cpu1, ...]


def pct(a, b):
    dt = b[1] - a[1]
    return round(100.0 * (b[0] - a[0]) / dt, 2) if dt > 0 else 0.0


def meminfo():
    m = {}
    for line in read("/proc/meminfo").splitlines():
        k, v = line.split(":", 1)
        m[k] = int(v.split()[0]) * 1024
    return m


def net_counters():
    out = {}
    for line in read("/proc/net/dev").splitlines()[2:]:
        name, rest = line.split(":", 1)
        f = rest.split()
        out[name.strip()] = (int(f[0]), int(f[8]))
    return out


def disks():
    seen, out = set(), []
    for line in read("/proc/mounts").splitlines():
        dev, mount, fs = line.split()[:3]
        mount = mount.replace("\\040", " ")
        if fs in SKIP_FS or mount in seen or (mount != "/" and not dev.startswith("/")):
            continue
        if not os.path.isdir(mount):  # bind-mounted files such as /etc/hosts are not filesystems to show
            continue
        try:
            st = os.statvfs(mount)
        except OSError:
            continue
        if st.f_blocks == 0:
            continue
        seen.add(mount)
        total = st.f_blocks * st.f_frsize
        out.append({"mount": mount, "fs": fs, "total_bytes": total, "used_bytes": (st.f_blocks - st.f_bfree) * st.f_frsize,
                    "free_bytes": st.f_bavail * st.f_frsize})
    out.sort(key=lambda d: (d["mount"] != "/", d["mount"]))
    return out


def proc_times():
    out = {}
    for pid in os.listdir("/proc"):
        if not pid.isdigit():
            continue
        try:
            stat = read(f"/proc/{pid}/stat")
            comm = read(f"/proc/{pid}/comm").strip()
        except OSError:
            continue
        f = stat[stat.rindex(")") + 2:].split()
        out[int(pid)] = (comm, int(f[11]) + int(f[12]), int(f[21]) * PAGE, f[0])
    return out


class Sampler(threading.Thread):
    def __init__(self):
        super().__init__(daemon=True)
        self.lock = threading.Lock()
        self.history = collections.deque(maxlen=600)
        self.current = None
        self._cpu, self._net, self._procs, self._t = cpu_times(), net_counters(), proc_times(), time.time()

    def run(self):
        while True:
            time.sleep(max(0.05, 1.0 - (time.time() - self._t)))
            try:
                self.sample()
            except Exception as e:  # one bad read must not stop the clock
                print("sample failed:", e, flush=True)

    def sample(self):
        now, cpu, net, procs = time.time(), cpu_times(), net_counters(), proc_times()
        dt = max(1e-3, now - self._t)
        mi = meminfo()
        total, avail = mi["MemTotal"], mi["MemAvailable"]
        nets = []
        for name, (rx, tx) in net.items():
            prx, ptx = self._net.get(name, (rx, tx))
            nets.append({"iface": name, "rx_bytes": rx, "tx_bytes": tx,
                         "rx_rate": round(max(0, rx - prx) / dt, 1), "tx_rate": round(max(0, tx - ptx) / dt, 1)})
        top = []
        for pid, (comm, ticks, rss, state) in procs.items():
            prev = self._procs.get(pid)
            used = ticks - prev[1] if prev and prev[0] == comm else 0
            top.append({"pid": pid, "name": comm, "state": state, "cpu_percent": round(100.0 * used / TICK / dt, 1), "rss_bytes": rss})
        top.sort(key=lambda p: (-p["cpu_percent"], -p["rss_bytes"]))
        up = float(read("/proc/uptime").split()[0])
        load = list(map(float, read("/proc/loadavg").split()[:3]))
        cur = {
            "ts": round(now, 3), "hostname": socket.gethostname(), "uptime_s": up, "load": load,
            "cpu": {"percent": pct(self._cpu[0], cpu[0]), "cores": len(cpu) - 1,
                    "per_core": [pct(a, b) for a, b in zip(self._cpu[1:], cpu[1:])]},
            "memory": {"total_bytes": total, "available_bytes": avail, "used_bytes": total - avail,
                       "percent": round(100.0 * (total - avail) / total, 2),
                       "cached_bytes": mi.get("Cached", 0), "buffers_bytes": mi.get("Buffers", 0)},
            "swap": {"total_bytes": mi.get("SwapTotal", 0), "used_bytes": mi.get("SwapTotal", 0) - mi.get("SwapFree", 0)},
            "disk": disks(), "net": nets,
            "processes": {"count": len(procs), "running": sum(1 for p in procs.values() if p[3] == "R"), "top": top[:12]},
        }
        point = {"ts": cur["ts"], "cpu_percent": cur["cpu"]["percent"], "memory_percent": cur["memory"]["percent"],
                 "load1": load[0], "rx_rate": round(sum(n["rx_rate"] for n in nets), 1),
                 "tx_rate": round(sum(n["tx_rate"] for n in nets), 1)}
        with self.lock:
            self.current = cur
            self.history.append(point)
        self._cpu, self._net, self._procs, self._t = cpu, net, procs, now


SAMPLER = Sampler()


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def send(self, code, body, ctype):
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        path = self.path.split("?")[0]
        if path == "/api/metrics":
            with SAMPLER.lock:
                cur = SAMPLER.current
            if cur is None:
                SAMPLER.sample()
                cur = SAMPLER.current
            self.send(200, json.dumps(cur).encode(), "application/json")
        elif path == "/api/history":
            with SAMPLER.lock:
                samples = list(SAMPLER.history)
            self.send(200, json.dumps({"interval_s": 1, "samples": samples}).encode(), "application/json")
        elif path in ("/", "/index.html"):
            with open(os.path.join(HERE, "index.html"), "rb") as f:
                self.send(200, f.read(), "text/html; charset=utf-8")
        else:
            self.send(404, b"not found", "text/plain")


if __name__ == "__main__":
    SAMPLER.start()
    ThreadingHTTPServer(("0.0.0.0", int(os.environ.get("PORT", 8080))), Handler).serve_forever()
