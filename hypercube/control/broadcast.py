"""The global event stream's one shared loop.

Every browser tab on `GET /api/stream` used to poll the whole runs folder on its own, every second. Now one task,
alive only while a client is connected, works out what changed and hands the same events to every client. Each client
gets its own `hello` with the full current state when it connects, then the deltas (`hold`, `campaign`, `report`,
`run`, `pulse`: see docs/control-room.md, "Global events").

A quiet tick is cheap. It does not list or stat the finished runs: it looks at the live runs, at folders that have
appeared since the last look (the runs folder's modification time says when to list it), at the campaign files and
the hold file, and at the status file of each report. The campaigns are asked for only when one of those moved.
"""

from __future__ import annotations

import asyncio
import json
import os
import time
from pathlib import Path

from ..metrics import command_kind
from .live import Tail
from .store import NotFound, Store

GRACE = 120.0      # seconds a new folder is looked at while it is not yet a run (live.json is written a moment later)
QUEUE = 2000       # events a client may fall behind by before it is dropped (it reconnects and gets a fresh hello)


def _mtime(path: Path) -> int:
    try:
        return path.stat().st_mtime_ns
    except OSError:
        return 0


def _dump(x) -> str:
    return json.dumps(x, sort_keys=True, default=str)


class Client:
    def __init__(self):
        self.queue: asyncio.Queue = asyncio.Queue(QUEUE)
        self.dropped = False


class _Watch:
    """What the polling thread knows between ticks. A fresh one for every time the loop starts up."""

    def __init__(self, store: Store, campaigns, reports):
        self.store, self.campaigns, self.reports = store, campaigns, reports
        self.runs_m = 0
        self.seen: set[str] = set()
        self.watch: dict[str, float] = {}      # new folders not yet runs -> until when to keep looking
        self.live: set[str] = set()
        self.tails: dict[str, Tail] = {}
        self.camp_sig: tuple | None = None
        self.reports_seen: dict[str, tuple[int, tuple]] = {}
        self.reports_prev: dict | None = None

    # ---- signals
    def _folders(self) -> set[str]:
        try:
            return {e.name for e in os.scandir(self.store.runs_dir)
                    if e.is_dir() and not e.name.startswith(("_", "."))}
        except OSError:
            return set()

    def _campaign_sig(self) -> tuple:
        c = self.campaigns
        try:
            ids = c._ids()
        except OSError:
            ids = []
        return (_mtime(c.dir), _mtime(c._hold_path()), tuple((i, _mtime(c._path(i))) for i in ids),
                tuple(sorted((k, v) for k, v in getattr(c, "_model_seen", {}).items())))

    def report_states(self) -> dict:
        d = self.reports.dir
        out = {}
        try:
            entries = [e.name for e in os.scandir(d) if e.is_dir()]
        except OSError:
            return out
        for name in entries:
            m = _mtime(d / name / "status.json")
            hit = self.reports_seen.get(name)
            if not hit or hit[0] != m:
                st = self.reports.status(name)
                hit = (m, (st.get("state"), st.get("note")))
                self.reports_seen[name] = hit
            if hit[1][0] not in (None, "none"):
                out[name] = hit[1]
        return out

    # ---- the first look, and every look after
    def prime(self) -> dict:
        cs = self.campaigns.list()
        live = self.store.runs(live=True)
        hold = self.campaigns.hold()
        self.live = {r["run_id"] for r in live}
        self.seen = self._folders()
        self.runs_m = _mtime(self.store.runs_dir)
        self.camp_sig = self._campaign_sig()
        self.reports_prev = self.report_states()
        for rid in self.live:
            self._tail(rid)
        return {"cs": cs, "hold": hold, "live": {r["run_id"]: r for r in live}, "finished": [],
                "reports": self.reports_prev, "pulses": {}}

    def _tail(self, rid: str) -> None:
        if rid in self.tails:
            return
        p = self.store.runs_dir / rid / "trace.jsonl"
        t = Tail(p)
        try:
            t.pos = p.stat().st_size      # what came before is history, not news
        except OSError:
            pass
        self.tails[rid] = t

    def poll(self) -> dict:
        store, now = self.store, time.time()
        dirty = False
        m = _mtime(store.runs_dir)
        if m != self.runs_m:
            self.runs_m = m
            names = self._folders()
            for n in names - self.seen:
                self.watch[n] = now + GRACE
            self.seen = names
            dirty = True
        live, finished = {}, []
        for rid in sorted(self.live | set(self.watch)):
            try:
                s = store.summary(rid)
            except NotFound:      # not a run yet, or gone
                s = None
            if s and s["live"]:
                live[rid] = s
                self.watch.pop(rid, None)
            elif s:
                if rid in self.live:
                    finished.append(s)
                self.watch.pop(rid, None)
                dirty = True
            elif rid in self.live:
                dirty = True
            elif self.watch.get(rid, 0) < now:
                self.watch.pop(rid, None)
        if set(live) != self.live:
            dirty = True
        for rid in set(self.tails) - set(live):
            del self.tails[rid]
        self.live = set(live)
        pulses = {}
        for rid, s in live.items():
            self._tail(rid)
            ps = []
            for e in self.tails[rid].read():
                if e.get("kind") == "exec.end" and e.get("source") in ("agent", "reference"):
                    d = e.get("data") or {}
                    ps.append({"type": "pulse", "run_id": rid, "task": s["task"], "ts": e.get("ts"),
                               "kind": command_kind(d.get("cmd", "")), "exit_code": d.get("exit_code")})
            if ps:
                pulses[rid] = ps
        reports = self.report_states()
        if reports != self.reports_prev:
            self.reports_prev = reports
            dirty = True
        sig = self._campaign_sig()
        out = {"cs": None, "hold": None, "live": live, "finished": finished, "reports": reports, "pulses": pulses}
        if dirty or sig != self.camp_sig:
            self.camp_sig = sig
            out["cs"], out["hold"] = self.campaigns.list(), self.campaigns.hold()
        return out


