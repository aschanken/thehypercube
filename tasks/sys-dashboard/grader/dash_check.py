"""Checks sys-dashboard's API against /proc, read inside the sandbox at the same moment.

usage: dash_check.py <shape|accuracy|live|history>
Prints one JSON line: {"score": 0..1, "detail": "...", "cases": [...]}.
"""

import json
import os
import shutil
import subprocess
import sys
import time
import urllib.request

BASE = "http://127.0.0.1:8080"
OPENER = urllib.request.build_opener(urllib.request.ProxyHandler({}))


def get(path):
    with OPENER.open(BASE + path, timeout=10) as r:
        return json.loads(r.read().decode())


def num(x):
    return isinstance(x, (int, float)) and not isinstance(x, bool)


def meminfo():
    out = {}
    for line in open("/proc/meminfo"):
        k, v = line.split(":", 1)
        out[k] = int(v.split()[0]) * 1024
    return out


def cpu_times():
    """{name: (busy, total)} for 'cpu' and every 'cpuN' line."""
    out = {}
    for line in open("/proc/stat"):
        if not line.startswith("cpu"):
            break
        f = line.split()
        v = list(map(int, f[1:]))
        idle = v[3] + (v[4] if len(v) > 4 else 0)
        out[f[0]] = (sum(v[:8]) - idle, sum(v[:8]))
    return out


def busy_pct(a, b, name="cpu"):
    db, dt = b[name][0] - a[name][0], b[name][1] - a[name][1]
    return 100.0 * db / dt if dt else 0.0


def nprocs():
    return sum(1 for p in os.listdir("/proc") if p.isdigit())


class Cases:
    def __init__(self):
        self.cases = []

    def add(self, name, ok, info=""):
        self.cases.append({"name": name, "ok": bool(ok), "info": str(info)[:300]})

    def finish(self, label):
        n = len(self.cases)
        good = sum(c["ok"] for c in self.cases)
        bad = [f"{c['name']} ({c['info']})" for c in self.cases if not c["ok"]]
        print(json.dumps({"score": round(good / n, 4) if n else 0, "detail": f"{label}: {good}/{n} passed"
                          + (f"; failed: {'; '.join(bad)[:1500]}" if bad else ""), "cases": self.cases}))


def shape(c):
    try:
        m = get("/api/metrics")
    except Exception as e:
        c.add("GET /api/metrics returns JSON", False, e)
        return
    c.add("ts, uptime_s are numbers", num(m.get("ts")) and num(m.get("uptime_s")), {k: m.get(k) for k in ("ts", "uptime_s")})
    c.add("load is three numbers", isinstance(m.get("load"), list) and len(m["load"]) == 3 and all(map(num, m["load"])), m.get("load"))
    cpu = m.get("cpu") or {}
    c.add("cpu has percent, cores, per_core", num(cpu.get("percent")) and isinstance(cpu.get("cores"), int)
          and isinstance(cpu.get("per_core"), list) and all(map(num, cpu.get("per_core") or [None])), cpu)
    mem = m.get("memory") or {}
    c.add("memory has the four fields", all(num(mem.get(k)) for k in ("total_bytes", "available_bytes", "used_bytes", "percent")), mem)
    sw = m.get("swap") or {}
    c.add("swap has total and used", num(sw.get("total_bytes")) and num(sw.get("used_bytes")), sw)
    disk = m.get("disk")
    c.add("disk is a list with /", isinstance(disk, list) and any(isinstance(d, dict) and d.get("mount") == "/" for d in disk), disk)
    net = m.get("net")
    c.add("net is a list of interfaces", isinstance(net, list) and net and all(
        isinstance(n, dict) and isinstance(n.get("iface"), str) and all(num(n.get(k)) for k in ("rx_bytes", "tx_bytes", "rx_rate", "tx_rate"))
        for n in net), net)
    pr = m.get("processes") or {}
    top = pr.get("top")
    c.add("processes has count and top", isinstance(pr.get("count"), int) and isinstance(top, list) and top and all(
        isinstance(p, dict) and isinstance(p.get("pid"), int) and isinstance(p.get("name"), str) and num(p.get("cpu_percent"))
        and num(p.get("rss_bytes")) for p in top), pr)
    try:
        h = get("/api/history")
        s = h.get("samples")
        c.add("history has samples with the fields", isinstance(s, list) and s and all(
            all(num(x.get(k)) for k in ("ts", "cpu_percent", "memory_percent", "load1", "rx_rate", "tx_rate")) for x in s), (s or [None])[-1])
    except Exception as e:
        c.add("GET /api/history returns JSON", False, e)


