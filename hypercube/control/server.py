"""The control room's HTTP server: a JSON API over the runs folder, two event streams, and the static interface.

    hypercube serve            # http://127.0.0.1:7480
"""

from __future__ import annotations

import asyncio
import json
import os
import time
from pathlib import Path
from urllib.parse import urlsplit

from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse, RedirectResponse, StreamingResponse

from .. import __version__
from ..config import settings
from . import claude as claudemod
from .auth import COOKIE, SESSION_DAYS, Auth
from .campaigns import Campaigns, ConfigError
from .forecast import forecast
from .live import RunFeed, Tail
from .presets import Presets
from .store import NotFound, Store, mask

STATIC = Path(__file__).parent / "static"
OPEN_PATHS = ("/api/session", "/api/login", "/login")
PLACEHOLDER = """<!doctype html><meta charset="utf-8"><title>TheHypercube</title>
<body style="font:16px/1.5 system-ui;background:#0c0d10;color:#d8dae0;max-width:40rem;margin:15vh auto;padding:0 1rem">
<h1 style="font-weight:600">TheHypercube control room</h1>
<p>The server is running, but the interface files are not installed in <code>hypercube/control/static/</code>.</p>
<p>The API is at <a style="color:#9ab" href="/api/session">/api/session</a>.</p>"""


def sse(event: dict) -> bytes:
    return f"event: {event['type']}\ndata: {json.dumps(event, ensure_ascii=False, default=str)}\n\n".encode()