class Broadcaster:
    """One loop for every connected client. `subscribe` returns the client and its `hello`; events then arrive on
    `client.queue`. The loop starts with the first client and stops with the last."""

    def __init__(self, store: Store, campaigns, reports, interval: float = 1.0):
        self.store, self.campaigns, self.reports, self.interval = store, campaigns, reports, interval
        self.clients: set[Client] = set()
        self._task: asyncio.Task | None = None
        self._primed: asyncio.Event | None = None
        self._error: BaseException | None = None
        self._reset()

    def _reset(self) -> None:
        self.cs: list[dict] = []
        self.hold: dict = {}
        self.sent_c: dict[str, str] = {}
        self.sent_r: dict[str, str] = {}
        self.live: dict[str, dict] = {}
        self.sent_p: dict = {}
        self.sent_h = ""
        self._watch: _Watch | None = None

    # ---- clients
    async def subscribe(self) -> tuple[Client, dict]:
        if self._task is None:
            self._reset()
            self._error, self._primed = None, asyncio.Event()
            self._watch = _Watch(self.store, self.campaigns, self.reports)
            self._task = asyncio.create_task(self._run(self._watch, self._primed))
        primed = self._primed
        await primed.wait()
        if self._error is not None:
            err = self._error
            self._task = None
            raise err
        client = Client()
        self.clients.add(client)
        return client, self.hello()

    def unsubscribe(self, client: Client) -> None:
        self.clients.discard(client)
        if not self.clients and self._task is not None:
            self._task.cancel()
            self._task = None
            self._reset()

    def hello(self) -> dict:
        live = sorted(self.live.values(), key=lambda r: r["started_ts"] or 0, reverse=True)
        return {"type": "hello", "campaigns": self.cs, "live": live, "hold": self.hold, "now": time.time()}

    # ---- the loop
    async def _run(self, watch: _Watch, primed: asyncio.Event) -> None:
        try:
            first = await asyncio.to_thread(watch.prime)
            self._apply(first, initial=True)
        except Exception as e:
            self._error = e
            primed.set()
            return
        primed.set()
        while True:
            await asyncio.sleep(self.interval)
            try:
                await self.tick(watch)
            except asyncio.CancelledError:
                raise
            except Exception:    # never let one bad folder stop the clock
                pass

    async def tick(self, watch: _Watch | None = None) -> None:
        """One look at the cube, and the events it led to, to every client."""
        watch = watch or self._watch
        got = await asyncio.to_thread(watch.poll)
        if watch is self._watch:      # not if everyone left while the look was under way
            self._apply(got)

    def _apply(self, got: dict, initial: bool = False) -> None:
        out: list[dict] = []
        if got["hold"] is not None:
            self.hold = got["hold"]
            if not initial and _dump(self.hold) != self.sent_h:
                out.append({"type": "hold", **self.hold})
            self.sent_h = _dump(self.hold)
        if got["cs"] is not None:
            self.cs = got["cs"]
            for c in got["cs"]:
                j = _dump(c)
                if self.sent_c.get(c["id"]) != j:
                    self.sent_c[c["id"]] = j
                    if not initial:
                        out.append({"type": "campaign", **c})
        for key, (state, note) in got["reports"].items():
            if self.sent_p.get(key) != (state, note):
                self.sent_p[key] = (state, note)
                if not initial:
                    out.append({"type": "report", "key": key, "state": state, "note": note})
        for s in got["finished"]:
            self.sent_r.pop(s["run_id"], None)
            self.live.pop(s["run_id"], None)
            out.append({"type": "run", **s})
        for rid in [rid for rid in self.live if rid not in got["live"]]:     # gone without a summary
            self.live.pop(rid)
            self.sent_r.pop(rid, None)
        for rid, r in got["live"].items():
            self.live[rid] = r
            j = _dump(r)
            if self.sent_r.get(rid) != j:
                self.sent_r[rid] = j
                if not initial:
                    out.append({"type": "run", **r})
            out.extend(got["pulses"].get(rid, []))
        for ev in out:
            for c in list(self.clients):
                try:
                    c.queue.put_nowait(ev)
                except asyncio.QueueFull:     # too slow to keep up: let it reconnect and start from a fresh hello
                    c.dropped = True
                    self.clients.discard(c)