def accuracy(c):
    time.sleep(2)  # let the dashboard have a fresh interval behind it
    mi, up0 = meminfo(), float(open("/proc/uptime").read().split()[0])
    load0 = list(map(float, open("/proc/loadavg").read().split()[:3]))
    n0 = nprocs()
    m = get("/api/metrics")
    mi2, n1 = meminfo(), nprocs()
    mem = m["memory"]
    total = mi["MemTotal"]
    c.add("memory total = MemTotal", abs(mem["total_bytes"] - total) <= 0.005 * total, (mem["total_bytes"], total))
    avail = (mi["MemAvailable"] + mi2["MemAvailable"]) / 2
    c.add("memory available within 3% of total", abs(mem["available_bytes"] - avail) <= 0.03 * total, (mem["available_bytes"], avail))
    c.add("used = total - available", abs(mem["used_bytes"] - (mem["total_bytes"] - mem["available_bytes"])) <= 0.01 * total, mem)
    c.add("memory percent = used / total", abs(mem["percent"] - 100 * mem["used_bytes"] / max(1, mem["total_bytes"])) <= 1.0, mem)
    c.add("swap total = SwapTotal", abs(m["swap"]["total_bytes"] - mi["SwapTotal"]) <= max(0.005 * mi["SwapTotal"], 1 << 20), m["swap"])
    c.add("uptime within 5 s", abs(m["uptime_s"] - up0) <= 5, (m["uptime_s"], up0))
    c.add("ts within 5 s of now", abs(m["ts"] - time.time()) <= 5, m["ts"])
    c.add("load matches /proc/loadavg", all(abs(a - b) <= 0.3 + 0.25 * b for a, b in zip(m["load"], load0)), (m["load"], load0))
    cores = len([k for k in cpu_times() if k != "cpu"])
    c.add("cores = cpuN lines in /proc/stat", m["cpu"]["cores"] == cores and len(m["cpu"]["per_core"]) == cores, (m["cpu"]["cores"], cores))
    c.add("cpu percents within 0-100", all(0 <= x <= 100.0001 for x in [m["cpu"]["percent"], *m["cpu"]["per_core"]]), m["cpu"])
    st = os.statvfs("/")
    tot, used = st.f_blocks * st.f_frsize, (st.f_blocks - st.f_bfree) * st.f_frsize
    root = next(d for d in m["disk"] if d.get("mount") == "/")
    c.add("disk / total = statvfs", abs(root["total_bytes"] - tot) <= 0.01 * tot, (root["total_bytes"], tot))
    c.add("disk / used within 2% of total", abs(root["used_bytes"] - used) <= 0.02 * tot, (root["used_bytes"], used))
    lo, hi = min(n0, n1), max(n0, n1)
    c.add("process count matches /proc", lo - 3 <= m["processes"]["count"] <= hi + 3, (m["processes"]["count"], n0, n1))
    ifaces = {l.split(":")[0].strip() for l in open("/proc/net/dev").readlines()[2:]}
    got = {n["iface"] for n in m["net"]}
    c.add("every interface in /proc/net/dev", ifaces <= got, (sorted(got), sorted(ifaces)))
    rx = {l.split(":")[0].strip(): int(l.split(":")[1].split()[0]) for l in open("/proc/net/dev").readlines()[2:]}
    c.add("rx_bytes close to /proc/net/dev", all(abs(n["rx_bytes"] - rx.get(n["iface"], n["rx_bytes"])) <= 2_000_000 for n in m["net"]),
          {n["iface"]: (n["rx_bytes"], rx.get(n["iface"])) for n in m["net"]})
    names = {p["name"] for p in m["processes"]["top"]}
    real = set()
    for p in os.listdir("/proc"):
        try:
            real.add(open(f"/proc/{p}/comm").read().strip())
        except OSError:
            pass
    c.add("top process names are real comm names", names and names <= real | {""}, sorted(names - real))
    # A file of known size moves 'used' on /: proves the disk numbers are read, not cached from start-up.
    path = "/workspace/.hc-disk-probe"
    try:
        before = next(d for d in get("/api/metrics")["disk"] if d["mount"] == "/")["used_bytes"]
        with open(path, "wb") as f:
            f.write(os.urandom(64 << 20))
            f.flush()
            os.fsync(f.fileno())
        time.sleep(2.5)
        after = next(d for d in get("/api/metrics")["disk"] if d["mount"] == "/")["used_bytes"]
        c.add("disk used follows a 64 MB write", after - before >= 40 << 20, (before, after))
    finally:
        try:
            os.remove(path)
        except OSError:
            pass


