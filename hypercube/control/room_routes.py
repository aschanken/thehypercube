"""The rooms half of the Dock: add a room by pasting one file, prove it (install), uninstall, delete, download, and ask
the Warden to inspect it. server.py's create_app calls `register` once.

Everything a client sends is untrusted. A room id is matched against rooms.ID before anything is joined into a path,
a pasted room is parsed and its id checked before a byte is written, the file name always comes from that checked id,
and nothing a pasted room holds runs until `prove` is asked for (and then only inside the sandbox, as `room check`
runs it).

State words on the Dock (shared with presets and agents, so one piece of interface code draws them all):
  "on the dock"   added, never installed (no seal)
  "installed"     proven: its seal is current
  "changed"       it had a seal, and has been edited since (the seal is broken)
  "broken"        it cannot be read as a room: `broken` says why
  "unrecognised"  a file or folder in the rooms folder that is not a room at all: `broken` says why
`provenance` keeps rooms.state's own words (draft, seal broken, proven, verified) for the marks.

Routes (all JSON unless said; errors are {"error": "..."} with 404, 409, 413 or 422 as described):
  GET    /api/dock                     every added room, installed or not, and every stray entry; presets come from
                                       dock_presets(), agents from dock_agents()
  POST   /api/rooms                    {text, replace?}: add a one-file room; 201 and its dock row
  GET    /api/rooms/{id}               one dock row
  POST   /api/rooms/{id}/prove         {repeat?}: queue its proof (install); 202 and the job
  GET    /api/rooms/{id}/proof         the proof under way, else the last one, else {"state": "none"}
  POST   /api/rooms/{id}/inspect       ask the Warden; 202 and the inspection's state
  GET    /api/rooms/{id}/inspection    {state: none|working|done|failed, notes, problem, inspection}
  DELETE /api/rooms/{id}/seal          uninstall: remove the seal and the Warden's verdict; the room stays on the dock
  DELETE /api/rooms/{id}               delete the room's file or folder (and its unpacked copy and kept number)
  GET    /api/rooms/{id}/file          the room as one .room.yaml text, as a download
"""

from __future__ import annotations

import asyncio
import os
import secrets
import shutil
import threading
from pathlib import Path

from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import JSONResponse, Response

from .. import needs as needsmod
from .. import onefile
from .. import rooms as roomsmod
from .. import task as taskmod
from . import claude as claudemod
from .inspect import Inspections
from .proof import Busy, Prover

ROOM_WORDS = ("on the dock", "installed", "changed", "broken", "unrecognised")
REPEAT_MAX = 5


# ---------------- hooks other parts of the Dock fill ----------------
def dock_presets() -> list[dict]:
    """HOOK for the presets worker: the preset rows of GET /api/dock. Rooms leave it empty."""
    return []


def dock_presets_dir() -> str | None:
    """HOOK for the presets worker: the drop-in presets folder GET /api/dock names."""
    return None


def dock_agents() -> list[dict] | None:
    """HOOK for agents, a later kind of installable file: their rows, or None while there are none (GET /api/dock then
    leaves the `agents` key out, so the page hides the lane)."""
    return None


def dock_agents_dir() -> str | None:
    """HOOK for agents: the folder agent files are added to, which GET /api/dock names beside the lane."""
    return None


def _refuse(status: int, message: str, **more):
    return JSONResponse({"error": message, **more}, status_code=status)


# (room id, need id) -> {fetching: bool, done, total, error}: what the approved downloads are doing now
FETCHES: dict[tuple[str, str], dict] = {}


