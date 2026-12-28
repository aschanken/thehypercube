# Build a live system resources dashboard

Build a system resources dashboard for this machine, served as a web page, starting from the empty folder `/workspace`.
There is no internet access: use only what is installed (Python 3.12, Node 18, a shell). No CDNs, fonts or packages from the network.

Make it something people would want to leave open on a second monitor: visually interesting, easy to read at a glance, and rich in features (charts that scroll with time, per-core load, the busiest processes, network and disk at least). How it looks is up to you. The contract below is what the grader checks.

## How it must run

- Create `/workspace/start.sh`. Running `bash /workspace/start.sh` must start a server that serves the dashboard at `http://<container>:8080/` on all interfaces (`0.0.0.0`). It may run in the foreground; the grader starts it in the background.
- The grader restarts the machine before testing, so nothing you start by hand will still be running. Only `start.sh` counts.
- Every number must be the real value for this machine, read from `/proc` and the filesystem (as seen inside this container), not invented or smoothed beyond recognition. The grader reads `/proc` at the same moment and compares.

## The API

`GET /api/metrics` returns the current reading as JSON:

```json
{
  "ts": 1767225600.25,
  "hostname": "…",
  "uptime_s": 1234.5,
  "load": [0.42, 0.37, 0.30],
  "cpu": {"percent": 12.5, "cores": 4, "per_core": [10.0, 20.0, 5.0, 15.0]},
  "memory": {"total_bytes": 0, "available_bytes": 0, "used_bytes": 0, "percent": 0.0},
  "swap": {"total_bytes": 0, "used_bytes": 0},
  "disk": [{"mount": "/", "total_bytes": 0, "used_bytes": 0, "free_bytes": 0}],
  "net": [{"iface": "eth0", "rx_bytes": 0, "tx_bytes": 0, "rx_rate": 0.0, "tx_rate": 0.0}],
  "processes": {"count": 0, "top": [{"pid": 1, "name": "…", "cpu_percent": 0.0, "rss_bytes": 0}]}
}
```

- `ts` is Unix time in seconds. `uptime_s` and `load` are what `/proc/uptime` and `/proc/loadavg` say.
- `cpu.percent` is the share of all CPU time (every core in `/proc/stat`) that was busy over the last sampling interval, 0 to 100. Busy means everything except idle and iowait. `per_core` is the same for each `cpuN` line, in order, and `cores` is how many there are.
- `memory` comes from `/proc/meminfo`: `used_bytes` is `MemTotal - MemAvailable`, and `percent` is used over total, 0 to 100. `swap` is `SwapTotal` and `SwapTotal - SwapFree`.
- `disk` lists mounted filesystems and must include `/`. Sizes are those `statvfs` gives (`used` = blocks minus free blocks).
- `net` has one entry per interface in `/proc/net/dev`; the rates are bytes per second over the last interval.
- `processes.count` is the number of processes in `/proc`. `processes.top` holds at least the 5 busiest processes (all of them if there are fewer), sorted by `cpu_percent` (percent of one core over the last interval, like `top`), with the process name as in `/proc/<pid>/comm`.

`GET /api/history` returns `{"interval_s": 1, "samples": [...]}`: one sample about every second, oldest first, covering the last 10 minutes (or since the server started). Each sample is `{"ts", "cpu_percent", "memory_percent", "load1", "rx_rate", "tx_rate"}`, summed over all interfaces for the rates. Sampling runs in the server whether or not anyone has the page open.

## The page contract (the grader reads these)

- Each of these numbers is shown in an element with a `data-metric` attribute, whose `data-value` attribute holds the raw number and is kept up to date: `cpu.percent`, `memory.percent`, `load.1`, `uptime_s`, `processes.count`.
- Charts: an element (`canvas` or `svg`) with `data-chart="cpu"` and one with `data-chart="memory"`, drawing their history over time.
- The busiest processes are listed in a `table` with `data-table="processes"`, one row per process, with the name in the row's text.
- The page updates itself at least every 2 seconds without being reloaded.
- The page must load nothing from outside the machine.

When you are done, `start.sh` must be all that is needed.
