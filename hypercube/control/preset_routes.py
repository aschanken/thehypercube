"""The control room's preset routes: the launch bay's presets, presets as files, and their checks.

    GET    /api/presets                      every preset, for the launch bay
    PUT    /api/presets/{name}               save one (the launch bay), or write a preset file ({"file": true})
    DELETE /api/presets/{name}               remove one
    GET    /api/presets/{name}/file          the preset as one file, to download
    POST   /api/presets/{name}/check         the gates on paper; {"smoke": true} also starts one attempt in the antechamber
    GET    /api/presets/{name}/check         the stamp, and how the smoke run stands

The presets themselves: hypercube/presetfiles.py; the gates: hypercube/presetcheck.py. A smoke run's stamp is
completed by `finish_smokes`, which the server's housekeeping loop calls every few seconds (and every read of a
preset does the same, so a restart loses nothing).
"""

from __future__ import annotations

import asyncio
import json
import time

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse, Response

from .. import presetcheck
from .. import presetfiles as pf
from ..rooms import Gate
from . import presets as presetsmod
from .campaigns import ConfigError


def register(app: FastAPI, *, presets: presetsmod.Presets, store, campaigns, folder=None):
    """Add the preset routes to `app`. Returns `finish_smokes()`, for the housekeeping loop.

    `app.state.preset_rows()` gives the custom presets (files and saved) as rows, for `GET /api/dock`'s `presets`."""
    lib = pf.Library(folder, presets=presets, live=presetsmod.builtin)

    async def bg(fn, *args, **kw):
        return await asyncio.to_thread(fn, *args, **kw)

    def rows() -> list[dict]:
        """Each custom preset (file, then saved) as presetfiles.Library.row gives it: {name, source, state, path, problem,
        clash, label, agent, notes, config, checked, saved}. state: broken, unchecked, stale, checked or proven."""
        return [lib.row(p, store.runs_dir) for p in lib.all(builtin=False)]

    def finish_smokes() -> None:
        for p in lib.all(builtin=False):
            if not p.broken:
                lib.finish_smoke(p, store.runs_dir)

    app.state.preset_rows = rows
    app.state.preset_library = lib

    def get(name: str) -> pf.Preset:
        p = lib.get(name)
        if not p:
            raise KeyError(name)
        return p

    @app.get("/api/presets")
    async def preset_list():
        """{saved: [row, ...] (files with source "file", then the control room's own with source "saved"; see `rows`),
        builtin: [live preset, each with source "builtin"], archive: [{label, agent, runs, last}], dir: the drop-in
        folder}."""
        archive = [{"label": x["label"], "agent": x["agent"], "runs": x["runs"], "last": x["last"]}
                   for x in await bg(store.labels) if not x["baseline"]]
        live = [{**e, "source": "builtin"} for e in await bg(presetsmod.builtin)]
        return {"saved": await bg(rows), "builtin": live, "archive": archive, "dir": str(lib.folder)}

    @app.put("/api/presets/{name}")
    async def preset_put(name: str, request: Request):
        """Without `file`: the launch bay's save, as before ({label, agent, notes, config}); returns the entry.
        With `{"file": true, "text": "<a preset file's text>"}` (or `"config": {...}` in place of text), and optionally
        `"replace": true`: writes <name>.json or .yaml into the drop-in folder (the text exactly as given), runs the
        gates on paper at once, and returns {preset: row, check: ladder}. 409 {error, exists: true} when the name is
        taken and `replace` is not set; 422 {error} when the text is not a preset."""
        body = await request.json()
        if isinstance(body, dict) and body.get("file"):
            text = body.get("text") if isinstance(body.get("text"), str) else None
            try:
                await bg(lib.write, name, text=text, config=body.get("config"), replace=bool(body.get("replace")))
            except FileExistsError as e:
                return JSONResponse({"error": f"{e}: send \"replace\": true to write over it", "exists": True}, status_code=409)
            except pf.Broken as e:
                return JSONResponse({"error": str(e)}, status_code=422)
            p = get(name)
            out = await bg(presetcheck.check, p, lib, store.catalog())
            return {"preset": await bg(lib.row, get(name), store.runs_dir), "check": out}
        try:
            return presets.put(name, body)
        except ValueError as e:
            return JSONResponse({"error": str(e)}, status_code=422)

    @app.delete("/api/presets/{name}")
    async def preset_delete(name: str):
        """Removes a preset file (and its stamp), else a saved preset: {deleted: name}. 404 when there is none; 409 for
        a live preset, which lives in the machine's live presets file."""
        p = lib.get(name)
        if p and p.source == "builtin":
            return JSONResponse({"error": f"{name} is a live preset: remove it from the live presets file"}, status_code=409)
        await bg(lib.delete, name)
        return {"deleted": name}

    @app.get("/api/presets/{name}/file")
    async def preset_file(name: str):
        """The preset as one file: a file preset's text exactly as it is on disk, any other as JSON of its config.
        Sent as an attachment named <name>.json (or .yaml)."""
        p = get(name)
        if p.source == "file" and p.path:
            text, fname = p.path.read_text(encoding="utf-8", errors="replace"), p.path.name
        else:
            text, fname = json.dumps(p.config or {}, indent=1) + "\n", f"{name}.json"
        kind = "application/json" if fname.endswith(".json") else "application/yaml"
        return Response(text, media_type=kind + "; charset=utf-8",
                        headers={"Content-Disposition": f'attachment; filename="{fname}"'})

    @app.post("/api/presets/{name}/check")
    async def preset_check(name: str, request: Request):
        """The gates on paper, as `hypercube preset check --json` prints them: {preset, source, path, state, gates,
        next, verdict, checked, proven, smoke, campaign, stamp, exit}. With body {"smoke": true} and every gate on
        paper passing, it also queues the smoke run (one attempt in the antechamber, a campaign labelled
        preset-check) and returns its id as `campaign`, with `smoke: {state: "running", campaign, started}`; the
        stamp is completed when that campaign ends (GET this address to follow it)."""
        raw = await request.body()
        body = json.loads(raw) if raw else {}
        p = get(name)
        out = await bg(presetcheck.check, p, lib, store.catalog())
        if not (isinstance(body, dict) and body.get("smoke")):
            return out
        acts = Gate("acts", "smoke", "skip", "not tried")
        if not out["checked"]:
            return {**out, "gates": out["gates"] + [acts.as_dict()],
                    "verdict": out["verdict"] + " The antechamber was not tried."}
        resolved, _, _ = presetcheck.resolve_agent(p.config or {})
        try:
            c = await bg(campaigns.create, presetcheck.smoke_config(resolved, name))
        except ConfigError as e:
            g = presetcheck._fail(Gate("acts", "smoke"), "the control room refused the launch: "
                                  + "; ".join(f"{k}: {v}" for k, v in e.errors.items()),
                                  f"fix what it names (the control room checks the agent's variables in its own environment), "
                                  f"then: hypercube preset check {name} --smoke")
            return {**out, "gates": out["gates"] + [g.as_dict()], "next": g.next, "exit": 1,
                    "verdict": f"NOT PROVEN: {name} could not be sent into the antechamber."}
        smoke = {"state": "running", "campaign": c["id"], "started": time.time()}
        st = lib.stamp(p)
        if st is not None and p.source != "builtin":
            st = {**st, "smoke": smoke}
            await bg(lib.set_stamp, p, st)
        acts.detail = f"under way: campaign {c['id']}"
        return {**out, "gates": out["gates"] + [acts.as_dict()], "campaign": c["id"], "smoke": smoke, "stamp": st,
                "next": f"wait for campaign {c['id']} to end (GET /api/presets/{name}/check?campaign={c['id']})"}

    @app.get("/api/presets/{name}/check")
    async def preset_check_state(name: str, campaign: str | None = None):
        """How a preset's check stands: {name, state, checked: stamp or null, smoke, runs_dir}. `smoke` is the smoke
        run of `campaign` (or of the stamp): {state: "running", campaign, status} while its campaign is queued or
        running, then {state: "done", campaign, run_id, acted, passed, actions: {commands, writes, reads, total},
        detail, ended}."""
        p = get(name)
        st = await bg(lib.finish_smoke, p, store.runs_dir) if not p.broken else None
        cid = campaign or ((st or {}).get("smoke") or {}).get("campaign")
        smoke = None
        if cid:
            got = await bg(pf.smoke_verdict, store.runs_dir, cid)
            if got is None:
                try:
                    status = (await bg(campaigns.get, cid)).get("status")
                except KeyError:
                    status = None
                smoke = {"state": "running", "campaign": cid, "status": status}
            else:
                smoke = {**got, "campaign": cid}
        return {"name": name, "state": lib.state(p, st or {}) if not p.broken else "broken", "checked": st,
                "smoke": smoke, "runs_dir": str(store.runs_dir)}

    return finish_smokes
