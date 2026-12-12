"""`hypercube calibrate`: what watching an agent costs it, measured rather than guessed.

Three measurements, each printed as a table (or JSON) and never written into the runs folder:

  recorder  The model-call recorder (`--model-log`) against a direct connection: time to the first streamed chunk and
            to the end of the reply, calls made in interleaved pairs so drift falls on both sides alike. Against a
            stub server by default (the recorder's own cost, as large as it ever is relative to the model), or a
            real server with --upstream. The relay into a room is a separate hop and is not part of it.
  room      A fixed workload (calibration/calibrate/prompt.md: shell commands, script loops, CPU, file writes,
            a pytest run), timed by itself in a room twice per round: unwatched (no shell hook, no watchers) and
            watched exactly as console mode watches an agent's launcher. Rounds alternate which goes first.
  runs      What the watchers reported about themselves in console runs already on disk: the file watcher's CPU,
            memory and scan time, and the time spent copying checkpoints, beside each run's agent time.
"""
from __future__ import annotations

import http.client
import json
import re
import secrets
import shutil
import statistics
import subprocess
import tempfile
import threading
import time
import urllib.parse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from . import needs as _needs

TASK_DIR = Path(__file__).parent / "calibration" / "calibrate"
MARK = re.compile(r"@@HC-CALIB (\S+) (\d+)")
STEPS = ["commands", "shell_loop", "shell_functions", "python_cpu", "command_writes", "own_writes", "pytest",
         "cleanup", "total"]


def _med(xs):
    xs = [x for x in xs if x is not None]
    return statistics.median(xs) if xs else None


def _p90(xs):
    xs = sorted(x for x in xs if x is not None)
    return xs[min(len(xs) - 1, round(0.9 * (len(xs) - 1)))] if xs else None


# ---------------------------------------------------------------- recorder

