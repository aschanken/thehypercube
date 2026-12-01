"""The agents half of the Dock: add an agent file by pasting it, install it (its ladder, as a background job), uninstall,
delete, download. server.py's create_app calls `register` once, after the rooms' routes.

Everything a client sends is untrusted. An agent id is matched against agents.ID before anything is joined into a
path, a pasted file is parsed and checked before a byte is written, and nothing it says runs until `install` is asked
for: then its kit is built in Docker and tried in the antechamber, never on this machine. A file's `source.build`
command (which does run here) is run only for stock agents, the repository's own files.

Routes (JSON; errors are {"error": "..."} with 403, 404, 409, 413 or 422):
  GET    /api/agents                    {stock_dir, local_dir, agents: [row]}, for the Dock and the launch bay
  POST   /api/agents                    {text, id?, replace?}: add a local agent file; 201 and its row
  GET    /api/agents/{id}               one row
  POST   /api/agents/{id}/install       {model_server?, build?}: queue its install; 202 and the job
  GET    /api/agents/{id}/install       the install under way, else the last one, else {"state": "none"} (also at /proof)
  DELETE /api/agents/{id}/seal          uninstall: remove the seal; the file stays on the dock
  DELETE /api/agents/{id}               delete a local agent's file, seal and install record (stock: 403)
  GET    /api/agents/{id}/file          the agent file, as a download

A row (agents.row): {id, kind: "agent", origin: stock|local, source, title, harness, state: on the dock|installed|
changed|broken, installed, broken, seal, tree, installed_at, args, gates (on paper), next, job}. `job` is the install
while it is queued or working: {agent, state, gates, next, verdict, doing, waiting_for, ...}, the shape of a room's
proof (control/proof.py).
"""

from __future__ import annotations

import asyncio
import os
import secrets
import sys
from pathlib import Path

from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import JSONResponse, Response

from .. import agents as agentsmod
from . import room_routes
from .proof import Busy, Prover

ANTHROPIC = "https://api.anthropic.com"


class Installer(Prover):
    """Installs as background jobs, one at a time, sharing the cube with campaigns and room proofs: an install waits
    while a campaign runs, the cube is held, or a room is being proved, and the other way round."""
    noun, nouns, again, by_hand, key = "install", "installs", "install it again", "hypercube agent install {}", "agent"

    def __init__(self, store, campaigns, prover: Prover, python: str = sys.executable):
        before = campaigns.busy
        super().__init__(store, campaigns, python=python)
        self.dir = store.runs_dir / "_installs"
        self.prover = prover
        self.servers: dict[str, tuple[str | None, bool]] = {}
        campaigns.busy = lambda: self.busy() or (before() if before else None)
        proof_clear = prover._clear
        prover._clear = lambda: proof_clear() or (
            f"the agent {self.current} is being installed: the proof starts when it ends" if self.current else None)

    def _path(self, agent_id: str) -> Path:
        if not agentsmod.ID.match(agent_id or ""):
            raise KeyError(agent_id)
        return self.dir / f"{agent_id}.json"

    def command(self, agent_id: str, repeat: int) -> list[str]:
        server, build = self.servers.get(agent_id, (None, False))
        return ([self.python, "-m", "hypercube.agents", "install", agent_id, "--jsonl"]
                + (["--model-server", server] if server else []) + (["--build"] if build else []))

    def env(self) -> dict:
        return {**super().env(), "HC_AGENTS_DIR": str(agentsmod.local_dir()),
                "HC_STOCK_AGENTS_DIR": str(agentsmod.stock_dir())}

    def _clear(self) -> str | None:
        why = super()._clear()
        if why:
            return why
        if self.prover.current:
            return f"the room {self.prover.current} is being proved: the install starts when it ends"
        return None

    def install(self, agent_id: str, model_server: str | None, build: bool) -> dict:
        self.servers[agent_id] = (model_server, build)
        return super().submit(agent_id, 1)


def _refuse(status: int, message: str, **more):
    return JSONResponse({"error": message, **more}, status_code=status)


def _checked(agent_id: str) -> str:
    if not (isinstance(agent_id, str) and agentsmod.ID.match(agent_id)):
        raise HTTPException(404, "no such agent: an agent id is lower-case letters, digits and dashes")
    return agent_id


def default_server(spec: dict, presets) -> str | None:
    """The model server to install on when none is given: the API for an anthropic agent, else the one live preset's
    server when there is exactly one (what this machine serves its local models from)."""
    proto = agentsmod.protocol(spec)
    if proto == "anthropic":
        return ANTHROPIC
    if proto == "none":
        return None
    try:
        from .presets import live_entries
        urls = sorted({e["model_server"] for e in live_entries()})
    except Exception:   # no live presets file, or one that does not read: there is no default
        urls = []
    return urls[0] if len(urls) == 1 else None


