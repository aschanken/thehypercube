"""The control room's HTTP server: a JSON API over the runs folder, two event streams, and the static interface.

    hypercube serve            # http://127.0.0.1:7480
"""

from __future__ import annotations

import asyncio
import contextlib
import json
import os
import re
import time
from pathlib import Path
from urllib.parse import urlsplit

from fastapi import Body, FastAPI, HTTPException, Request
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse, PlainTextResponse, RedirectResponse, Response, StreamingResponse

from .. import __version__
from .. import rooms as roomsmod
from .. import pausing
from ..config import settings
from . import access as accessmod
from . import compare as comparemod
from . import field as fieldmod
from . import claude as claudemod
from . import diagnostics
from .auth import COOKIE, SESSION_DAYS, Auth
from .broadcast import Broadcaster
from .campaigns import Campaigns, ConfigError, Refused
from .experiments import Experiments
from .forecast import forecast
from .live import RunFeed
from .operator import Operators, sdk_brain
from . import preset_routes
from . import room_routes
from . import agent_routes
from .presets import Presets
from .reports import Reports, key_for
from .store import NotFound, Store, mask
from . import warden as wardenmod
from . import reader as readermod

STATIC = Path(__file__).parent / "static"
TAPES_AT_ONCE = 80
OPEN_PATHS = ("/api/session", "/api/login", "/login")
PLACEHOLDER = """<!doctype html><meta charset="utf-8"><title>TheHypercube</title>
<body style="font:16px/1.5 system-ui;background:#0c0d10;color:#d8dae0;max-width:40rem;margin:15vh auto;padding:0 1rem">
<h1 style="font-weight:600">TheHypercube control room</h1>
<p>The server is running, but the interface files are not installed in <code>hypercube/control/static/</code>.</p>
<p>The API is at <a style="color:#9ab" href="/api/session">/api/session</a>.</p>"""


class StripPrefix:
    """Lets the control room live under a path (`/hypercube`) behind a proxy, whether or not the proxy removes
    the prefix before passing requests on."""

    def __init__(self, app, prefix: str = ""):
        self.app, self.prefix = app, prefix.rstrip("/")

    async def __call__(self, scope, receive, send):
        if self.prefix and scope["type"] == "http":
            path = scope["path"]
            if path == self.prefix:   # the page addresses everything relative to itself, so it needs the slash
                query = scope.get("query_string") or b""
                await send({"type": "http.response.start", "status": 307,
                            "headers": [(b"location", (self.prefix + "/").encode() + (b"?" + query if query else b""))]})
                await send({"type": "http.response.body", "body": b""})
                return
            if path.startswith(self.prefix + "/"):
                rest = path[len(self.prefix):] or "/"
                scope = {**scope, "path": rest, "raw_path": rest.encode()}
        await self.app(scope, receive, send)


def clean_base(base: str | None) -> str:
    base = "/" + (base or "").strip().strip("/")
    if base != "/" and not re.fullmatch(r"(/[A-Za-z0-9._~-]+)+", base):
        raise ValueError(f"not a usable path: {base!r}")
    return "" if base == "/" else base


def sse(event: dict) -> bytes:
    return f"event: {event['type']}\ndata: {json.dumps(event, ensure_ascii=False, default=str)}\n\n".encode()


