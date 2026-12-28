"""Samples resource use while the agent works: the sandbox and its sidecars through `docker stats`, and the
host-side agent process (CLI agents) through /proc, by its session. Writes resources.jsonl."""

from __future__ import annotations

import os
import re
import subprocess
import threading
import json
from pathlib import Path

from .trace import EventLog

UNITS = {"b": 1, "kb": 1e3, "mb": 1e6, "gb": 1e9, "tb": 1e12, "kib": 1024, "mib": 1024 ** 2, "gib": 1024 ** 3,
         "tib": 1024 ** 4}


def _bytes(s: str) -> float:
    m = re.match(r"\s*([\d.]+)\s*([a-zA-Z]*)", s or "")
    if not m:
        return 0.0
    return float(m.group(1)) * UNITS.get(m.group(2).lower() or "b", 1)


def _pair(s: str) -> tuple[float, float]:
    a, _, b = (s or "").partition("/")
    return _bytes(a), _bytes(b)


class Sampler:
    def __init__(self, path: Path, run_id: str, containers: list[str], interval: float = 3.0):
        self.log = EventLog(path, run_id)
        self.containers = containers
        self.interval = interval
        self.session: int | None = None  # the agent CLI's session id, set by the command adapter
        self._stop = threading.Event()
        self._t: threading.Thread | None = None
        self.host_peak_rss = 0.0
        self.host_cpu_s = 0.0
        self.host_procs_peak = 0

    def start(self) -> None:
        self._t = threading.Thread(target=self._loop, daemon=True)
        self._t.start()

    def stop(self) -> dict:
        self._stop.set()
        if self._t:
            self._t.join(timeout=self.interval + 15)
        self._host()  # one last reading
        self.log.close()
        return self.host_summary()

    def host_summary(self) -> dict:
        if not self.session:
            return {}
        return {"cpu_s": round(self.host_cpu_s, 2), "peak_rss_mb": round(self.host_peak_rss, 1),
                "peak_processes": self.host_procs_peak}

    def _loop(self) -> None:
        while not self._stop.is_set():
            self._docker()
            self._host()
            self._stop.wait(self.interval)

    def _docker(self) -> None:
        try:
            p = subprocess.run(["docker", "stats", "--no-stream", "--format", "{{json .}}", *self.containers],
                               capture_output=True, text=True, timeout=30)
        except (subprocess.TimeoutExpired, OSError):
            return
        for line in p.stdout.splitlines():
            try:
                d = json.loads(line)
            except json.JSONDecodeError:
                continue
            mem, mem_lim = _pair(d.get("MemUsage", ""))
            rx, tx = _pair(d.get("NetIO", ""))
            br, bw = _pair(d.get("BlockIO", ""))
            try:
                cpu = float(str(d.get("CPUPerc", "0")).rstrip("%") or 0)
                pids = int(d.get("PIDs") or 0)
            except ValueError:
                cpu, pids = 0.0, 0
            self.log.emit("sampler", "sample", name=d.get("Name"), cpu_pct=cpu, mem_mb=round(mem / 1e6, 1),
                          mem_limit_mb=round(mem_lim / 1e6, 1), pids=pids, net_rx_mb=round(rx / 1e6, 3),
                          net_tx_mb=round(tx / 1e6, 3), blk_r_mb=round(br / 1e6, 3), blk_w_mb=round(bw / 1e6, 3))

    def _host(self) -> None:
        """Sum CPU and RSS over every process in the agent's session (it was started with a new session)."""
        if not self.session or not os.path.isdir("/proc"):
            return
        tick = os.sysconf("SC_CLK_TCK") if hasattr(os, "sysconf") else 100
        page = os.sysconf("SC_PAGE_SIZE") if hasattr(os, "sysconf") else 4096
        rss = cpu = 0.0
        n = 0
        for pid in os.listdir("/proc"):
            if not pid.isdigit():
                continue
            try:
                stat = open(f"/proc/{pid}/stat").read()
                fields = stat[stat.rindex(")") + 2:].split()
                if int(fields[3]) != self.session:  # field 6 (session) counted after pid and comm
                    continue
                cpu += (int(fields[11]) + int(fields[12])) / tick  # utime + stime
                rss += int(fields[21]) * page / 1e6
                n += 1
            except (OSError, ValueError, IndexError):
                continue
        if n:
            self.host_cpu_s = max(self.host_cpu_s, cpu)  # live processes only; finished children drop out
            self.host_peak_rss = max(self.host_peak_rss, rss)
            self.host_procs_peak = max(self.host_procs_peak, n)
            self.log.emit("sampler", "host", processes=n, cpu_s=round(cpu, 2), rss_mb=round(rss, 1))