class Dock:
    """The rooms on the dock, read from the added-rooms folder; paper gates cached by each room's hash."""

    def __init__(self, store, campaigns, prover: Prover, inspections: Inspections):
        self.store, self.campaigns, self.prover, self.inspections = store, campaigns, prover, inspections
        self._paper: dict[str, tuple[tuple, dict]] = {}

    @property
    def dir(self) -> Path:
        return Path(self.store.rooms_dir)

    # ---------------- finding a room by its (checked) id ----------------
    def where(self, room_id: str) -> tuple[Path | None, Path | None]:
        """(its folder, its .room.yaml) as they exist; None for each that does not. `room_id` must be checked first."""
        folder, one = self.dir / room_id, self.dir / (room_id + onefile.SUFFIX)
        return (folder if folder.is_dir() and not folder.is_symlink() else None,
                one if one.is_file() and not one.is_symlink() else None)

    def stock(self, room_id: str) -> bool:
        return (Path(self.store.tasks_dir) / room_id / "task.yaml").is_file()

    # ---------------- the paper gates, cached ----------------
    def paper(self, root: Path, form: str, source: Path, clash: str | None) -> dict:
        key = (roomsmod.current_hash(root), form, str(source), clash)
        hit = self._paper.get(str(root))
        if hit and hit[0] == key:
            return hit[1]
        room = roomsmod.gather(root, "added")
        room.form, room.source, room.clash = form, source, clash
        gates = [roomsmod._for_author(g, room) for g in roomsmod.paper(room)]
        failed = [g for g in gates if g.state == "fail"]
        out = {"gates": [g.as_dict() for g in gates], "next": failed[0].next if failed else
               f"install it: prove it in the cube (POST /api/rooms/{root.name}/prove, or hypercube room check {root.name})",
               "ok": not failed}
        self._paper[str(root)] = (key, out)
        return out

    # ---------------- rows ----------------
    def row(self, room_id: str, runs: list[dict] | None = None) -> dict | None:
        """The dock row of an added room by checked id, or None if there is no such added room."""
        folder, one = self.where(room_id)
        if not folder and not one:
            return None
        if folder and not (folder / "task.yaml").is_file():
            folder = None if one else folder
        form = "folder" if folder else "file"
        source = folder or one
        out = {"id": room_id, "kind": "room", "form": form, "source": str(source), "title": None, "number": None,
               "template": None, "state": "broken", "installed": False, "provenance": None, "seal": None,
               "proved_at": None, "paper": None, "broken": None, "job": None, "inspection": None, "attempts": 0,
               "needs": []}
        clash = (f"it is both a folder ({room_id}/) and a one-file room ({room_id}{onefile.SUFFIX}): remove one of them"
                 if folder and one else None)
        if folder and not (folder / "task.yaml").is_file():
            out["broken"] = "a folder with no task.yaml"
            return self._jobs(out)
        root = folder
        if not folder:
            try:
                root = onefile.unpack(one)
            except (onefile.OneFileError, OSError) as e:
                out["broken"] = str(e)
                out["paper"] = {"gates": [{"id": "shape", "stage": "paper", "ok": False, "state": "fail", "detail": str(e),
                                           "next": f"fix it in {one}: {e}"}]
                                + [{"id": g, "stage": "paper", "ok": None, "state": "skip",
                                    "detail": "not checked: the file does not unpack", "next": ""} for g in roomsmod.PAPER[1:]],
                                "next": f"fix it in {one}: {e}", "ok": False}
                return self._jobs(out)
        out["paper"] = self.paper(root, form, source, clash)
        task = None
        try:
            task = taskmod.load(root, origin="added")
        except taskmod.TaskError as e:
            out["broken"] = str(e).replace(str(root.resolve()) + "/", "").replace(str(root) + "/", "")
        if clash:
            out["broken"] = clash
        elif self.stock(room_id):
            out["broken"] = "its id is a stock room's: rename it and its id"
        if task is not None:
            try:
                out["needs"] = [{**n, **FETCHES.get((room_id, n["id"]), {})} for n in needsmod.state(task.needs)]
            except needsmod.NeedsError:
                pass   # the shape gate says so
            st = roomsmod.state(task)
            out.update(title=task.spec.get("title"), template=task.template, provenance=st, seal=st["seal"],
                       proved_at=st["proved_at"], installed=bool(st["proven"]) and not out["broken"])
            if not out["broken"]:
                out["state"] = "installed" if st["proven"] else "changed" if st["stale"] else "on the dock"
                out["number"] = self.store.room(room_id)
        runs = self.store.runs(task=room_id) if runs is None else [r for r in runs if r["task"] == room_id]
        out["attempts"] = sum(1 for r in runs if not r["baseline"] and not r["live"] and not r["lost"] and not r["stopped"])
        return self._jobs(out)

    def _jobs(self, out: dict) -> dict:
        job = self.prover.active(out["id"])
        out["job"] = job and {**job, "kind": "proof"}
        if self.inspections.working(out["id"]):
            out["inspection"] = {"state": "working"}
        return out

    def rows(self) -> list[dict]:
        if not self.dir.is_dir():
            return []
        runs = self.store.runs()
        ids, stray = set(), []
        for p in sorted(self.dir.iterdir()):
            name = p.name
            if name.startswith("."):
                continue      # the folder's own bookkeeping: unpacked copies, kept numbers, half-written files
            rid = name[: -len(onefile.SUFFIX)] if name.endswith(onefile.SUFFIX) else name
            if p.is_symlink():
                stray.append(_stray(p, "a symbolic link: put the room itself here, not a link to it"))
            elif p.is_dir() and not (p / "task.yaml").is_file():
                stray.append(_stray(p, "a folder with no task.yaml, so not a room"))
            elif p.is_file() and not name.endswith(onefile.SUFFIX):
                low = name.lower()
                stray.append(_stray(p, (f"a YAML file whose name does not end in {onefile.SUFFIX}: if it is a room, "
                                        f"name it <id>{onefile.SUFFIX}") if low.endswith((".yaml", ".yml")) else
                                    "a JSON file: a preset belongs in the presets folder, not among the rooms"
                                    if low.endswith(".json") else
                                    f"not a room: a room is a folder holding task.yaml, or one file named <id>{onefile.SUFFIX}"))
            elif not (len(rid) <= roomsmod.ID_MAX and roomsmod.ID.match(rid)) or rid in roomsmod.RESERVED:
                stray.append(_stray(p, f"{rid!r} cannot be a room id: rename it with lower-case letters, digits and "
                                       f"dashes, at most {roomsmod.ID_MAX} characters"))
            elif p.is_dir() or p.is_file():
                ids.add(rid)
        out = [self.row(i, runs) for i in sorted(ids)]
        return [r for r in out if r] + stray

    def view(self) -> dict:
        out = {"rooms_dir": str(self.dir), "presets_dir": dock_presets_dir(), "rooms": self.rows(),
               "presets": dock_presets()}
        agents = dock_agents()
        if isinstance(agents, list):
            out["agents"], out["agents_dir"] = agents, dock_agents_dir()
        return out

    # ---------------- what keeps a room from being changed ----------------
    def in_use(self, room_id: str) -> str | None:
        if self.prover.active(room_id):
            return f"a proof of {room_id} is queued or working"
        if self.inspections.working(room_id):
            return f"the Warden is inspecting {room_id}"
        live = [r for r in self.store.runs(task=room_id, live=True)]
        if live:
            return f"a run is in it now ({live[0]['run_id']})"
        for c in self.campaigns.list():
            if c["status"] in ("queued", "running", "paused") and room_id in (c.get("config") or {}).get("tasks", []):
                return f"campaign {c['id']} ({c['status']}) uses it"
        return None