def create_app(runs_dir: Path | None = None, tasks_dir: Path | None = None, auth: Auth | None = None,
               presets_path: Path | None = None, operator_brain=sdk_brain, warden_brain=wardenmod.sdk_brain,
               base_path: str = "", rooms_dir: Path | None = None) -> FastAPI:
    base = clean_base(base_path)
    store = Store(runs_dir, tasks_dir, Path(presets_path).parent / "subjects.json" if presets_path else None,
                  rooms_dir=rooms_dir)
    auth = auth or Auth()
    campaigns = Campaigns(store)
    experiments = Experiments(store, campaigns)   # paired A/B experiments: two campaigns run interleaved
    presets = Presets(presets_path)
    operators = Operators(store, presets, operator_brain)
    reports = Reports(store)
    writing: dict[str, asyncio.Task] = {}
    one_warden = asyncio.Lock()   # reports are written one at a time, so a backlog cannot start a crowd of Wardens

    def start_report(key: str, use_warden: bool = True) -> dict:
        """Write (or rewrite) a report in the background. One writer per report at a time."""
        task = writing.get(key)
        if task and not task.done():
            return reports.status(key)
        st = reports.set_status(key, "judging", "queued")
        use = use_warden and claudemod.status()["ready"]

        async def write():
            async with one_warden:
                await wardenmod.write_report(reports, key, warden_brain, use_warden=use)

        writing[key] = asyncio.create_task(write())
        return st

    reading: dict[str, dict] = {}   # campaign id -> {"state": "reading" | "done", "note": ...}: the thinking reader, in memory

    def start_reading(cid: str, then_report: bool = False) -> dict:
        """Have the thinking reader go through a campaign's attempts in the background, then (if asked) send the Warden."""
        cur = reading.get(cid)
        if cur and cur["state"] == "reading":
            return cur
        st = reading[cid] = {"state": "reading", "note": "queued"}
        if claudemod.status()["ready"] is False:
            st.update(state="done", note="Claude is not available to read with")
            return st

        async def go():
            try:
                ids = [r["run_id"] for r in reversed(await bg(store.runs, campaign=cid)) if not r["live"] and not r["lost"] and not r["stopped"]]
                got = await readermod.read_campaign(store, ids, diagnostics.thoughts, readermod.sdk_brain,
                                                    note=lambda m: st.update(note=m))
                st.update(state="done", note=f"read {got['read']} of {got['attempts']} attempts, {got['flags']} flagged")
            except Exception as e:
                st.update(state="done", note=f"the reader stopped: {type(e).__name__}")
            if then_report:
                start_report(cid)

        writing["read:" + cid] = asyncio.create_task(go())
        return st

    async def housekeeping():
        """Keeps the queue moving with no browser open, and sends the Warden in when a campaign ends."""
        while True:
            try:
                for c in await asyncio.to_thread(campaigns.list):
                    ended = c["status"] in ("done", "failed", "stopped") and c["progress"]["done"]
                    read = ended and (c["config"].get("reader") or {}).get("enabled") and not c.get("read")
                    report = ended and c["config"]["warden"]["enabled"] and not c.get("reported")
                    if read:                       # the reader goes first, so the report can carry what it flagged
                        await asyncio.to_thread(campaigns.mark, c["id"], read=time.time(), **({"reported": time.time()} if report else {}))
                        start_reading(c["id"], then_report=bool(report))
                    elif report:
                        await asyncio.to_thread(campaigns.mark, c["id"], reported=time.time())
                        start_report(c["id"])
                await asyncio.to_thread(finish_smokes)   # a preset's smoke run that ended completes its stamp
            except Exception:  # never let one bad folder stop the clock
                pass
            await asyncio.sleep(2.0)

    @contextlib.asynccontextmanager
    async def lifespan(app_: FastAPI):
        keeper = asyncio.create_task(housekeeping())
        yield
        keeper.cancel()
        for t in writing.values():
            t.cancel()

    app = FastAPI(title="TheHypercube control room", version=__version__, docs_url=None, redoc_url=None, lifespan=lifespan)
    app.state.store, app.state.auth, app.state.campaigns, app.state.presets = store, auth, campaigns, presets
    app.state.reports = reports

    def who(request: Request) -> dict | None:
        return auth.identify(request.client.host if request.client else None, request.headers, request.cookies)

    @app.middleware("http")
    async def gate(request: Request, call_next):
        path = request.url.path
        if request.method in ("POST", "PUT", "DELETE", "PATCH"):
            origin = request.headers.get("origin")  # a page on another site must not drive the cube
            ours = {request.headers.get("host"), request.headers.get("x-forwarded-host")}   # a proxy may pass either
            if origin and urlsplit(origin).netloc not in ours:
                return JSONResponse({"error": "cross-site request refused"}, status_code=403)
        if path.startswith("/api/") and path not in OPEN_PATHS and not who(request):
            return JSONResponse({"error": "sign in first"}, status_code=401)
        response = await call_next(request)
        if path.startswith("/api/"):
            response.headers["Cache-Control"] = "no-store"
        return response

    @app.exception_handler(NotFound)
    async def not_found(request: Request, exc: NotFound):
        return JSONResponse({"error": f"not found: {exc.args[0]}"}, status_code=404)

    @app.exception_handler(KeyError)
    async def missing(request: Request, exc: KeyError):
        return JSONResponse({"error": f"not found: {exc.args[0]}"}, status_code=404)

    @app.exception_handler(Refused)
    async def refused(request: Request, exc: Refused):
        return JSONResponse({"error": str(exc), "detail": str(exc)}, status_code=409)

    @app.exception_handler(ConfigError)
    async def bad_config(request: Request, exc: ConfigError):
        return JSONResponse({"error": "the launch config has problems", "fields": exc.errors}, status_code=422)

    async def bg(fn, *args, **kw):
        return await asyncio.to_thread(fn, *args, **kw)

    # ---------------- session ----------------
    @app.get("/api/session")
    async def session(request: Request):
        me = who(request)
        return {"signed_in": bool(me), "user": me and me["user"], "name": me and me["name"], "method": me and me["method"],
                "claude": claudemod.status() if me else None, "version": __version__, "base": base,
                "runs_dir": str(store.runs_dir) if me else None}

    @app.get("/api/claude")
    async def claude_get():
        return claudemod.status()

    @app.put("/api/claude")
    async def claude_put(request: Request):
        """{mode?: login|key|auto, api_key?, forget_key?}. The key is write-only: nothing ever returns it."""
        body = await request.json()
        try:
            await bg(accessmod.update, body.get("mode"), body.get("api_key"), bool(body.get("forget_key")))
        except ValueError as e:
            raise HTTPException(422, str(e))
        claudemod.reset()
        return claudemod.status()

    def _signed_in(response, user: str = "key"):
        response.set_cookie(COOKIE, auth.issue(user), max_age=SESSION_DAYS * 86400, httponly=True, samesite="lax", path="/")
        return response

    @app.get("/login")
    async def login_link(key: str = ""):
        if not auth.key_ok(key):
            return RedirectResponse("./?login=failed", status_code=303)   # relative: the room may live under a path
        return _signed_in(RedirectResponse("./", status_code=303))

    @app.post("/api/login")
    async def login(request: Request):
        body = await request.json()
        if not auth.key_ok((body or {}).get("key")):
            await asyncio.sleep(0.6)  # no fast guessing
            raise HTTPException(401, "that key does not open this door")
        return _signed_in(JSONResponse({"signed_in": True}))

    @app.post("/api/logout")
    async def logout():
        response = JSONResponse({"signed_in": False})
        response.delete_cookie(COOKIE, path="/")
        return response

    # ---------------- tasks, runs, subjects ----------------
    @app.get("/api/tasks")
    async def tasks():
        return await bg(store.tasks)

    @app.get("/api/tasks/{task_id}")
    async def task(task_id: str):
        return await bg(store.task, task_id)

    @app.get("/api/runs")
    async def runs(label: str | None = None, task: str | None = None, campaign: str | None = None,
                   live: bool | None = None, baselines: bool = True, limit: int | None = None):
        return await bg(store.runs, label=label, task=task, campaign=campaign, live=live, baselines=baselines, limit=limit)

    @app.get("/api/runs/{run_id}")
    async def run(run_id: str):
        return await bg(store.run, run_id)

    @app.get("/api/runs/{run_id}/field")
    async def run_field(run_id: str, against: str | None = None):
        """This attempt against the other graded attempts of its class (local or commercial) in the same room."""
        return await bg(fieldmod.field, store, run_id, against)

    @app.get("/api/classes")
    async def classes():
        """Every subject with the class its runs were given, and why."""
        seen = {}
        for s in await bg(store.runs, baselines=False):
            seen.setdefault(s["who"]["key"], {**s["provider"], "key": s["who"]["key"], "name": s["who"]["name"], "runs": 0})["runs"] += 1
        return sorted(seen.values(), key=lambda x: x["key"])

    @app.put("/api/classes/{key:path}")
    async def set_class(key: str, body: dict = Body(...)):
        """Correct a subject's class by hand: {"class": "local" | "commercial" | null}; null returns it to what the
        runs themselves say. The key is the subject's (harness/model/setup)."""
        try:
            await bg(store.classes.put, key, body.get("class"))
        except ValueError as e:
            raise HTTPException(422, str(e))
        return {"key": key, "class": body.get("class")}

    @app.get("/api/runs/{run_id}/context")
    async def run_context(run_id: str, calls: bool = True):
        """From the run's model log: context by category per call, prefix breaks, tool-call failures
        (hypercube/context.py)."""
        from .. import context as contextmod
        return mask(await bg(contextmod.analyze, store.run_dir(run_id), calls))

    @app.get("/api/runs/{run_id}/steps")
    async def steps(run_id: str, withhold: bool = False):
        return await bg(store.steps, run_id, withhold)

    @app.get("/api/runs/{run_id}/tape")
    async def tape(run_id: str):
        return await bg(store.tape, run_id)

    @app.get("/api/runs/{run_id}/console")
    async def console(run_id: str):
        return await bg(store.console, run_id)

    @app.get("/api/runs/{run_id}/console.cast")
    async def console_cast(run_id: str):
        return PlainTextResponse(await bg(store.console_cast, run_id), media_type="application/x-asciicast",
                                 headers={"Cache-Control": "no-store"})

    @app.get("/api/runs/{run_id}/console/stream")
    async def console_stream(run_id: str, request: Request):
        """A console that is still being recorded, as the event stream asciinema's player follows: the screen so
        far, then each new piece of output, then `done` when the terminal closes."""
        first = await bg(store.console_tail, run_id)

        async def gen():
            part = first
            head = {"cols": part["cols"], "rows": part["rows"], "time": part["t"], "init": "".join(e[2] for e in part["events"])}
            yield f"data: {json.dumps(head)}\n\n"
            idle = 0.0
            while not await request.is_disconnected():
                if part["ended"]:
                    yield "event: done\ndata: {}\n\n"
                    return
                await asyncio.sleep(0.25)
                nxt = await bg(store.console_tail, run_id, part["offset"], part["t"])
                for e in nxt["events"]:
                    yield f"data: {json.dumps(e)}\n\n"
                idle = 0.0 if nxt["events"] else idle + 0.25
                if idle >= 15:
                    idle = 0.0
                    yield ": still here\n\n"
                part = nxt
        return stream(gen())

    @app.get("/api/runs/{run_id}/output")
    async def run_output(run_id: str):
        return await bg(store.output, run_id)

    @app.get("/api/runs/{run_id}/output/files/{path:path}")
    async def run_output_file(run_id: str, path: str, request: Request, diff: bool = False):
        """One file the run left. A page is served so that it can run, but boxed in: no access to this server's
        own pages or data, and nothing loadable from outside the run's own files."""
        data, ctype = await bg(store.output_file, run_id, path, diff)
        host = request.headers.get("x-forwarded-host") or request.headers.get("host") or ""
        scheme = request.headers.get("x-forwarded-proto") or request.url.scheme
        own = f"{scheme}://{host}{base}/api/runs/{run_id}/output/files/"
        return Response(data, media_type=ctype, headers={
            "Content-Security-Policy": f"sandbox allow-scripts; default-src 'unsafe-inline' 'unsafe-eval' data: blob: {own}; "
                                       "form-action 'none'; base-uri 'none'",
            "X-Content-Type-Options": "nosniff", "Cache-Control": "private, max-age=3600", "Referrer-Policy": "no-referrer"})

    @app.get("/api/runs/{run_id}/shots/{name}")
    async def shot(run_id: str, name: str):
        return FileResponse(store.shot_path(run_id, name), headers={"Cache-Control": "private, max-age=86400"})

    # ---------------- what a run kept: diagnostics, one model call, the bisect job ----------------
    bisects = diagnostics.Bisects()
    bisecting: dict[str, asyncio.Task] = {}

    @app.get("/api/runs/{run_id}/diagnostics")
    async def run_diagnostics(run_id: str, withhold: bool = False):
        return await bg(diagnostics.build, store, run_id, withhold, bisects.get(run_id))

    @app.get("/api/runs/{run_id}/model/{n}")
    async def run_model_call(run_id: str, n: int, withhold: bool = False):
        return await bg(diagnostics.model_call, store, run_id, n, withhold)

    @app.get("/api/runs/{run_id}/thoughts")
    async def run_thoughts(run_id: str, withhold: bool = False):
        """The subject's reasoning, call by call, on the console's clock (diagnostics.thoughts)."""
        return await bg(diagnostics.thoughts, store, run_id, withhold)

    @app.get("/api/runs/{run_id}/reading")
    async def run_reading(run_id: str):
        """What the thinking reader flagged in this attempt (reader.py), or null where it has not read it."""
        got = await bg(readermod.load, store, run_id)
        return {"reading": mask(got) if got else None}

    @app.get("/api/campaigns/{cid}/reading")
    async def campaign_reading(cid: str):
        return reading.get(cid) or {"state": "idle", "note": ""}

    @app.post("/api/campaigns/{cid}/reading")
    async def campaign_read(cid: str):
        """Read (or read again) a finished campaign's attempts with the thinking reader."""
        return start_reading(cid)

    @app.post("/api/runs/{run_id}/timeline")
    async def run_bisect(run_id: str):
        """Regrade a run at its checkpoints in the background (`hypercube timeline`); its state is in the diagnostics."""
        held = (await bg(campaigns.hold))["held"]
        why = await bg(bisects.refusal, store, held, run_id)
        if why:
            return JSONResponse({"error": why}, status_code=409)
        state = bisects.begin(run_id)
        bisecting[run_id] = asyncio.create_task(bg(bisects.run, store.run_dir(run_id), run_id))
        return state

    @app.get("/api/labels")
    async def labels():
        return await bg(store.labels)

    @app.get("/api/subjects")
    async def subjects_():
        def work():
            notes = {c["id"]: (c.get("config") or {}).get("notes") for c in campaigns.list()}
            return store.subjects(notes)
        return await bg(work)

    @app.get("/api/compare")
    async def compare_(a: str = "", b: str = ""):
        """Two arms of series, each one or more series ids (`sid`) separated by commas and pooled. See
        hypercube/control/compare.py."""
        arm_a, arm_b = ([x for x in dict.fromkeys(v.strip() for v in arm.split(",")) if x] for arm in (a, b))
        if not arm_a or not arm_b:
            raise HTTPException(422, "name at least one series for each arm: ?a=<sid,...>&b=<sid,...>")
        both = [x for x in arm_a if x in arm_b]
        if both:
            raise HTTPException(422, f"a series cannot be in both arms: {', '.join(both)}")

        def work():
            notes = {c["id"]: (c.get("config") or {}).get("notes") for c in campaigns.list()}
            out = comparemod.compare(store, arm_a, arm_b, notes)
            out["paired"] = experiments.paired_for(arm_a, arm_b)   # the two arms of one experiment: paired statistics
            return out
        try:
            return await bg(work)
        except comparemod.UnknownSeries as e:
            return JSONResponse({"error": f"no such series: {', '.join(e.ids)}", "unknown": e.ids}, status_code=404)

    @app.get("/api/subjects/names")
    async def subject_names():
        return await bg(store.names_table)

    @app.put("/api/subjects/names/{label}")
    async def subject_name_put(label: str, request: Request):
        try:
            store.names.put(label, await request.json())
        except ValueError as e:
            raise HTTPException(422, str(e))
        return await bg(store.names_table)

    @app.delete("/api/subjects/names/{label}")
    async def subject_name_drop(label: str):
        store.names.drop(label)
        return await bg(store.names_table)

    @app.get("/api/forecast")
    async def forecast_(tasks: str = "", label: str | None = None, repeat: int = 1, parallel: int = 1):
        ids = roomsmod.select(["all"], store.catalog()).ids if tasks in ("", "all") else [t for t in tasks.split(",") if t]
        return await bg(forecast, store, ids, label, max(1, repeat), max(1, parallel))

    # ---------------- campaigns ----------------
    @app.get("/api/campaigns")
    async def campaign_list():
        return await bg(campaigns.list)

    @app.post("/api/campaigns")
    async def campaign_create(request: Request):
        return await bg(campaigns.create, await request.json())

    @app.post("/api/campaigns/validate")
    async def campaign_validate(request: Request):
        from .campaigns import validate
        body = await request.json()
        from . import subjects as subjectsmod
        agent = body.get("agent") if isinstance(body, dict) and isinstance(body.get("agent"), dict) else {}
        got = subjectsmod.derive(str(body.get("label") or "") if isinstance(body, dict) else "", agent)
        read = {k: (None if got[k] == "unknown" else got[k]) for k in ("harness", "model", "setup")}
        try:
            return {"ok": True, "config": validate(body, store.catalog()), "fields": {}, "read": read}
        except ConfigError as e:
            return {"ok": False, "config": None, "fields": e.errors, "read": read}

    @app.get("/api/campaigns/{cid}")
    async def campaign_get(cid: str):
        return await bg(campaigns.get, cid)

    @app.get("/api/campaigns/{cid}/console")
    async def campaign_console(cid: str):
        return {"text": mask(await bg(campaigns.console, cid))}

    @app.post("/api/campaigns/{cid}/stop")
    async def campaign_stop(cid: str):
        return await bg(campaigns.stop, cid)

    @app.post("/api/campaigns/{cid}/next")
    async def campaign_next(cid: str):
        """Run next: move a queued campaign to the front of the queue. 409 when it is not queued."""
        return await bg(campaigns.next, cid)

    @app.post("/api/runs/{run_id}/call")
    async def run_call(run_id: str):
        """Call time on a live attempt in its agent phase: it stops as if its clock had run out and is graded as it
        stands. 409 when the run is not live, not in that phase, or already called."""
        d = await bg(store.run_dir, run_id)     # 404 for anything that is not a run folder, as for every run route
        why = await bg(pausing.call_time, d)
        if why:
            raise Refused(why)
        return {"run_id": run_id, "called": True}

    # ---------------- A/B experiments (hypercube/control/experiments.py) ----------------
    @app.get("/api/experiments")
    async def experiment_list():
        return await bg(experiments.list)

    @app.post("/api/experiments")
    async def experiment_create(request: Request):
        return await bg(experiments.create, await request.json())

    @app.get("/api/experiments/{eid}")
    async def experiment_get(eid: str):
        return await bg(experiments.get, eid)

    @app.post("/api/experiments/{eid}/stop")
    async def experiment_stop(eid: str):
        return await bg(experiments.stop, eid)

    # ---------------- holding the cube ----------------
    @app.get("/api/hold")
    async def hold_get():
        return await bg(campaigns.hold)

    @app.post("/api/pause")
    async def hold_pause(request: Request):
        body = await request.json() if (await request.body()) else {}
        return await bg(campaigns.pause, bool((body or {}).get("now")))

    @app.post("/api/resume")
    async def hold_resume():
        return await bg(campaigns.resume)

    # ---------------- presets (hypercube/control/preset_routes.py) ----------------
    finish_smokes = preset_routes.register(app, presets=presets, store=store, campaigns=campaigns)

    # ---------------- streams ----------------
    def stream(gen):
        return StreamingResponse(gen, media_type="text/event-stream",
                                 headers={"Cache-Control": "no-store", "X-Accel-Buffering": "no"})

    @app.get("/api/tapes")
    async def tapes(ids: str = ""):
        """Several tapes in one call: `?ids=a,b,c`, up to TAPES_AT_ONCE distinct ids. An id that is no run is left
        out of the answer; asking for more is refused rather than cut short in silence."""
        want = list(dict.fromkeys(x.strip() for x in ids.split(",") if x.strip()))
        if len(want) > TAPES_AT_ONCE:
            raise HTTPException(422, f"at most {TAPES_AT_ONCE} tapes at once, {len(want)} asked for")

        def read():
            out = {}
            for rid in want:
                try:
                    out[rid] = store.tape(rid)
                except (NotFound, OSError):
                    pass
            return out
        return await bg(read)

    @app.get("/api/runs/{run_id}/live")
    async def run_live(request: Request, run_id: str, replay: bool = False, speed: float = 8, start: float = 0):
        store.summary(run_id)  # 404 before the stream starts
        speed = min(64.0, max(0.25, speed))

        async def gen():
            feed = await bg(RunFeed, store, run_id)
            playing_back = replay and not store.summary(run_id)["live"]
            yield sse(await bg(feed.hello, playing_back, speed if playing_back else 1))
            if playing_back:
                events = await bg(feed.poll)
                clock = next((e["ts"] for e in events if e.get("ts")), None)
                caught_up = False
                for ev in events:
                    ts = ev.get("ts")
                    if not caught_up and (ev.get("t") or 0) >= start and (ev.get("t") is not None or not start):
                        caught_up = True   # everything before `start` arrives at once, unpaced
                        clock = ts - (ev["t"] - start) if ts and ev.get("t") is not None and start else ts or clock
                        yield sse({"type": "caught_up", "t": start})
                    if caught_up and ts and clock and ts > clock:
                        await asyncio.sleep(min((ts - clock) / speed, 2.5))  # long thinks are capped, not skipped silently
                        clock = ts
                    if await request.is_disconnected():
                        return
                    yield sse(ev)
                if not caught_up:
                    yield sse({"type": "caught_up", "t": start})
                return
            quiet, first = time.time(), True
            while True:
                events = await bg(feed.poll)
                for ev in events:
                    yield sse(ev)
                if first:   # what came before this line is history, not news
                    first = False
                    yield sse({"type": "caught_up"})
                if any(ev["type"] == "end" for ev in events) or await request.is_disconnected():
                    return
                if events:
                    quiet = time.time()
                elif time.time() - quiet > 15:
                    yield b": keep-alive\n\n"
                    quiet = time.time()
                await asyncio.sleep(0.4)

        return stream(gen())

    broadcaster = Broadcaster(store, campaigns, reports)
    app.state.broadcaster = broadcaster

    @app.get("/api/stream")
    async def global_stream(request: Request):
        """The whole cube: a `hello` with the current state, then the changes. One shared loop (broadcast.py) works
        out the changes for every client."""
        async def gen():
            client, hello = await broadcaster.subscribe()
            try:
                yield sse(hello)
                quiet = time.time()
                while not client.dropped and not await request.is_disconnected():
                    try:
                        ev = await asyncio.wait_for(client.queue.get(), 1.0)
                    except asyncio.TimeoutError:
                        if time.time() - quiet > 15:
                            yield b": keep-alive\n\n"
                            quiet = time.time()
                        continue
                    yield sse(ev)
                    quiet = time.time()
            finally:
                broadcaster.unsubscribe(client)

        return stream(gen())

    # ---------------- the Operator ----------------
    @app.post("/api/operator/{sid}")
    async def operator_say(sid: str, request: Request):
        body = await request.json()
        text = str((body or {}).get("text") or "").strip()
        if not text:
            raise HTTPException(422, "say something")
        if not (8 <= len(sid) <= 64 and sid.replace("-", "").isalnum()):
            raise HTTPException(422, "bad conversation id")
        session_ = await operators.get(sid)

        async def gen():
            async for ev in session_.say(text[:8000], (body or {}).get("form")):
                yield sse(mask(ev))

        return stream(gen())

    @app.delete("/api/operator/{sid}")
    async def operator_reset(sid: str):
        await operators.reset(sid)
        return {"reset": sid}

    # ---------------- reports ----------------
    @app.get("/api/reports")
    async def report_list():
        return await bg(reports.list)

    @app.post("/api/reports")
    async def report_write(request: Request):
        body = await request.json() or {}
        key = key_for(body.get("campaign"), body.get("label"))
        if not (await bg(reports.runs_for, key))[1]:
            raise HTTPException(422, "there are no finished runs to report on")
        return {"key": key, "status": start_report(key, use_warden=body.get("warden", True))}

    @app.get("/api/reports/{key}")
    async def report_get(key: str):
        status = await bg(reports.status, key)
        try:
            report = await bg(reports.load, key)
        except NotFound:
            if status["state"] == "none":
                raise
            report = None
        return {"key": key, "status": status, "report": report}

    @app.get("/api/reports/{key}/export")
    async def report_export(key: str):
        report = await bg(reports.load, key)
        template = STATIC / "report" / "index.html"
        if not template.is_file():
            raise HTTPException(503, "the report page is not installed")
        html = await bg(export_html, template.read_text(encoding="utf-8"), await bg(reports.export_images, report))
        name = re.sub(r"[^A-Za-z0-9._-]", "-", f"hypercube-report-{report.get('label')}-{key}") + ".html"
        return HTMLResponse(html, headers={"Content-Disposition": f'attachment; filename="{name}"'})

    room_routes.register(app, store, campaigns)   # the Dock's rooms: add, prove, inspect, uninstall, delete
    agent_routes.register(app, store, campaigns, presets)   # the Dock's agents: add, install, uninstall, delete

    # ---------------- the interface ----------------
    @app.get("/{path:path}")
    async def interface(path: str):
        if path.startswith("api/"):
            raise HTTPException(404)
        target = (STATIC / path).resolve()
        if path and target.is_file() and STATIC.resolve() in target.parents:
            # Pinned files (versioned libraries, fonts) may be kept; the interface's own code and styles are asked
            # after each time, so a pulled fix shows on the next load, not hours later from a browser's cache.
            pinned = path.startswith(("vendor/", "fonts/"))
            return FileResponse(target, headers={"Cache-Control": "public, max-age=604800" if pinned else "no-cache"})
        if path:   # views are #/hash routes of the one page, so any other path is a mistake, not a view
            raise HTTPException(404)
        if (STATIC / "index.html").is_file():
            page = (STATIC / "index.html").read_text(encoding="utf-8")
            if base:
                # A proxy that strips the prefix hides whether the address ended in a slash, so the page is told
                # where it lives instead of working it out from its own address.
                page = page.replace('<meta charset="utf-8">', f'<meta charset="utf-8">\n<base href="{base}/">', 1)
            return HTMLResponse(page, headers={"Cache-Control": "no-cache"})
        return HTMLResponse(PLACEHOLDER)

    app.add_middleware(StripPrefix, prefix=base)
    return app