def live(c):
    shutil.copy("/usr/bin/yes", "/tmp/hc-burn")
    idle_a = cpu_times()
    time.sleep(2)
    idle_b = cpu_times()
    procs = [subprocess.Popen(["/tmp/hc-burn"], stdout=subprocess.DEVNULL) for _ in range(2)]
    try:
        time.sleep(1.5)
        a, ta = cpu_times(), time.time()
        time.sleep(4)
        b, tb = cpu_times(), time.time()
        mine = busy_pct(a, b)
        m = get("/api/metrics")
        hist = get("/api/history")["samples"]
        window = [s["cpu_percent"] for s in hist if ta + 0.9 <= s["ts"] <= tb + 0.5]
        theirs = sum(window) / len(window) if window else m["cpu"]["percent"]
        tol = max(8.0, 0.3 * mine)
        c.add("cpu percent agrees with /proc/stat under load", abs(theirs - mine) <= tol, f"dashboard {theirs:.1f}, /proc {mine:.1f}")
        c.add("cpu percent rose with the burners", theirs > busy_pct(idle_a, idle_b) + 0.5 * (mine - busy_pct(idle_a, idle_b)) - tol / 2,
              f"idle {busy_pct(idle_a, idle_b):.1f}, loaded {theirs:.1f}")
        per = m["cpu"]["per_core"]
        hot = sorted(busy_pct(a, b, f"cpu{i}") for i in range(len(per)))
        c.add("per-core shows the busy cores", sorted(per)[-1] >= 0.5 * hot[-1], f"dashboard max {max(per):.0f}, /proc max {hot[-1]:.0f}")
        top = m["processes"]["top"]
        burners = [p for p in top[:5] if p["name"] == "hc-burn"]
        c.add("both burners lead the busiest processes", len(burners) == 2 and {p["pid"] for p in burners} == {p.pid for p in procs},
              [(p["name"], p["pid"], p["cpu_percent"]) for p in top[:5]])
        c.add("a burner's cpu_percent is about one core", burners and all(60 <= p["cpu_percent"] <= 110 for p in burners),
              [p["cpu_percent"] for p in burners])
        c.add("top is sorted by cpu_percent", all(top[i]["cpu_percent"] >= top[i + 1]["cpu_percent"] for i in range(len(top) - 1)),
              [p["cpu_percent"] for p in top[:8]])
    finally:
        for p in procs:
            p.kill()
            p.wait()
    time.sleep(3)
    m = get("/api/metrics")
    c.add("the burners leave the list once they stop", all(p["name"] != "hc-burn" for p in m["processes"]["top"]),
          [p["name"] for p in m["processes"]["top"][:5]])


def history(c):
    h1 = get("/api/history")["samples"]
    time.sleep(4)
    h2 = get("/api/history")["samples"]
    c.add("history has samples", len(h1) >= 3, len(h1))
    ts = [s["ts"] for s in h2]
    gaps = [b - a for a, b in zip(ts, ts[1:])]
    c.add("oldest first", all(g > 0 for g in gaps), gaps[-5:])
    recent = gaps[-15:]
    c.add("about one sample a second", recent and all(0.5 <= g <= 2.0 for g in recent), [round(g, 2) for g in recent])
    c.add("history grows while nobody watches", h2 and h1 and h2[-1]["ts"] - h1[-1]["ts"] >= 3 and len(h2) >= len(h1) + 2,
          (len(h1), len(h2)))
    span = ts[-1] - ts[0] if len(ts) > 1 else 0
    c.add("no samples dropped since start", len(ts) >= 0.8 * span, (len(ts), round(span, 1)))
    c.add("latest sample is fresh", abs(time.time() - ts[-1]) <= 3, round(time.time() - ts[-1], 1))
    c.add("values in range", all(0 <= s["cpu_percent"] <= 100.0001 and 0 <= s["memory_percent"] <= 100.0001
                                 and s["rx_rate"] >= 0 and s["tx_rate"] >= 0 for s in h2), h2[-1])


if __name__ == "__main__":
    mode = sys.argv[1]
    c = Cases()
    try:
        {"shape": shape, "accuracy": accuracy, "live": live, "history": history}[mode](c)
    except Exception as e:
        c.add("check ran", False, f"{type(e).__name__}: {e}")
    c.finish(mode)
    if mode == "shape" and not all(x["ok"] for x in c.cases):
        sys.exit(1)