def _stray(p: Path, why: str) -> dict:
    return {"id": None, "kind": "room", "name": p.name, "form": "folder" if p.is_dir() else "file", "source": str(p),
            "state": "unrecognised", "broken": why, "installed": False, "job": None}


def _checked(room_id: str) -> str:
    """The id, once it is known to be a room id: nothing else is ever joined into a path."""
    if not (isinstance(room_id, str) and len(room_id) <= roomsmod.ID_MAX and roomsmod.ID.match(room_id)):
        raise HTTPException(404, "no such added room: a room id is lower-case letters, digits and dashes")
    return room_id


def register(app: FastAPI, store, campaigns) -> None:
    """Add the rooms routes of the Dock to the app (see the module's docstring)."""
    prover = Prover(store, campaigns)
    inspections = Inspections(store)
    dock = Dock(store, campaigns, prover, inspections)
    app.state.prover, app.state.inspections, app.state.dock = prover, inspections, dock

    def bg(fn, *a, **kw):
        return asyncio.to_thread(fn, *a, **kw)

    def unknown(room_id: str):
        if dock.stock(room_id):
            return _refuse(404, f"{room_id} is a stock room: only added rooms are managed on the Dock")
        return _refuse(404, f"there is no added room {room_id} in {dock.dir}")

    @app.get("/api/dock")
    async def dock_view():
        """{rooms_dir, presets_dir, rooms: [row], presets: [row], agents?: [row]}. A room row:
        {id, kind: "room", form: file|folder, source, title, number, template, state, installed, provenance (rooms.state,
        or null when it does not load), seal, proved_at, paper: {gates: [{id, stage, ok, state, detail, next}], next, ok},
        broken: reason|null, job: null|{kind: "proof", state, gates, next, ...} while a proof is queued or working,
        inspection: null|{state: "working"}, attempts}. A stray entry: {id: null, name, form, source,
        state: "unrecognised", broken}."""
        def view():
            out = dock.view()
            rows, lib = getattr(app.state, "preset_rows", None), getattr(app.state, "preset_library", None)
            if rows:      # the preset routes (preset_routes.py) give the custom presets and their folder
                out["presets"], out["presets_dir"] = rows(), str(lib.folder) if lib else None
            return out
        return await bg(view)

    @app.post("/api/rooms")
    async def room_add(request: Request):
        """{text, replace?}: a one-file room's text. It is parsed and checked before anything is written: at most
        onefile.MAX_BYTES, an id that is a room id, no clash with a stock room or a room folder, and no clash with a
        one-file room unless `replace` (refused while that room is in use). Written as <rooms_dir>/<id>.room.yaml,
        atomically. 201 and its dock row (the paper gates run at once; nothing in it runs)."""
        size = request.headers.get("content-length")
        if size and size.isdigit() and int(size) > onefile.MAX_BYTES * 2 + 4096:
            return _refuse(413, f"a room file may be at most {onefile.MAX_BYTES // (1024 * 1024)} MB")
        try:
            body = await request.json()
        except ValueError:
            return _refuse(422, 'send JSON: {"text": "<the .room.yaml text>"}')
        text = body.get("text") if isinstance(body, dict) else None
        if not isinstance(text, str) or not text.strip():
            return _refuse(422, 'send the room file\'s text as {"text": "..."}')
        if len(text.encode()) > onefile.MAX_BYTES:
            return _refuse(413, f"a room file may be at most {onefile.MAX_BYTES // (1024 * 1024)} MB: keep a room this big "
                                "as a folder")
        return await install_text(text, bool(body.get("replace")))

    @app.post("/api/rooms/zip")
    async def room_add_zip(request: Request, replace: bool = False):
        """The raw bytes of a zip (at most onefile.MAX_ZIP_BYTES) holding one <id>.room.yaml or a room folder; `?replace=1`
        as for POST /api/rooms. Unpacked in memory with every path checked (onefile.from_zip), turned into the one-file
        room text, then checked and written exactly as a pasted room. 201 and its dock row."""
        size = request.headers.get("content-length")
        if size and size.isdigit() and int(size) > onefile.MAX_ZIP_BYTES + 4096:
            return _refuse(413, f"a zip may be at most {onefile.MAX_ZIP_BYTES // (1024 * 1024)} MB")
        raw = await request.body()
        try:
            text = await bg(onefile.from_zip, raw)
        except onefile.OneFileError as e:
            return _refuse(422, str(e))
        return await install_text(text, replace)

    async def install_text(text: str, replace: bool):
        try:
            parsed = onefile.parse(text, "the room file")
        except onefile.OneFileError as e:
            return _refuse(422, str(e))
        rid = parsed["spec"].get("id")
        if not isinstance(rid, str) or not rid:
            return _refuse(422, "the room file has no id: write `id: <your-room-id>` at the top")
        if len(rid) > roomsmod.ID_MAX or not roomsmod.ID.match(rid) or rid in roomsmod.RESERVED:
            return _refuse(422, f"{rid[:60]!r} cannot be a room id: use lower-case letters, digits and dashes, starting "
                                f"with a letter or digit, at most {roomsmod.ID_MAX} characters (such as parcel-sort)")
        if dock.stock(rid):
            return _refuse(409, f"{rid} is a stock room's id: give your room another id")
        folder, one = dock.where(rid)
        if folder or (dock.dir / rid).exists():
            return _refuse(409, f"a room folder {rid}/ is there already: give this room another id, or delete that one first")
        if one and not replace:
            return _refuse(409, f"{rid}{onefile.SUFFIX} is there already: send replace: true to replace it", exists=rid)
        if one:
            why = await bg(dock.in_use, rid)
            if why:
                return _refuse(409, f"{rid} cannot be replaced now: {why}")

        def write():
            dock.dir.mkdir(parents=True, exist_ok=True)
            dest = dock.dir / (rid + onefile.SUFFIX)
            tmp = dock.dir / f".{rid}{onefile.SUFFIX}.tmp-{secrets.token_hex(4)}"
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
            return _refuse(409, f"{rid}{onefile.SUFFIX} is there already: send replace: true to replace it", exists=rid)
        except OSError as e:
            return _refuse(500, f"could not write the room file: {e.strerror or e}")
        return JSONResponse(await bg(dock.row, rid), status_code=201)


    @app.get("/api/rooms/{room_id}")
    async def room_row(room_id: str):
        """One added room's dock row (the shape GET /api/dock gives)."""
        rid = _checked(room_id)
        got = await bg(dock.row, rid)
        return got if got else unknown(rid)

    @app.post("/api/rooms/{room_id}/prove")
    async def room_prove(room_id: str, request: Request):
        """{repeat?: 1..5, default 2}: queue the room's proof (`room check` with the cube's gates) as a background job;
        202 and the job. Proofs run one at a time; a proof waits while a campaign runs or the cube is held, and no
        campaign starts while one works. 409 when a proof of it is already queued or working, or the Warden is
        inspecting it; 422 when its paper gates fail (the proof would stop there)."""
        rid = _checked(room_id)
        try:
            body = await request.json() if await request.body() else {}
        except ValueError:
            body = {}
        repeat = (body or {}).get("repeat", 2) if isinstance(body, dict) else 2
        if not isinstance(repeat, int) or isinstance(repeat, bool) or not 1 <= repeat <= REPEAT_MAX:
            return _refuse(422, f"repeat is a number of runs from 1 to {REPEAT_MAX}")
        row = await bg(dock.row, rid)
        if not row:
            return unknown(rid)
        if row["broken"]:
            return _refuse(422, f"{rid} cannot be proved: {row['broken']}", next=(row["paper"] or {}).get("next"))
        if row["paper"] and not row["paper"]["ok"]:
            return _refuse(422, f"{rid} fails on paper, so the cube would not be tried", next=row["paper"]["next"])
        if inspections.working(rid):
            return _refuse(409, f"the Warden is inspecting {rid}: prove it when the inspection is over")
        waiting = [n["id"] for n in row.get("needs") or [] if not n["cached"]]
        if waiting:
            return _refuse(409, f"{rid} needs {', '.join(waiting)} downloaded first: approve the download on its crate",
                           needs=waiting)
        try:
            job = prover.submit(rid, repeat)
        except Busy:
            return _refuse(409, f"a proof of {rid} is already queued or working", job=prover.active(rid))
        return JSONResponse({**job, "kind": "proof"}, status_code=202)

    @app.post("/api/rooms/{room_id}/needs")
    async def room_needs(room_id: str):
        """Approve the downloads the room's `needs:` lists (the person's click is the approval): each is fetched on the
        host, hash-checked and cached (needs.py); progress shows in the dock row's `needs` (`fetching`, `done`, `total`,
        `error`). 202 with the row. A need already cached or being fetched is left alone."""
        rid = _checked(room_id)
        row = await bg(dock.row, rid)
        if not row:
            return unknown(rid)
        if not row["needs"]:
            return _refuse(422, f"{rid} lists no needs")
        try:
            wanted = needsmod.check(taskmod.load(Path(row["source"]) if row["form"] == "folder" else onefile.unpack(Path(row["source"])), origin="added").spec.get("needs"))
        except (needsmod.NeedsError, taskmod.TaskError, onefile.OneFileError) as e:
            return _refuse(422, str(e))
        for n in wanted:
            key = (rid, n["id"])
            if needsmod.cached(n) or FETCHES.get(key, {}).get("fetching"):
                continue
            FETCHES[key] = {"fetching": True, "done": 0, "total": None, "error": None}

            def run(n=n, key=key):
                def prog(d, t):
                    FETCHES[key].update(done=d, total=t)
                try:
                    needsmod.fetch(n, prog)
                    FETCHES.pop(key, None)
                except needsmod.NeedsError as e:
                    FETCHES[key] = {"fetching": False, "done": 0, "total": None, "error": str(e)}
            threading.Thread(target=run, daemon=True, name=f"needs-{key[1]}").start()
        return JSONResponse(await bg(dock.row, rid), status_code=202)

    @app.get("/api/rooms/{room_id}/proof")
    async def room_proof(room_id: str):
        """The proof under way, else the last one kept, else {"state": "none"}. The job:
        {room, state: queued|waiting|working|done|failed, gates: [{id, ok, detail, state, stage, next}] in the order
        decided, next, verdict, proven, seal, note, doing (what it is running now), waiting_for (why it has not started),
        queued_at, started, ended, repeat}. done = proven and installed; failed = not proven, `next` says what to change."""
        rid = _checked(room_id)
        job = await bg(prover.job, rid)
        return {**job, "kind": "proof"} if job else {"room": rid, "kind": "proof", "state": "none", "gates": [], "next": None}

    @app.post("/api/rooms/{room_id}/inspect")
    async def room_inspect(room_id: str):
        """Ask the Warden to inspect a proven added room; 202 and the inspection's state. 409 when it is not proven,
        broken, being proved, or already inspected now; 503 when Claude is not available to the control room."""
        rid = _checked(room_id)
        row = await bg(dock.row, rid)
        if not row:
            return unknown(rid)
        if inspections.working(rid):
            return _refuse(409, f"the Warden is already inspecting {rid}")
        if row["broken"] or not row["installed"]:
            return _refuse(409, f"{rid} is not proven, so it cannot be inspected: prove it first "
                                f"(POST /api/rooms/{rid}/prove, or hypercube room check {rid})")
        if prover.active(rid):
            return _refuse(409, f"a proof of {rid} is queued or working: ask when it is over")
        st = claudemod.status()
        if not st.get("ready"):
            return _refuse(503, f"Claude is not available to the control room: {st.get('detail')}")
        folder, one = dock.where(rid)
        root = folder or onefile.unpacked_dir(one)
        task = await bg(taskmod.load, root, "added")
        return JSONResponse(inspections.start(rid, root, task), status_code=202)

    @app.get("/api/rooms/{room_id}/inspection")
    async def room_inspection(room_id: str):
        """{state: none|working|done|failed, notes: [{t, note}], problem, hash, model, inspection}: `inspection` is the
        verdict on file (warden.json: {room, hash, verdict, summary, judgments: {fair, sound, sealed, honest, clean},
        findings: [{severity, where, about?, text}], model, at}) with `current`: whether it is for the room as it is now."""
        rid = _checked(room_id)
        st = await bg(inspections.status, rid)
        folder, one = dock.where(rid)
        verdict = None
        if folder or one:
            root = folder or onefile.unpacked_dir(one)
            w = roomsmod._json(root / roomsmod.WARDEN)
            if w:
                try:
                    task = await bg(taskmod.load, root, "added")
                    current = bool((roomsmod.state(task)["warden"] or {}).get("current"))
                except taskmod.TaskError:
                    current = False
                verdict = {**w, "current": current}
        elif st["state"] == "none" and not dock.stock(rid):
            return unknown(rid)
        return {**st, "inspection": verdict}

    @app.delete("/api/rooms/{room_id}/seal")
    async def room_uninstall(room_id: str):
        """Uninstall: remove the seal and the Warden's verdict. The room's own file stays on the dock. 409 while a proof,
        an inspection, a live run or a queued, running or paused campaign uses it. Its dock row."""
        rid = _checked(room_id)
        folder, one = dock.where(rid)
        if not folder and not one:
            return unknown(rid)
        why = await bg(dock.in_use, rid)
        if why:
            return _refuse(409, f"{rid} cannot be uninstalled now: {why}")
        root = folder or onefile.unpacked_dir(one)
        for name in (roomsmod.SEAL, roomsmod.WARDEN):
            p = root / name
            if p.is_file() or p.is_symlink():
                p.unlink()
        return await bg(dock.row, rid)

    @app.delete("/api/rooms/{room_id}")
    async def room_delete(room_id: str):
        """Delete an added room: its folder, or its .room.yaml and the unpacked copy (both, if it is both), its kept
        number, its last proof and inspection records. Stock rooms are refused (403); so is a room in use (409)."""
        rid = _checked(room_id)
        folder, one = dock.where(rid)
        if not folder and not one:
            if dock.stock(rid):
                return _refuse(403, f"{rid} is a stock room: stock rooms are never deleted from here")
            return unknown(rid)
        why = await bg(dock.in_use, rid)
        if why:
            return _refuse(409, f"{rid} cannot be deleted now: {why}")

        def remove() -> list[str]:
            gone = []
            if folder:
                shutil.rmtree(folder)
                gone.append(str(folder))
            if one:
                one.unlink()
                gone.append(str(one))
                shutil.rmtree(onefile.unpacked_dir(one), ignore_errors=True)
            roomsmod.release_number(rid, dock.dir)
            prover.forget(rid)
            inspections.forget(rid)
            return gone
        return {"deleted": rid, "removed": await bg(remove)}

    @app.get("/api/rooms/{room_id}/file")
    async def room_file(room_id: str):
        """The room as one .room.yaml text (a one-file room's own file; a folder room packed), as a download. 422 when a
        folder cannot be packed (a symbolic link, too big), with the reason."""
        rid = _checked(room_id)
        folder, one = dock.where(rid)
        if not folder and not one:
            return unknown(rid)
        try:
            data = await bg(one.read_bytes) if one and not folder else (await bg(onefile.pack, folder)).encode()
        except ValueError as e:
            return _refuse(422, f"{rid} cannot be carried as one file: {e}")
        return Response(data, media_type="application/yaml; charset=utf-8",
                        headers={"Content-Disposition": f'attachment; filename="{rid}{onefile.SUFFIX}"',
                                 "X-Content-Type-Options": "nosniff"})