def create_app(runs_dir: Path | None = None, tasks_dir: Path | None = None, auth: Auth | None = None,
               presets_path: Path | None = None) -> FastAPI:
    app = FastAPI(title="TheHypercube control room", version=__version__, docs_url=None, redoc_url=None)
    store = Store(runs_dir, tasks_dir)
    auth = auth or Auth()
    campaigns = Campaigns(store)
    presets = Presets(presets_path)
    app.state.store, app.state.auth, app.state.campaigns, app.state.presets = store, auth, campaigns, presets

    def who(request: Request) -> dict | None:
        return auth.identify(request.client.host if request.client else None, request.headers, request.cookies)

    @app.middleware("http")
    async def gate(request: Request, call_next):
        path = request.url.path
        if request.method in ("POST", "PUT", "DELETE", "PATCH"):
            origin = request.headers.get("origin")  # a page on another site must not drive the cube with our cookie
            if origin and urlsplit(origin).netloc != request.headers.get("host"):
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
                "claude": claudemod.status() if me else None, "version": __version__,
                "runs_dir": str(store.runs_dir) if me else None}

    def _signed_in(response, user: str = "key"):
        response.set_cookie(COOKIE, auth.issue(user), max_age=SESSION_DAYS * 86400, httponly=True, samesite="lax", path="/")
        return response

    @app.get("/login")
    async def login_link(key: str = ""):
        if not auth.key_ok(key):
            return RedirectResponse("/?login=failed", status_code=303)
        return _signed_in(RedirectResponse("/", status_code=303))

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

    @app.get("/api/runs/{run_id}/steps")
    async def steps(run_id: str, withhold: bool = False):
        return await bg(store.steps, run_id, withhold)

    @app.get("/api/runs/{run_id}/tape")
    async def tape(run_id: str):
        return await bg(store.tape, run_id)

    @app.get("/api/runs/{run_id}/shots/{name}")
    async def shot(run_id: str, name: str):
        return FileResponse(store.shot_path(run_id, name), headers={"Cache-Control": "private, max-age=86400"})

    @app.get("/api/labels")
    async def labels():
        return await bg(store.labels)

    @app.get("/api/forecast")
    async def forecast_(tasks: str = "", label: str | None = None, repeat: int = 1, parallel: int = 1):
        ids = store.task_ids() if tasks in ("", "all") else [t for t in tasks.split(",") if t]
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
        try:
            return {"ok": True, "config": validate(body, store.task_ids()), "fields": {}}
        except ConfigError as e:
            return {"ok": False, "config": None, "fields": e.errors}

    @app.get("/api/campaigns/{cid}")
    async def campaign_get(cid: str):
        return await bg(campaigns.get, cid)

    @app.get("/api/campaigns/{cid}/console")
    async def campaign_console(cid: str):
        return {"text": mask(await bg(campaigns.console, cid))}

    @app.post("/api/campaigns/{cid}/stop")
    async def campaign_stop(cid: str):
        return await bg(campaigns.stop, cid)

    # ---------------- presets ----------------
    @app.get("/api/presets")
    async def preset_list():
        archive = [{"label": x["label"], "agent": x["agent"], "runs": x["runs"], "last": x["last"]}
                   for x in await bg(store.labels) if not x["baseline"]]
        return {"saved": presets.list(), "archive": archive}

    @app.put("/api/presets/{name}")
    async def preset_put(name: str, request: Request):
        return presets.put(name, await request.json())

    @app.delete("/api/presets/{name}")
    async def preset_delete(name: str):
        presets.delete(name)
        return {"deleted": name}

    # ---------------- streams ----------------
    def stream(gen):
        return StreamingResponse(gen, media_type="text/event-stream",
                                 headers={"Cache-Control": "no-store", "X-Accel-Buffering": "no"})

    @app.get("/api/runs/{run_id}/live")
    async def run_live(request: Request, run_id: str, replay: bool = False, speed: float = 8):
        store.summary(run_id)  # 404 before the stream starts
        speed = min(64.0, max(0.25, speed))

        async def gen():
            feed = await bg(RunFeed, store, run_id)
            playing_back = replay and not store.summary(run_id)["live"]
            yield sse(await bg(feed.hello, playing_back, speed if playing_back else 1))
            if playing_back:
                events = await bg(feed.poll)
                clock = next((e["ts"] for e in events if e.get("ts")), None)
                for ev in events:
                    ts = ev.get("ts")
                    if ts and clock and ts > clock:
                        await asyncio.sleep(min((ts - clock) / speed, 2.5))  # long thinks are capped, not skipped silently
                        clock = ts
                    if await request.is_disconnected():
                        return
                    yield sse(ev)
                return
            quiet = time.time()
            while True:
                events = await bg(feed.poll)
                for ev in events:
                    yield sse(ev)
                if any(ev["type"] == "end" for ev in events) or await request.is_disconnected():
                    return
                if events:
                    quiet = time.time()
                elif time.time() - quiet > 15:
                    yield b": keep-alive\n\n"
                    quiet = time.time()
                await asyncio.sleep(0.4)

        return stream(gen())

    @app.get("/api/stream")
    async def global_stream(request: Request):
        async def gen():
            def snapshot():
                return campaigns.list(), store.runs(live=True)

            cs, live = await bg(snapshot)
            yield sse({"type": "hello", "campaigns": cs, "live": live, "now": time.time()})
            sent_c = {c["id"]: json.dumps(c, sort_keys=True, default=str) for c in cs}
            sent_r = {r["run_id"]: json.dumps(r, sort_keys=True, default=str) for r in live}
            tails: dict[str, Tail] = {}
            quiet = time.time()
            while not await request.is_disconnected():
                await asyncio.sleep(1.0)
                cs, live = await bg(snapshot)
                out = []
                for c in cs:
                    j = json.dumps(c, sort_keys=True, default=str)
                    if sent_c.get(c["id"]) != j:
                        sent_c[c["id"]] = j
                        out.append({"type": "campaign", **c})
                now_live = {r["run_id"]: r for r in live}
                for rid in [rid for rid in sent_r if rid not in now_live]:   # finished since the last look
                    del sent_r[rid]
                    tails.pop(rid, None)
                    try:
                        out.append({"type": "run", **store.summary(rid)})
                    except NotFound:
                        pass
                for rid, r in now_live.items():
                    j = json.dumps(r, sort_keys=True, default=str)
                    if sent_r.get(rid) != j:
                        sent_r[rid] = j
                        out.append({"type": "run", **r})
                    if rid not in tails:
                        tails[rid] = Tail(store.runs_dir / rid / "trace.jsonl")
                        try:
                            tails[rid].pos = (store.runs_dir / rid / "trace.jsonl").stat().st_size
                        except OSError:
                            pass
                    for e in tails[rid].read():
                        if e.get("kind") == "exec.end" and e.get("source") in ("agent", "reference"):
                            from ..metrics import command_kind
                            d = e.get("data") or {}
                            out.append({"type": "pulse", "run_id": rid, "task": r["task"], "ts": e.get("ts"),
                                        "kind": command_kind(d.get("cmd", "")), "exit_code": d.get("exit_code")})
                for ev in out:
                    yield sse(ev)
                if out:
                    quiet = time.time()
                elif time.time() - quiet > 15:
                    yield b": keep-alive\n\n"
                    quiet = time.time()

        return stream(gen())

    # ---------------- the interface ----------------
    @app.get("/{path:path}")
    async def interface(path: str):
        if path.startswith("api/"):
            raise HTTPException(404)
        target = (STATIC / path).resolve()
        if path and target.is_file() and STATIC.resolve() in target.parents:
            return FileResponse(target)
        if (STATIC / "index.html").is_file():   # client-side routes all load the one page
            return FileResponse(STATIC / "index.html", headers={"Cache-Control": "no-cache"})
        return HTMLResponse(PLACEHOLDER)

    return app


def serve(host: str = "127.0.0.1", port: int = 7480, runs_dir: Path | None = None, new_key: bool = False) -> None:
    import uvicorn

    auth = Auth(new_key=new_key)
    app = create_app(runs_dir, auth=auth)
    shown = "127.0.0.1" if host in ("0.0.0.0", "::") else host
    print(f"TheHypercube control room {__version__}")
    print(f"  runs:   {app.state.store.runs_dir}")
    print(f"  open:   http://{shown}:{port}/login?key={auth.key}")
    print(f"  tailnet: `tailscale serve --bg {port}` publishes it to your tailnet over HTTPS; your Tailscale login signs you in")
    if os.environ.get("HC_REDACT"):
        print("  masking HC_REDACT strings everywhere")
    uvicorn.run(app, host=host, port=port, log_level="warning", access_log=False)


def default_runs_dir() -> Path:
    return Path(settings.runs_dir)