PLAYER_VERSION = "3.19.0"
DATA_SLOT = re.compile(r'(<script[^>]*\bid="report-data"[^>]*>)(.*?)(</script>)', re.S)


def export_html(template: str, report: dict) -> str:
    """The report page as one file: the template with the report's data written into its data slot. Masked once
    more on the way out, because this is the copy that gets published."""
    report = mask(report)
    if not DATA_SLOT.search(template):
        raise HTTPException(500, 'the report template has no <script id="report-data"> slot')
    html = DATA_SLOT.sub(lambda m: m.group(1) + wardenmod.as_json(report) + m.group(3), template, count=1)
    if any((a.get("console") or {}).get("cast") for a in report.get("attempts") or []):
        # the file carries recordings, so it carries the terminal that plays them too
        css, js = ((STATIC / "vendor" / f"asciinema-player-{PLAYER_VERSION}{ext}").read_text(encoding="utf-8") for ext in (".css", ".min.js"))
        if "</script" not in js.lower() and "</style" not in css.lower():
            html = html.replace("</body>", f"<style>\n{css}\n</style>\n<script>\n{js}\n</script>\n</body>", 1)
    return html


def serve(host: str = "127.0.0.1", port: int = 7480, runs_dir: Path | None = None, new_key: bool = False,
          no_auth: bool = False, base_path: str = "") -> None:
    import ipaddress

    import uvicorn

    base = clean_base(base_path)
    if no_auth:
        try:
            loopback = ipaddress.ip_address(host).is_loopback
        except ValueError:
            loopback = host == "localhost"
        if not loopback:
            raise SystemExit("--no-auth only works on a loopback address: with no sign-in, anything that can reach "
                             f"the port is in. Keep --host 127.0.0.1 and publish it with `tailscale serve`, not {host}.")
    auth = Auth(new_key=new_key, open=no_auth)
    app = create_app(runs_dir, auth=auth, base_path=base)
    shown = "127.0.0.1" if host in ("0.0.0.0", "::") else host
    print(f"TheHypercube control room {__version__}")
    print(f"  runs:   {app.state.store.runs_dir}")
    if no_auth:
        print(f"  open:   http://{shown}:{port}{base}/   (no sign-in: whoever can reach this address is in)")
    else:
        print(f"  open:   http://{shown}:{port}{base}/login?key={auth.key}")
    where = f" --set-path {base}" if base else ""
    print(f"  tailnet: `tailscale serve --bg{where} {port}` publishes it to your tailnet over HTTPS"
          + ("" if no_auth else "; your Tailscale login signs you in"))
    if os.environ.get("HC_REDACT"):
        print("  masking HC_REDACT strings everywhere")
    uvicorn.run(app, host=host, port=port, log_level="warning", access_log=False,
                timeout_graceful_shutdown=3)  # open event streams never end by themselves; do not wait for them


def default_runs_dir() -> Path:
    return Path(settings.runs_dir)