def register(app: FastAPI, store, campaigns, presets=None) -> Installer:
    """Add the agent routes (see the module's docstring) and fill the Dock's agent lane."""
    prover = app.state.prover
    installer = Installer(store, campaigns, prover)
    app.state.installer = installer

    def bg(fn, *a, **kw):
        return asyncio.to_thread(fn, *a, **kw)

    def row(a: agentsmod.Agent) -> dict:
        job = installer.active(a.id)
        return agentsmod.row(a, job and {**job, "kind": "install"})

    def rows() -> list[dict]:
        return [row(a) for a in agentsmod.all_agents()]

    room_routes.dock_agents = rows    # the hook GET /api/dock calls for its `agents` lane
    room_routes.dock_agents_dir = lambda: str(agentsmod.local_dir())

    def in_use(agent_id: str) -> str | None:
        if installer.active(agent_id):
            return f"an install of {agent_id} is queued or working"
        kit = agentsmod.kit_name(agent_id)
        for c in campaigns.list():
            a = (c.get("config") or {}).get("agent") or {}
            if c["status"] in ("queued", "running", "paused") and (a.get("ref") == agent_id or a.get("kit") == kit):
                return f"campaign {c['id']} ({c['status']}) uses it"
        return None

    def unknown(agent_id: str):
        return _refuse(404, f"there is no agent {agent_id} (stock in {agentsmod.stock_dir()}, yours in "
                            f"{agentsmod.local_dir()})")

    @app.get("/api/agents")
    async def agent_list():
        return {"stock_dir": str(agentsmod.stock_dir()), "local_dir": str(agentsmod.local_dir()), "agents": await bg(rows)}

    @app.post("/api/agents")
    async def agent_add(request: Request):
        """{text, id?, replace?}: an agent file's text. Parsed and checked before anything is written: at most
        agents.MAX_BYTES, every problem `shape` finds refused (422), an id that is an agent id (default: the harness),
        not a stock agent's (409), and no clash with a local file unless `replace` (refused while it is in use).
        Written as <local_dir>/<id>.agent.yaml, atomically. 201 and its row."""
        size = request.headers.get("content-length")
        if size and size.isdigit() and int(size) > agentsmod.MAX_BYTES * 2 + 4096:
            return _refuse(413, f"an agent file may be at most {agentsmod.MAX_BYTES // 1024} KB")
        try:
            body = await request.json()
        except ValueError:
            return _refuse(422, 'send JSON: {"text": "<the .agent.yaml text>"}')
        text = body.get("text") if isinstance(body, dict) else None
        if not isinstance(text, str) or not text.strip():
            return _refuse(422, 'send the agent file\'s text as {"text": "..."}')
        if len(text.encode()) > agentsmod.MAX_BYTES:
            return _refuse(413, f"an agent file may be at most {agentsmod.MAX_BYTES // 1024} KB")
        spec, problems = agentsmod.parse(text)
        if problems:
            return _refuse(422, problems[0], problems=problems)
        aid = body.get("id") or str(spec.get("harness") or "").lower()
        if not (isinstance(aid, str) and agentsmod.ID.match(aid)):
            return _refuse(422, f"{str(aid)[:60]!r} cannot be an agent id: use lower-case letters, digits and dashes, "
                                "at most 40 (send it as id)")
        if (agentsmod.stock_dir() / (aid + agentsmod.SUFFIX)).is_file():
            return _refuse(409, f"{aid} is a stock agent's id: give yours another id")
        folder = agentsmod.local_dir()
        dest = folder / (aid + agentsmod.SUFFIX)
        replace = bool(body.get("replace"))
        if dest.exists() and not replace:
            return _refuse(409, f"{dest.name} is there already: send replace: true to replace it", exists=aid)
        if dest.exists():
            why = await bg(in_use, aid)
            if why:
                return _refuse(409, f"{aid} cannot be replaced now: {why}")

        def write():
            folder.mkdir(parents=True, exist_ok=True)
            tmp = folder / f".{aid}{agentsmod.SUFFIX}.tmp-{secrets.token_hex(4)}"
            fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o644)
            with os.fdopen(fd, "w", encoding="utf-8", newline="") as fh:
                fh.write(text)
            try:
                if replace:
                    os.replace(tmp, dest)
                else:
                    os.link(tmp, dest)   # fails if the name was taken in the meantime: never clobbers
            finally:
                tmp.unlink(missing_ok=True)
        try:
            await bg(write)
        except FileExistsError:
            return _refuse(409, f"{dest.name} is there already: send replace: true to replace it", exists=aid)
        except OSError as e:
            return _refuse(500, f"could not write the agent file: {e.strerror or e}")
        got = await bg(agentsmod.find, aid)
        return JSONResponse(await bg(row, got), status_code=201)

    @app.get("/api/agents/{agent_id}")
    async def agent_row(agent_id: str):
        aid = _checked(agent_id)
        a = await bg(agentsmod.find, aid)
        return await bg(row, a) if a else unknown(aid)

    @app.post("/api/agents/{agent_id}/install")
    async def agent_install(agent_id: str, request: Request):
        """{model_server?, build?}: queue the agent's install (its whole ladder) as a background job; 202 and the job.
        model_server defaults to the API for an anthropic agent, else to the one live preset's server. build runs the
        file's source.build when its kit is missing: stock agents only. 409 when an install of it is already queued or
        working; 422 when its gates on paper fail, or no model server is given or known."""
        aid = _checked(agent_id)
        try:
            body = await request.json() if await request.body() else {}
        except ValueError:
            body = {}
        body = body if isinstance(body, dict) else {}
        a = await bg(agentsmod.find, aid)
        if not a:
            return unknown(aid)
        r = await bg(row, a)
        failed = [g for g in r["gates"] if g["state"] == "fail"]
        if failed:
            return _refuse(422, f"{aid} fails on paper ({failed[0]['id']}): {failed[0]['detail']}", next=failed[0]["next"])
        server = str(body.get("model_server") or "").strip() or await bg(default_server, a.spec, presets)
        if server and not server.startswith(("http://", "https://")):
            return _refuse(422, "model_server is an http(s) address, such as http://127.0.0.1:8080")
        if not server and agentsmod.protocol(a.spec) != "none":
            return _refuse(422, "which model server should it be tried on? Send model_server (install never loads a model)",
                           needs="model_server")
        build = bool(body.get("build"))
        if build and a.origin != "stock":
            return _refuse(403, "build runs a command on this machine, so it is for stock agents only: build your kit "
                                "yourself, then install")
        try:
            job = installer.install(aid, server, build)
        except Busy:
            return _refuse(409, f"an install of {aid} is already queued or working", job=installer.active(aid))
        return JSONResponse({**job, "kind": "install", "model_server": server}, status_code=202)

    @app.get("/api/agents/{agent_id}/install")
    @app.get("/api/agents/{agent_id}/proof")      # the Dock's crates ask every kind for its job at /proof
    async def agent_install_state(agent_id: str):
        """The install under way, else the last one kept, else {"state": "none"}: {agent, state: queued|waiting|
        working|done|failed, gates, next, verdict, proven, seal, note, doing, waiting_for, queued_at, started, ended}."""
        aid = _checked(agent_id)
        job = await bg(installer.job, aid)
        return {**job, "kind": "install"} if job else {"agent": aid, "kind": "install", "state": "none", "gates": [],
                                                       "next": None}

    @app.delete("/api/agents/{agent_id}/seal")
    async def agent_uninstall(agent_id: str):
        """Uninstall: remove the seal. The file stays on the dock. 409 while an install or a campaign uses it."""
        aid = _checked(agent_id)
        a = await bg(agentsmod.find, aid)
        if not a:
            return unknown(aid)
        why = await bg(in_use, aid)
        if why:
            return _refuse(409, f"{aid} cannot be uninstalled now: {why}")
        await bg(agentsmod.remove_seal, aid)
        return await bg(row, a)

    @app.delete("/api/agents/{agent_id}")
    async def agent_delete(agent_id: str):
        """Delete a local agent: its file, seal and last install record. Stock agents are refused (403); so is an
        agent in use (409). Its kit image stays, for runs that recorded it."""
        aid = _checked(agent_id)
        a = await bg(agentsmod.find, aid)
        if not a:
            return unknown(aid)
        if a.origin == "stock":
            return _refuse(403, f"{aid} is a stock agent: stock agents are never deleted from here")
        why = await bg(in_use, aid)
        if why:
            return _refuse(409, f"{aid} cannot be deleted now: {why}")

        def remove():
            a.path.unlink(missing_ok=True)
            agentsmod.remove_seal(aid)
            installer.forget(aid)
        await bg(remove)
        return {"deleted": aid, "removed": [str(a.path)]}

    @app.get("/api/agents/{agent_id}/file")
    async def agent_file(agent_id: str):
        aid = _checked(agent_id)
        a = await bg(agentsmod.find, aid)
        if not a:
            return unknown(aid)
        return Response(a.text.encode(), media_type="application/yaml; charset=utf-8",
                        headers={"Content-Disposition": f'attachment; filename="{aid}{agentsmod.SUFFIX}"',
                                 "X-Content-Type-Options": "nosniff"})

    return installer