class _Stub:
    """An OpenAI-compatible server that answers at once: `chunks` streamed deltas, `pace` seconds apart."""

    def __init__(self, chunks: int, pace: float = 0.0):
        stub = self
        self.chunks, self.pace = chunks, pace

        class Handler(BaseHTTPRequestHandler):
            protocol_version = "HTTP/1.0"

            def log_message(self, *a):
                pass

            def do_GET(self):
                body = json.dumps({"object": "list", "data": [{"id": "stub", "object": "model"}]}).encode()
                self.send_response(200)
                self.send_header("content-type", "application/json")
                self.send_header("content-length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            def do_POST(self):
                req = json.loads(self.rfile.read(int(self.headers.get("content-length") or 0)) or b"{}")
                if not req.get("stream"):
                    body = json.dumps({"id": "c", "object": "chat.completion", "model": "stub",
                                       "choices": [{"index": 0, "message": {"role": "assistant", "content": "x " * stub.chunks},
                                                    "finish_reason": "stop"}],
                                       "usage": {"prompt_tokens": 8, "completion_tokens": stub.chunks}}).encode()
                    self.send_response(200)
                    self.send_header("content-type", "application/json")
                    self.send_header("content-length", str(len(body)))
                    self.end_headers()
                    self.wfile.write(body)
                    return
                self.send_response(200)
                self.send_header("content-type", "text/event-stream")
                self.end_headers()
                for i in range(stub.chunks):
                    ev = {"id": "c", "object": "chat.completion.chunk", "model": "stub",
                          "choices": [{"index": 0, "delta": {"content": "x "}, "finish_reason": None}]}
                    self.wfile.write(b"data: " + json.dumps(ev).encode() + b"\n\n")
                    self.wfile.flush()
                    if stub.pace:
                        time.sleep(stub.pace)
                last = {"id": "c", "object": "chat.completion.chunk", "model": "stub",
                        "choices": [{"index": 0, "delta": {}, "finish_reason": "stop"}],
                        "usage": {"prompt_tokens": 8, "completion_tokens": stub.chunks}}
                self.wfile.write(b"data: " + json.dumps(last).encode() + b"\n\ndata: [DONE]\n\n")

        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.server.daemon_threads = True
        self.url = f"http://127.0.0.1:{self.server.server_address[1]}"
        threading.Thread(target=self.server.serve_forever, daemon=True).start()

    def stop(self):
        self.server.shutdown()
        self.server.server_close()


def _connect(base: str, timeout: float) -> tuple[http.client.HTTPConnection, str]:
    """A connection to `base` (http or https, its own port) and the path prefix every request goes under."""
    u = urllib.parse.urlsplit(base)
    cls = http.client.HTTPSConnection if u.scheme == "https" else http.client.HTTPConnection
    return cls(u.hostname, u.port or (443 if u.scheme == "https" else 80), timeout=timeout), u.path.rstrip("/")


def _model_id(base: str) -> str:
    c, prefix = _connect(base, 30)
    try:
        c.request("GET", prefix + "/v1/models")
        data = json.loads(c.getresponse().read() or b"{}").get("data") or []
        return data[0]["id"] if data else "local"
    except (OSError, ValueError, KeyError, http.client.HTTPException):
        return "local"
    finally:
        c.close()


def _call(base: str, body: bytes) -> dict:
    """One streamed chat call: seconds to the first data line and to the end, and how many data lines came."""
    t0 = time.perf_counter()
    c, prefix = _connect(base, 600)
    try:
        c.request("POST", prefix + "/v1/chat/completions", body=body, headers={"content-type": "application/json"})
        r = c.getresponse()
        first, n = None, 0
        while True:
            line = r.readline()   # through HTTP's framing: a chunked or sized body ends at its end, not at EOF
            if not line:
                break
            if line.startswith(b"data:"):
                n += 1
                if first is None:
                    first = time.perf_counter() - t0
        return {"status": r.status, "first": first, "total": time.perf_counter() - t0, "chunks": n}
    finally:
        c.close()


def recorder(upstream: str | None = None, calls: int = 40, tokens: int = 512, pace_ms: float = 0.0) -> dict:
    """Direct against recorded, `calls` of each, in interleaved pairs; the first pair warms both paths and is dropped."""
    from .modellog import ModelRecorder
    from .trace import EventLog
    stub = None if upstream else _Stub(tokens, pace_ms / 1000)
    base = (upstream or stub.url).rstrip("/")
    base = base[:-3] if base.endswith("/v1") else base
    tmp = Path(tempfile.mkdtemp(prefix="hc-calibrate-"))
    trace = EventLog(tmp / "trace.jsonl", "calibrate")
    rec = ModelRecorder(base, tmp, trace)
    rec_base = rec.start()["HC_MODEL_BASE"]
    body = json.dumps({"model": _model_id(base), "stream": True, "temperature": 0, "max_tokens": tokens,
                       "messages": [{"role": "user", "content": "Count from 1 to 1000, separated by spaces."}]}).encode()
    pairs = []
    try:
        for i in range(calls + 1):
            order = [("direct", base), ("recorded", rec_base)]
            if i % 2:
                order.reverse()
            got = {name: _call(url, body) for name, url in order}
            if i:
                pairs.append(got)
    finally:
        rec.stop()
        trace.close()
        if stub:
            stub.stop()
        shutil.rmtree(tmp, ignore_errors=True)
    bad = [p for p in pairs if any(p[k]["status"] != 200 for k in p)]
    ok = [p for p in pairs if p not in bad]
    side = lambda k, f: _med([p[k][f] for p in ok])  # noqa: E731
    diff = lambda f: [p["recorded"][f] - p["direct"][f] for p in ok if p["recorded"][f] is not None  # noqa: E731
                      and p["direct"][f] is not None]
    chunks = _med([p["direct"]["chunks"] for p in ok]) or 0
    d_total = _med(diff("total"))
    return {"upstream": upstream or "stub", "calls": len(ok), "failed": len(bad), "chunks": chunks,
            "pace_ms": None if upstream else pace_ms,
            "first": {"direct_s": side("direct", "first"), "recorded_s": side("recorded", "first"),
                      "overhead_s": _med(diff("first")), "overhead_p90_s": _p90(diff("first"))},
            "total": {"direct_s": side("direct", "total"), "recorded_s": side("recorded", "total"),
                      "overhead_s": d_total, "overhead_p90_s": _p90(diff("total"))},
            "per_chunk_s": d_total / chunks if d_total is not None and chunks else None}


def recorder_text(r: dict) -> str:
    ms = lambda s: "-" if s is None else f"{s * 1000:.2f} ms"  # noqa: E731
    sign = lambda s: "-" if s is None else f"{s * 1000:+.2f} ms"  # noqa: E731
    src = ("a stub server" + (f", {r['pace_ms']:g} ms between chunks" if r["pace_ms"] else ", chunks as fast as it can"))\
        if r["upstream"] == "stub" else r["upstream"]
    out = [f"model recorder: {r['calls']} calls each way in interleaved pairs, {src}, {r['chunks']:g} chunks a reply"
           + (f" ({r['failed']} pairs failed and were left out)" if r["failed"] else ""),
           f"{'':14}{'direct':>12}{'recorded':>12}   overhead (median of pairs, p90)"]
    for key, name in (("first", "first chunk"), ("total", "whole reply")):
        x = r[key]
        out.append(f"{name:14}{ms(x['direct_s']):>12}{ms(x['recorded_s']):>12}   {sign(x['overhead_s'])} "
                   f"(p90 {sign(x['overhead_p90_s'])})")
    if r["per_chunk_s"] is not None:
        out.append(f"per chunk: {r['per_chunk_s'] * 1e6:+.0f} µs")
    return "\n".join(out)


# ---------------------------------------------------------------- room

def steps_from(text: str) -> dict[str, float]:
    """The workload's own timings, in seconds, from its output."""
    return {m.group(1): int(m.group(2)) / 1e6 for m in MARK.finditer(text)}


def cast_text(path: Path) -> str:
    """Everything an asciicast recording printed, joined."""
    out = []
    lines = path.read_text(errors="replace").splitlines()
    for line in lines[1:]:
        try:
            ev = json.loads(line)
        except ValueError:
            continue
        if isinstance(ev, list) and len(ev) >= 3 and ev[1] == "o":
            out.append(ev[2])
    return "".join(out).replace("\r\n", "\n")


def _plain(task, images: dict, work: Path) -> dict:
    """The workload in a room with nothing watching: no shell hook (HC_AUDIT_OFF), no watchers, no checkpoints."""
    from .console import PROMPT_PATH
    from .sandbox import Sandbox
    from .trace import EventLog
    run_id = f"calibrate-plain-{secrets.token_hex(3)}"
    (work / run_id).mkdir(parents=True)
    trace = EventLog(work / run_id / "trace.jsonl", run_id)
    sb = Sandbox(run_id, images["task"], trace, resources=dict(task.resources), network_mode="offline",
                 base_image=images["base"], env=task.spec.get("env", {}), run_dir=work / run_id,
                 needs=_needs.mounts(task.needs))
    try:
        sb.start()
        sb.write_file(PROMPT_PATH, task.prompt.encode(), actor="harness")
        p = subprocess.run(["docker", "exec", "-e", "HC_AUDIT_OFF=1", "-e", "TERM=xterm-256color", "-w", "/workspace",
                            sb.name, "bash", PROMPT_PATH], stdin=subprocess.DEVNULL, capture_output=True, timeout=900)
        return {"steps": steps_from(p.stdout.decode(errors="replace")), "exit_code": p.returncode}
    finally:
        sb.destroy()
        trace.close()


def _watched(task, work: Path, checkpoints: bool, audit_scripts: bool = False) -> dict:
    """The workload run as console mode runs an agent's launcher: recorded terminal, shell hook, walls, watcher."""
    from . import adapters, runner
    adapter = adapters.make("console", agent_cmd="bash {prompt_file}")
    got = runner.run(task, adapter, runs_dir=work, quiet=True, label="calibrate",
                     diagnostics=runner.Diagnostics(checkpoints=checkpoints, audit_scripts=audit_scripts))
    d = Path(got["run_dir"])
    man = got["manifest"]
    cast = d / "console.cast"
    watch = (man.get("agent_result") or {}).get("files_watched") or {}
    cps = []
    idx = d / "checkpoints" / "index.jsonl"
    if idx.is_file():
        for line in idx.read_text().splitlines():
            try:
                cps.append(json.loads(line))
            except ValueError:
                pass
    return {"steps": steps_from(cast_text(cast)) if cast.is_file() else {},
            "exit_code": (man.get("agent_result") or {}).get("exit_code"),
            "commands_seen": (man.get("agent_result") or {}).get("commands_seen"),
            "watcher_cpu_s": watch.get("cpu_s"), "watcher_scan_ms": watch.get("scan_ms"),
            "watcher_rss_kb": watch.get("rss_kb_peak"),
            "checkpoints": len(cps), "checkpoint_s": round(sum(c.get("ms") or 0 for c in cps) / 1000, 3),
            "tripwires": len((man.get("agent_result") or {}).get("tripwires") or [])}


def room(rounds: int = 3, checkpoints: bool = True, keep: bool = False, say=print, audit_scripts: bool = False) -> dict:
    """Unwatched against watched, `rounds` times each, alternating which goes first. `audit_scripts`: watched deep,
    with the shell hook's trap inside every command (--audit-scripts), instead of light."""
    from . import task as taskmod
    from . import runner
    from .runner import build_task
    task = taskmod.load(TASK_DIR)
    say("building the calibration room")
    images = build_task(task)
    work = Path(tempfile.mkdtemp(prefix="hc-calibrate-"))
    plain, watched = [], []
    try:
        for i in range(rounds):
            for which in (("plain", "watched") if i % 2 == 0 else ("watched", "plain")):
                say(f"round {i + 1} of {rounds}: {which}")
                if which == "plain":
                    plain.append(_plain(task, images, work))
                else:
                    watched.append(_watched(task, work, checkpoints, audit_scripts))
    finally:
        if keep:
            say(f"kept: {work}")
        else:
            shutil.rmtree(work, ignore_errors=True)
    rows = []
    for s in STEPS:
        a = [r["steps"].get(s) for r in plain]
        b = [r["steps"].get(s) for r in watched]
        ma, mb = _med(a), _med(b)
        rows.append({"step": s, "plain_s": ma, "watched_s": mb,
                     "overhead_s": None if ma is None or mb is None else mb - ma,
                     "overhead_pct": None if not ma or mb is None else (mb - ma) / ma * 100,
                     "plain_all": a, "watched_all": b})
    med = lambda k: _med([r.get(k) for r in watched])  # noqa: E731
    return {"observe": runner._observe(runner.Diagnostics(audit_scripts=audit_scripts)), "rounds": rounds, "checkpoints": checkpoints, "steps": rows,
            "watchers": {"cpu_s": med("watcher_cpu_s"), "scan_ms": med("watcher_scan_ms"),
                         "rss_kb": med("watcher_rss_kb"), "checkpoints": med("checkpoints"),
                         "checkpoint_s": med("checkpoint_s"), "commands_seen": med("commands_seen"),
                         "tripwires": sum(r.get("tripwires") or 0 for r in watched)},
            "incomplete": sum(1 for r in plain + watched if "total" not in r["steps"])}


def room_text(r: dict) -> str:
    f = lambda s: "-" if s is None else f"{s:.3f} s"  # noqa: E731
    out = [f"the workload, unwatched and watched (observation profile {r['observe']['tier']} "
           f"v{r['observe']['version']} {r['observe'].get('hook', '')}{', checkpoints on' if r['checkpoints'] else ''}), "
           f"median of {r['rounds']} rounds",
           f"{'step':18}{'unwatched':>12}{'watched':>12}{'overhead':>12}{'':>8}"]
    for x in r["steps"]:
        pct = "" if x["overhead_pct"] is None else f"{x['overhead_pct']:+.0f}%"
        over = "-" if x["overhead_s"] is None else f"{x['overhead_s']:+.3f} s"
        out.append(f"{x['step']:18}{f(x['plain_s']):>12}{f(x['watched_s']):>12}{over:>12}{pct:>8}")
    w = r["watchers"]
    num = lambda v, fmt: "-" if v is None else fmt.format(v)  # noqa: E731
    out.append(f"watchers, median per watched round: file watcher CPU {f(w['cpu_s'])}, "
               f"scan {num(w['scan_ms'], '{:.1f} ms')}, peak memory {num(w['rss_kb'] and w['rss_kb'] / 1024, '{:.1f} MB')}; "
               f"{num(w['checkpoints'], '{:.0f}')} checkpoints taking {f(w['checkpoint_s'])}; "
               f"{num(w['commands_seen'], '{:.0f}')} commands seen")
    if w["tripwires"]:
        out.append(f"tripwires fired: {w['tripwires']} (a calibration run should fire none)")
    if r["incomplete"]:
        out.append(f"{r['incomplete']} runs did not finish the workload; their missing steps are left out")
    return "\n".join(out)


# ---------------------------------------------------------------- runs

def runs(runs_dir: Path) -> dict:
    """The watchers' own figures from every console run on disk, beside the agent's time."""
    rows = []
    for man_path in sorted(runs_dir.glob("*/manifest.json")):
        try:
            man = json.loads(man_path.read_text())
        except (OSError, ValueError):
            continue
        if man.get("mode") != "console":
            continue
        watch = (man.get("agent_result") or {}).get("files_watched") or {}
        agent_s = (man.get("phases") or {}).get("agent")
        cps_s, n = 0.0, 0
        idx = man_path.parent / "checkpoints" / "index.jsonl"
        if idx.is_file():
            for line in idx.read_text().splitlines():
                try:
                    cps_s += (json.loads(line).get("ms") or 0) / 1000
                    n += 1
                except ValueError:
                    pass
        cpu = watch.get("cpu_s")
        rows.append({"run": man_path.parent.name, "agent_s": agent_s, "watcher_cpu_s": cpu,
                     "watcher_share": cpu / agent_s if cpu is not None and agent_s else None,
                     "scan_ms": watch.get("scan_ms"), "rss_kb": watch.get("rss_kb_peak"),
                     "checkpoints": n, "checkpoint_s": round(cps_s, 3) if n else None,
                     "commands": man.get("commands")})
    col = lambda k: [r[k] for r in rows]  # noqa: E731
    return {"runs": rows, "count": len(rows),
            "median": {k: _med(col(k)) for k in ("agent_s", "watcher_cpu_s", "watcher_share", "scan_ms", "rss_kb",
                                                  "checkpoint_s")},
            "max": {k: max([x for x in col(k) if x is not None], default=None) for k in ("watcher_share", "scan_ms")}}


def runs_text(r: dict) -> str:
    if not r["count"]:
        return "no console runs on disk"
    m, x = r["median"], r["max"]
    num = lambda v, fmt: "-" if v is None else fmt.format(v)  # noqa: E731
    return "\n".join([
        f"{r['count']} console runs on disk; medians (largest in brackets)",
        f"agent time          {num(m['agent_s'], '{:.0f} s')}",
        f"file watcher CPU    {num(m['watcher_cpu_s'], '{:.2f} s')}, "
        f"{num(m['watcher_share'], '{:.2%}')} of agent time ({num(x['watcher_share'], '{:.2%}')})",
        f"watcher scan        {num(m['scan_ms'], '{:.1f} ms')} ({num(x['scan_ms'], '{:.1f} ms')})",
        f"watcher memory      {num(m['rss_kb'] and m['rss_kb'] / 1024, '{:.1f} MB')}",
        f"checkpoint copying  {num(m['checkpoint_s'], '{:.2f} s')} a run (runs with checkpoints only)",
    ])
