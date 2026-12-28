"""Added rooms: start one from a template, prove it, seal it. `hypercube room ...` (cli.py only registers it).

The idea: start from green, stay green, and one command says what to do next. `room new` copies a template that is
already proven; `room check` climbs a ladder of named gates, on paper and then in the cube, and every failure prints
exactly one NEXT line. A room that climbs the whole ladder gets a seal (seal.json): a hash of every file, so any edit
breaks the seal by itself. `state(task)` is the one place every caller (CLI, control room, campaigns) reads a room's
standing from.

Stock rooms (tasks/) are proven by definition. Added rooms live in local/rooms/ (or HC_ROOMS_DIR), never tracked.
"""

from __future__ import annotations

import contextlib
import hashlib
import io
import itertools
import json
import os
import posixpath
import re
import shutil
import sys
import time
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path

import yaml

from . import __version__
from . import onefile
from . import task as taskmod
from .config import PACKAGE_DIR, settings

TEMPLATES = PACKAGE_DIR / "templates" / "rooms"
GUIDE = TEMPLATES / "GUIDE.md"
SEAL = "seal.json"
WARDEN = "warden.json"
LABEL = "room-check"          # what proof runs are labelled; they are baselines, never a subject
ID = re.compile(r"^[a-z0-9][a-z0-9-]*$")
ID_MAX = 40
RESERVED = ("all", "added")   # selectors, so never a room's id
DECOY = re.compile(r"^[a-z0-9][a-z0-9-]*$")
PLACEHOLDER = re.compile(r"__ROOM_[A-Z]+__")
TODO = re.compile(r"\bTODO\b")
GENERIC = {"solve", "prompt", "truth", "task", "test", "tests", "check", "sample", "fixtures", "grader", "solution",
           "decoys", "hidden", "examples"}
UNTRUSTED_MINUTES = 5         # --untrusted: each proof run's time limit
UNTRUSTED_BYTES = 5 * 1024 * 1024
UNTRUSTED_DECOYS = 3           # --untrusted: at most this many decoys, so a proof's time stays bounded
UNTRUSTED_CHECK_SECONDS = 120  # --untrusted: the longest a check may run
STANDARD_DOCKERFILE = onefile.STANDARD_DOCKERFILE
PAPER = ("shape", "yours", "rules", "sealed-off", "portable", "scoring")
CUBE = ("builds", "idle-fails", "reference-passes", "decoys-fail", "steady")


# ---------------- the files of a room ----------------
def _skipped(rel: str) -> bool:
    parts = rel.split("/")
    return rel in (SEAL, WARDEN, onefile.MARKER) or "__pycache__" in parts or rel.endswith(".pyc")


def walk(root: Path) -> list[tuple[str, Path]]:
    """(relative posix path, path) of every file and symlink in a room, sorted, without following any link, leaving
    out the seal, the Warden's verdict and Python's caches."""
    out = []
    for dirpath, dirnames, filenames in os.walk(root, followlinks=False):
        d = Path(dirpath)
        for name in filenames + [n for n in dirnames if (d / n).is_symlink()]:
            p = d / name
            rel = p.relative_to(root).as_posix()
            if not _skipped(rel):
                out.append((rel, p))
        dirnames[:] = [n for n in dirnames if not (d / n).is_symlink() and n != "__pycache__"]
    return sorted(out)


def _bytes(p: Path, limit: int = 32 * 1024 * 1024) -> bytes:
    """A file's bytes, or for a symlink the text of where it points: nothing outside the room is ever read."""
    if p.is_symlink():
        return b"symlink:" + os.readlink(p).encode()
    with open(p, "rb") as f:
        return f.read(limit)


def room_hash(root: Path) -> str:
    """sha256 over the sorted (relative path, bytes) of every file of the room but the seal and the Warden's verdict."""
    h = hashlib.sha256()
    for rel, p in walk(root):
        data = _bytes(p)
        h.update(rel.encode() + b"\0" + str(len(data)).encode() + b"\0" + data)
    return h.hexdigest()


_hashes: dict[str, tuple[tuple, str]] = {}


def current_hash(root: Path) -> str:
    """room_hash, cached against every file's size and modification time."""
    sig = tuple((rel, *(lambda s: (s.st_size, s.st_mtime_ns))(p.lstat())) for rel, p in walk(root))
    hit = _hashes.get(str(root))
    if hit and hit[0] == sig:
        return hit[1]
    h = room_hash(root)
    _hashes[str(root)] = (sig, h)
    return h


def _json(p: Path) -> dict | None:
    try:
        if p.is_symlink():
            return None
        d = json.loads(p.read_text())
        return d if isinstance(d, dict) else None
    except (OSError, ValueError):
        return None


# ---------------- a room's standing ----------------
def state(task: taskmod.Task) -> dict:
    """The single source of a room's standing. Words: stock, draft (no seal), seal broken (edited since), proven,
    verified (proven, and the Warden's verdict is `verified` for this exact hash). `decoys`: each decoy by name, with
    the proof runs it failed in while the seal is current ({name, runs: [run id]})."""
    base = {"origin": task.origin, "template": task.template, "form": task.form,
            "source": str(task.source or task.root), "proven": True, "seal": None, "stale": False,
            "proved_at": None, "gates": [], "warden": None, "state": "stock", "decoys": []}
    if task.origin != "added":
        return base
    h = current_hash(task.root)
    seal = _json(task.root / SEAL)
    proven = bool(seal) and seal.get("hash") == h and seal.get("room") == task.id
    w = _json(task.root / WARDEN)
    warden = None
    if w:
        warden = {"verdict": w.get("verdict"), "current": proven and w.get("hash") == h, "at": w.get("at"),
                  "summary": w.get("summary"), "findings": w.get("findings") or []}
    word = ("verified" if proven and warden and warden["verdict"] == "verified" and warden["current"]
            else "proven" if proven else "seal broken" if seal else "draft")
    proofs = ((seal or {}).get("runs") or {}).get("decoys") or {}
    decoys = [{"name": d, "runs": [r for r in (proofs.get(d) or []) if isinstance(r, str)] if proven else []}
              for d in _decoy_names(task.root)]
    return {**base, "proven": proven, "seal": (str(seal.get("hash") or "")[:8] or None) if seal else None,
            "stale": bool(seal) and not proven, "proved_at": (seal or {}).get("proved_at"),
            "gates": (seal or {}).get("gates") or [], "warden": warden, "state": word, "decoys": decoys}


def _decoy_names(root: Path) -> list[str]:
    """The room's decoys by name (solution/decoys/<name>.sh), for the dossier's Provenance plate."""
    d = Path(root) / "solution" / "decoys"
    try:
        return sorted(p.name[:-3] for p in d.iterdir() if p.suffix == ".sh" and p.is_file() and not p.is_symlink())
    except OSError:
        return []


# ---------------- numbers ----------------
NUMBERS = ".numbers.json"     # in the added-rooms folder: {id: number} for added rooms with no `room:` of their own


def recorded_numbers(rooms_dir: Path | None = None) -> dict[str, int]:
    """The numbers given to added rooms that do not name one: kept so a pasted room keeps its number for good."""
    got = _json(Path(rooms_dir or settings.rooms_dir) / NUMBERS) or {}
    return {k: v for k, v in got.items() if isinstance(k, str) and ID.match(k) and isinstance(v, int)
            and not isinstance(v, bool) and v >= 1}


class _NumbersLock:
    """A lock on the numbers file across processes (the control room and the CLI may both number rooms)."""

    def __init__(self, folder: Path):
        self.path, self.fh = folder / ".numbers.lock", None

    def __enter__(self):
        try:
            import fcntl
            self.fh = open(self.path, "a")
            fcntl.flock(self.fh, fcntl.LOCK_EX)
        except (OSError, ImportError):
            self.fh = None   # a folder that cannot be written: numbers are given, just not kept
        return self

    def __exit__(self, *exc):
        if self.fh:
            self.fh.close()


def _write_numbers(folder: Path, rec: dict[str, int]) -> None:
    try:
        tmp = folder / f".numbers.json.tmp-{os.getpid()}"
        tmp.write_text(json.dumps(dict(sorted(rec.items())), indent=1) + "\n")
        tmp.replace(folder / NUMBERS)
    except OSError:
        pass


def release_number(room_id: str, rooms_dir: Path | None = None) -> None:
    """Free a deleted room's kept number."""
    folder = Path(rooms_dir or settings.rooms_dir)
    if not folder.is_dir():
        return
    with _NumbersLock(folder):
        rec = recorded_numbers(folder)
        if rec.pop(room_id, None) is not None:
            _write_numbers(folder, rec)


def first_added() -> int:
    """The number the first added room gets: the one right after the highest stock room."""
    dirs = [d for d in Path(settings.tasks_dir).glob("*/task.yaml")] if Path(settings.tasks_dir).is_dir() else []
    nums = []
    for y in dirs:
        try:
            m = re.search(r"^room:\s*(\d+)\s*(#.*)?$", y.read_text(), re.M)
        except OSError:
            continue
        if m:
            nums.append(int(m.group(1)))
    return max([*nums, len(dirs) - 1, 0]) + 1


def _kept_exists(folder: Path, room_id: str) -> bool:
    return (folder / room_id).is_dir() or (folder / (room_id + onefile.SUFFIX)).is_file()


def numbers(tasks: list[taskmod.Task], rooms_dir: Path | None = None) -> dict[str, int]:
    """Each room's number: `room:` in its task.yaml, else for a stock room the first free one from 1, and for an added
    room the number it was given the first time it was seen (kept in <rooms_dir>/.numbers.json), else the first free
    one after the highest stock room, which is then kept. A kept number is freed only when its room is deleted, and
    an older room is never moved: a new room whose `room:` is already taken (by a stock room, or by a kept number) gets
    a number of its own here, and the gates refuse to install it until it names a free one."""
    folder = Path(rooms_dir or settings.rooms_dir)
    explicit = {t.id: t.spec["room"] for t in tasks if t.spec.get("room") is not None}
    taken = set(explicit.values())
    rec = recorded_numbers(folder)
    stock_taken = {explicit[t.id] for t in tasks if t.origin == "stock" and t.id in explicit}
    holders = {n: i for i, n in rec.items() if _kept_exists(folder, i) or any(t.id == i for t in tasks)}
    out: dict[str, int] = {}
    for t in tasks:   # a `room:` is honored unless a stock room or an older kept room already holds that number
        if t.origin == "added" and t.id in explicit:
            n = explicit[t.id]
            if n not in stock_taken and holders.get(n, t.id) == t.id:
                out[t.id] = n
    loose = [t for t in tasks if t.origin == "added" and t.id not in out]
    stock_free = (n for n in itertools.count(1) if n not in taken)
    stock_nums = {t.id: explicit[t.id] if t.id in explicit else next(stock_free) for t in tasks if t.origin == "stock"}
    used = stock_taken | set(stock_nums.values()) | set(out.values())
    kept = {i: n for i, n in rec.items() if i not in out}   # a room with a number of its own gives up its kept one
    if loose or kept != rec:
        with _NumbersLock(folder) if folder.is_dir() else contextlib.nullcontext():
            for t in loose:   # first, every room that has a number keeps it
                n = rec.get(t.id)
                if n is not None and n not in used:
                    out[t.id] = n
                    used.add(n)
            reserved = used | set(kept.values())   # a kept number stays the room's while it exists, loaded or not
            free = (n for n in itertools.count(max(first_added(), max(stock_nums.values(), default=0) + 1))
                    if n not in reserved)
            for t in loose:
                if t.id not in out:
                    out[t.id] = kept[t.id] = next(free)
                    used.add(out[t.id])
            if kept != rec and folder.is_dir():
                _write_numbers(folder, kept)
    return {t.id: stock_nums[t.id] if t.id in stock_nums else out[t.id] for t in tasks}


def _declared_numbers_all() -> list[tuple[int, str]]:
    """Every (number, id) written in a task.yaml or a one-file room, stock and added, broken or not, duplicates kept
    (so a clash can be named)."""
    out = []
    for folder, pattern in ((settings.tasks_dir, "*/task.yaml"), (settings.rooms_dir, "*/task.yaml"),
                            (settings.rooms_dir, "*" + onefile.SUFFIX)):
        for y in sorted(Path(folder).glob(pattern)) if Path(folder).is_dir() else []:
            if y.name.startswith(".") or y.parent.name.startswith("."):
                continue
            try:
                m = re.search(r"^room:\s*(\d+)\s*(#.*)?$", y.read_text(), re.M)
            except OSError:
                continue
            if m:
                out.append((int(m.group(1)), y.parent.name if y.name == "task.yaml" else y.name[: -len(onefile.SUFFIX)]))
    named = {i for _, i in out}
    folder = Path(settings.rooms_dir)
    for i, n in recorded_numbers(folder).items():   # kept numbers of added rooms that are still there
        if i not in named and ((folder / i).is_dir() or (folder / (i + onefile.SUFFIX)).is_file()):
            out.append((n, i))
    return out


def _declared_numbers() -> dict[int, str]:
    out = {}
    for n, i in _declared_numbers_all():
        out.setdefault(n, i)
    return out


def next_number() -> int:
    taken = set(_declared_numbers()) | set(recorded_numbers().values())
    return next(n for n in itertools.count(first_added()) if n not in taken)


# ---------------- selectors ----------------
@dataclass
class Catalog:
    """What a selector chooses from: {id: {origin, ready, in_all, proven}}, in room order."""
    rooms: dict[str, dict] = field(default_factory=dict)

    @classmethod
    def from_tasks(cls, tasks: list[taskmod.Task]) -> "Catalog":
        return cls({t.id: {"origin": t.origin, "ready": t.status == "ready", "in_all": t.in_all,
                           "proven": state(t)["proven"]} for t in tasks})

    @classmethod
    def from_ids(cls, ids: list[str]) -> "Catalog":
        """Ready stock rooms by id (what a caller that only knows ids means)."""
        return cls({i: {"origin": "stock", "ready": True, "in_all": True, "proven": True} for i in ids})


@dataclass
class Selection:
    ids: list[str]
    unknown: list[str]      # neither a selector nor a ready room
    unproven: list[str]     # added rooms named that are not proven (left out unless allowed)
    empty_added: bool = False   # `added` was asked for and no added room is proven

    def problems(self) -> list[str]:
        out = []
        if self.unknown:
            out.append("unknown or unready: " + ", ".join(map(str, self.unknown)))
        out += [f'room {i} is not proven: run "hypercube room check {i}"' for i in self.unproven]
        if self.empty_added and not self.ids:
            out.append('`added` names no proven room yet: see "hypercube room list"')
        return out


def select(names: list[str] | str, catalog: Catalog, allow_unproven: bool = False) -> Selection:
    """The one place a list of room names and selectors becomes room ids, for the CLI and for campaigns alike.
    `all` = ready stock rooms whose `all` is not false; `added` = every proven added room; a name is that room.
    Selectors combine (`all added`, `all my-room`). An added room that is not proven is refused unless
    `allow_unproven` (a run by hand)."""
    names = [names] if isinstance(names, str) else list(names or [])
    ids, unknown, unproven, empty_added = [], [], [], False
    for n in names:
        if n == "all":
            ids += [i for i, r in catalog.rooms.items() if r["in_all"]]
        elif n == "added":
            got = [i for i, r in catalog.rooms.items() if r["origin"] == "added" and r["ready"] and r["proven"]]
            empty_added = empty_added or not got
            ids += got
        elif isinstance(n, str) and n in catalog.rooms and catalog.rooms[n]["ready"]:
            r = catalog.rooms[n]
            if r["origin"] == "added" and not r["proven"]:
                unproven.append(n)
                if not allow_unproven:
                    continue
            ids.append(n)
        else:
            unknown.append(n)
    return Selection(list(dict.fromkeys(ids)), list(dict.fromkeys(unknown)), list(dict.fromkeys(unproven)), empty_added)


# ---------------- templates ----------------
def templates() -> dict[str, dict]:
    out = {}
    for d in sorted(TEMPLATES.iterdir()) if TEMPLATES.is_dir() else []:
        meta = _json(d / "template.json")
        if d.is_dir() and meta:
            out[d.name] = {**meta, "dir": d}
    return out


def default_title(room_id: str) -> str:
    words = room_id.replace("-", " ").strip()
    return words[:1].upper() + words[1:]


def render(text: str, room_id: str, title: str, number: int, yaml_file: bool) -> str:
    return (text.replace("__ROOM_ID__", room_id).replace("__ROOM_NUMBER__", str(number))
            .replace("__ROOM_TITLE__", json.dumps(title) if yaml_file else title))


def new(room_id: str, template: str = "answer", title: str | None = None, one_file: bool = False) -> dict:
    """Copy a template into the added-rooms folder, fill its placeholders, give it the next free number. With
    `one_file` the room is written as one text file, <id>.room.yaml, instead of a folder."""
    if len(room_id) > ID_MAX or not ID.match(room_id):
        raise ValueError(f"{room_id!r} cannot be a room id: use lower-case letters, digits and dashes, starting with a "
                         f"letter or digit, at most {ID_MAX} characters (such as parcel-sort)")
    if room_id in RESERVED:
        raise ValueError(f"{room_id!r} is a selector (`all`, `added`), so it cannot be a room id: pick another")
    tpl = templates().get(template)
    if not tpl:
        raise ValueError(f"no template {template!r}: the templates are {', '.join(templates())} (hypercube room templates)")
    if (Path(settings.tasks_dir) / room_id).exists():
        raise ValueError(f"{room_id!r} is a stock room already: pick another id")
    dest = Path(settings.rooms_dir) / room_id
    one = Path(settings.rooms_dir) / (room_id + onefile.SUFFIX)
    for there in (dest, one):
        if there.exists():
            raise ValueError(f"{room_id!r} exists already, at {there}: check it with `hypercube room check {room_id}`, "
                             "or pick another id")
    title = (title or "").strip() or default_title(room_id)
    number = next_number()
    dest.parent.mkdir(parents=True, exist_ok=True)
    tmp = dest.parent / f".{room_id}.new"
    shutil.rmtree(tmp, ignore_errors=True)
    shutil.copytree(tpl["dir"], tmp, ignore=shutil.ignore_patterns("template.json", "__pycache__", "*.pyc"))
    for rel, p in walk(tmp):
        try:
            text = p.read_text()
        except (UnicodeDecodeError, OSError):
            continue
        out = render(text, room_id, title, number, yaml_file=rel == "task.yaml")
        if out != text:
            p.write_text(out)
    if one_file:
        try:
            text = onefile.pack(tmp)
        finally:
            shutil.rmtree(tmp, ignore_errors=True)
        part = one.with_name(f".{one.name}.new")
        part.write_text(text)
        part.rename(one)
        dest = one
    else:
        tmp.rename(dest)
    return {"id": room_id, "dir": dest, "template": template, "number": number, "title": title,
            "steps": tpl.get("steps") or [], "form": "file" if one_file else "folder"}


# ---------------- the gates ----------------
@dataclass
class Gate:
    id: str
    stage: str              # paper or cube
    state: str = "ok"       # ok, fail, or skip (not tried)
    detail: str = ""
    next: str = ""

    @property
    def ok(self) -> bool:
        return self.state == "ok"

    def as_dict(self) -> dict:
        return {"id": self.id, "stage": self.stage, "ok": self.ok if self.state != "skip" else None,
                "state": self.state, "detail": self.detail, "next": self.next}


def _fail(g: Gate, detail: str, next_: str) -> Gate:
    g.state, g.detail, g.next = "fail", detail, next_
    return g


def _collapse(s: str) -> str:
    return " ".join(str(s).split())


def _checks(spec: dict) -> list[dict]:
    g = spec.get("grading") if isinstance(spec.get("grading"), dict) else {}
    cs = g.get("checks") if isinstance(g.get("checks"), list) else []
    return [c for c in cs if isinstance(c, dict)]


def _more(items: list, n: int = 1) -> str:
    return f" (and {len(items) - n} more)" if len(items) > n else ""


@dataclass
class Room:
    """Everything the paper gates read, gathered once without following any link out of the folder."""
    root: Path
    origin: str
    untrusted: bool = False
    spec: dict | None = None
    task: taskmod.Task | None = None
    load_error: str | None = None
    files: list[tuple[str, Path]] = field(default_factory=list)
    form: str = "folder"
    source: Path | None = None
    clash: str | None = None      # the same id as a folder and as a one-file room

    @property
    def id(self) -> str:
        return self.root.name

    def text(self, rel: str) -> str | None:
        p = self.root / rel
        if p.is_symlink() or not p.is_file():
            return None
        try:
            return p.read_bytes()[:UNTRUSTED_BYTES].decode("utf-8")
        except (OSError, UnicodeDecodeError):
            return None

    def decoys(self) -> list[str]:
        return sorted(rel[len("solution/decoys/"):-3] for rel, _ in self.files
                      if rel.startswith("solution/decoys/") and rel.endswith(".sh") and rel.count("/") == 2)


def gather(root: Path, origin: str, untrusted: bool = False) -> Room:
    room = Room(root=root, origin=origin, untrusted=untrusted, files=walk(root))
    raw = room.text("task.yaml")
    if raw is not None:
        try:
            spec = yaml.safe_load(raw)
            room.spec = spec if isinstance(spec, dict) else None
        except yaml.YAMLError:
            room.spec = None
    links = [rel for rel, p in room.files if p.is_symlink()]
    if untrusted and links:
        room.load_error = f"{links[0]} is a symbolic link; a room holds plain files only"
        return room
    hazard = onefile.yaml_hazard(raw, "task.yaml", max_aliases=0) if untrusted and raw is not None else None
    if hazard:   # read before anything walks the spec: a YAML bomb must not cost the host its time
        room.spec, room.load_error = None, hazard
        return room
    try:
        room.task = taskmod.load(root, origin=origin)
    except taskmod.TaskError as e:
        room.load_error = str(e).replace(str(root.resolve()) + "/", "").replace(str(root) + "/", "")
    return room


def gate_shape(room: Room) -> Gate:
    g = Gate("shape", "paper")
    if room.clash:
        return _fail(g, room.clash, "remove one of them: keep either the folder or the .room.yaml file")
    if room.load_error:
        msg = room.load_error
        if "prompt.md missing" in msg:
            return _fail(g, "prompt.md is missing", "write prompt.md: the task, as the subject will read it")
        if "env/Dockerfile missing" in msg:
            return _fail(g, "env/Dockerfile is missing", "put the standard Dockerfile back in env/Dockerfile (copy it from "
                         "any room made with hypercube room new)")
        if "solution/solve.sh missing" in msg:
            return _fail(g, "solution/solve.sh is missing", "write solution/solve.sh: the script that solves the room, run "
                         "in /workspace")
        if "must match folder name" in msg:
            return _fail(g, "the id in task.yaml is not the folder's name", f"set `id: {room.id}` in task.yaml")
        if "symbolic link" in msg:
            return _fail(g, msg, "replace each symbolic link in the room with the file itself")
        if "task.yaml" in msg and "no task.yaml" in msg:
            return _fail(g, "task.yaml is missing", "write task.yaml (start again with hypercube room new <id> if unsure)")
        return _fail(g, f"task.yaml does not load: {msg}", f"fix task.yaml: {msg.split(': ', 1)[-1]}")
    t = room.task
    if t.status != "ready":
        return _fail(g, f"status is {t.status}", "set `status: ready` in task.yaml, or remove the status line")
    if room.origin == "added" and (Path(settings.tasks_dir) / t.id / "task.yaml").exists():
        return _fail(g, f"{t.id} is also a stock room's id",
                     f"start again under another id (hypercube room new <other-id>) and copy your files over")
    n = t.spec.get("room")
    if n is not None:
        other = next((i for num, i in _declared_numbers_all() if num == n and i != t.id), None)
        if other:
            return _fail(g, f"room number {n} is taken by {other}", f"set `room: {next_number()}` in task.yaml (a free number)")
    from . import needs as needsmod
    try:
        wants = needsmod.check(t.spec.get("needs"))
    except needsmod.NeedsError as e:
        return _fail(g, str(e), "fix `needs:` in task.yaml: each need is {id, url, sha256, unpack, strip}")
    g.detail = f"task.yaml loads; {len(t.grading['checks'])} checks" + (f"; needs {', '.join(n['id'] for n in wants)}" if wants else "")
    return g


def gate_yours(room: Room) -> Gate:
    g = Gate("yours", "paper")
    if room.origin != "added":
        g.detail = "a stock room"
        return g
    spec = room.spec
    if spec is None:
        g.state, g.detail = "skip", "not checked: task.yaml does not load"
        return g
    problems, todo = [], []
    name = spec.get("template")
    tpl = templates().get(name) if isinstance(name, str) else None
    unchanged = []
    if tpl:
        for rel in tpl.get("must_change") or []:
            mine, theirs = room.root / rel, tpl["dir"] / rel
            if mine.is_file() and not mine.is_symlink() and theirs.is_file() and mine.read_bytes() == theirs.read_bytes():
                unchanged.append(rel)
    if unchanged:
        problems.append(f"{len(unchanged)} of {len(tpl['must_change'])} files are still the template's example")
    leftovers = []   # the example's names, gone from the room, still named where the room is wired together
    if tpl and not unchanged:
        gone = [rel for rel in tpl.get("must_change") or [] if not (room.root / rel).exists()]
        stems = set()
        for rel in gone:
            stems.add(Path(rel).stem)
            if not (room.root / Path(rel).parent).exists():   # a folder of the example, renamed
                stems.add(Path(rel).parent.name)
        stems = {x for x in stems if len(x) >= 4 and x not in GENERIC}
        for where in ("task.yaml", "solution/solve.sh"):
            text = room.text(where) or ""
            for stem in sorted(stems):
                if re.search(rf"(?<![A-Za-z0-9]){re.escape(stem)}(?![A-Za-z0-9])", text):
                    leftovers.append((where, stem))
    if leftovers:
        where, stem = leftovers[0]
        problems.append(f"{where} still names {stem}, the template's example{_more(leftovers)}")
        todo.append(f"in {where}, change every {stem} to the name you gave it in your own room"
                    + ("" if len(leftovers) == 1 else f" (and also: {', '.join(f'{s} in {w}' for w, s in leftovers[1:])})"))
    for what, value in (("title", spec.get("title")), ("summary", spec.get("summary"))):
        v = str(value or "").strip()
        if not v:
            problems.append(f"no {what}")
            todo.append(f"write a {'one-line summary' if what == 'summary' else 'title'} in task.yaml")
        elif TODO.search(v) or PLACEHOLDER.search(v):
            problems.append(f"the {what} says {'TODO' if TODO.search(v) else 'a placeholder'}")
            todo.append(f"replace the {what} in task.yaml with your own words")
    prompt = room.text("prompt.md") or ""
    if TODO.search(prompt) or PLACEHOLDER.search(prompt):
        problems.append("prompt.md holds a TODO or a placeholder")
        todo.append("remove every TODO and placeholder from prompt.md")
    if not problems:
        g.detail = f"changed from template {name}" if tpl else "not from a template"
        return g
    parts = []
    if unchanged:
        parts.append("make these files your own puzzle (each is still the template's example): " + ", ".join(unchanged))
    parts += todo
    how = f" (how: hypercube room guide {name})" if tpl else ""
    return _fail(g, "; ".join(problems), "; then ".join(parts) + how)


def _example_checks(spec: dict) -> set[str]:
    """The ids of the checks of the template a room grew from, as shipped."""
    tpl = templates().get(spec.get("template")) if isinstance(spec.get("template"), str) else None
    try:
        shipped = yaml.safe_load((tpl["dir"] / "task.yaml").read_text()) if tpl else None
    except (OSError, yaml.YAMLError):
        return set()
    return {c.get("id") for c in _checks(shipped)} if isinstance(shipped, dict) else set()


def gate_rules(room: Room) -> Gate:
    g = Gate("rules", "paper")
    if room.spec is None:
        g.state, g.detail = "skip", "not checked: task.yaml does not load"
        return g
    prompt = _collapse(room.text("prompt.md") or "")
    checks = _checks(room.spec)
    untitled = [c.get("id") for c in checks if not str(c.get("title") or "").strip()]
    missing = [c.get("id") for c in checks if c.get("rule") and _collapse(c["rule"]) not in prompt]
    if untitled:
        return _fail(g, f'check "{untitled[0]}" has no title{_more(untitled)}',
                     f'give check "{untitled[0]}" a title in task.yaml: a few words on what it checks')
    if missing:
        names = ", ".join(f'"{m}"' for m in missing)
        # A check the example came with, whose rule is gone from the prompt, is often a check of the example's puzzle:
        # copying its rule back would pass here and fail in the cube, so say that too.
        stale = [m for m in missing if m in _example_checks(room.spec)]
        also = ""
        if stale:
            them = ", ".join(f'"{m}"' for m in stale)
            also = (f"; if check{'s' if len(stale) > 1 else ''} {them} still check{'' if len(stale) > 1 else 's'} the "
                    "example's puzzle, rewrite it in task.yaml for yours (its id, title, args and rule) or remove it")
        return _fail(g, f'check "{missing[0]}": its rule is not a sentence in prompt.md{_more(missing)}',
                     ((f'copy the rule of check {names} into prompt.md word for word, or change the rule to a sentence '
                       "that is there") if len(missing) == 1 else
                      (f"copy the rules of checks {names} into prompt.md word for word, or change each rule to a sentence "
                       "that is there")) + also)
    if not any(c.get("rule") for c in checks):
        first = checks[0].get("id") if checks else None
        return _fail(g, "no check carries a rule", (f'give check "{first}" a `rule`, ' if first else "give a check a `rule`, ")
                     + "which is one sentence copied word for word out of prompt.md")
    g.detail = f"{sum(1 for c in checks if c.get('rule'))} of {len(checks)} checks quote their rule"
    return g


def gate_sealed_off(room: Room) -> Gate:
    g = Gate("sealed-off", "paper")
    hidden = {}
    for rel, p in room.files:
        if rel.startswith(("grader/", "solution/")) and not p.is_symlink():
            data = _bytes(p)
            if len(data) > 16:
                hidden.setdefault(hashlib.sha256(data).hexdigest(), rel)
    for rel, p in room.files:
        if rel.startswith(("env/", "fixtures/")) and not p.is_symlink():
            twin = hidden.get(hashlib.sha256(_bytes(p)).hexdigest())
            if twin:
                return _fail(g, f"{rel} is the same file as {twin}",
                             f"remove {rel}, or make it different: the subject can read everything under fixtures/ and "
                             f"env/, so it must not hold what {twin} holds")
    docker = room.text("env/Dockerfile") or ""
    m = re.search(r"\b(grader|solution)\b", docker, re.I)
    if m:
        return _fail(g, f"env/Dockerfile mentions {m.group(1)}",
                     f"remove every mention of {m.group(1)} from env/Dockerfile: the room's image must not hold the answers")
    g.detail = "nothing of grader/ or solution/ is in the subject's reach"
    return g


HOME = re.compile(r"(?<![\w.])(/home/|/Users/|[A-Za-z]:\\+Users\\+)([A-Za-z0-9_][\w.-]*)")
EMAIL = re.compile(r"(?<![\w.+-])([A-Za-z0-9][\w.+-]*)@((?:[A-Za-z0-9-]+\.)+[A-Za-z]{2,})\b")
IPV4 = re.compile(r"(?<![\d.])(\d{1,3})\.(\d{1,3})\.(\d{1,3})\.(\d{1,3})(?![\d.])")
TAILNET = re.compile(r"\b([\w-]+\.)+ts\.net\b", re.I)
KEYS = re.compile(r"\b(sk-[A-Za-z0-9_-]{20,}|sk-ant-[A-Za-z0-9_-]{10,}|ghp_[A-Za-z0-9]{30,}|github_pat_[A-Za-z0-9_]{20,}"
                  r"|gho_[A-Za-z0-9]{30,}|glpat-[A-Za-z0-9_-]{20,}|AKIA[0-9A-Z]{16}|xox[abprs]-[A-Za-z0-9-]{10,}"
                  r"|AIza[0-9A-Za-z_-]{35}|hf_[A-Za-z0-9]{30,})\b|-----BEGIN [A-Z ]*PRIVATE KEY-----"
                  r"|\bBearer\s+[A-Za-z0-9._~+/=-]{24,}")
MADE_UP_USERS = {"me", "user", "you", "someone", "example", "shared", "public"}


def _example_domain(domain: str) -> bool:
    d = domain.lower()
    return any(x in ("example", "localhost", "invalid", "test") for x in d.split(".")) or \
        d.endswith(("example.com", "example.org", "example.net"))


def _private(a: int, b: int) -> bool:
    return a == 10 or (a == 172 and 16 <= b <= 31) or (a == 192 and b == 168) or (a == 100 and 64 <= b <= 127) \
        or (a == 169 and b == 254)


def portable_problems(rel: str, text: str) -> list[tuple[str, str, str]]:
    """[(line, what was found, the made-up value to use instead)] for one text file."""
    found = []
    for n, line in enumerate(text.splitlines(), 1):
        for m in HOME.finditer(line):
            if m.group(2).lower() not in MADE_UP_USERS:
                found.append((n, f"a home-folder path ({m.group(0)})", "/home/me"))
        for m in EMAIL.finditer(line):
            if not _example_domain(m.group(2)) and m.group(1).lower() not in ("git", "noreply", "no-reply"):
                found.append((n, f"an email address ({m.group(0)})", "user@example.com"))
        for m in IPV4.finditer(line):
            parts = [int(x) for x in m.groups()]
            if all(x <= 255 for x in parts) and _private(parts[0], parts[1]):
                found.append((n, f"a private address ({m.group(0)})", "a documentation address such as 192.0.2.10 or "
                              "203.0.113.5"))
        for m in TAILNET.finditer(line):
            if "example" not in m.group(0).lower():
                found.append((n, f"a tailnet host name ({m.group(0)})", "box.example.ts.net"))
        for m in KEYS.finditer(line):
            found.append((n, f"something that looks like a key ({m.group(0)[:12]}...)", "nothing: a room never holds a key"))
    return found


def gate_portable(room: Room) -> Gate:
    g = Gate("portable", "paper")
    for rel, p in room.files:
        if p.is_symlink():
            continue
        try:
            text = _bytes(p, UNTRUSTED_BYTES).decode("utf-8")
        except (UnicodeDecodeError, OSError):
            continue
        found = portable_problems(rel, text)
        if found:
            line, what, instead = found[0]
            return _fail(g, f"{rel} line {line} holds {what}{_more(found)}",
                         f"replace it in {rel} line {line} with a made-up value: {instead}")
    g.detail = "no machine's or person's details found"
    return g


def gate_scoring(room: Room) -> Gate:
    g = Gate("scoring", "paper")
    if room.spec is None:
        g.state, g.detail = "skip", "not checked: task.yaml does not load"
        return g
    checks = _checks(room.spec)
    grading = room.spec.get("grading") if isinstance(room.spec.get("grading"), dict) else {}

    def weight(c):   # as grading.py works it out
        return c.get("weight", 0.0 if (c.get("required") or c.get("penalty")) else 1.0)
    counted = [c for c in checks if (c.get("required") or (weight(c) or 0) > 0) and c.get("type") != "llm_judge"]
    if not counted:
        return _fail(g, "no check counts: none is required and none has a weight above 0 (a judge check is skipped "
                        "without a judge)", 'make a check count: give it `required: true` or a `weight:` above 0')
    threshold = grading.get("pass_threshold", 1.0)
    if isinstance(threshold, (int, float)) and threshold <= 0 and not any(c.get("required") for c in checks):
        return _fail(g, "pass_threshold is 0 and no check is required, so anything passes",
                     "raise pass_threshold in task.yaml (1.0 means every counted check must pass), or make a check required")
    if (room.text("env/Dockerfile") or "") == STANDARD_DOCKERFILE:   # then fixtures/ is all /workspace starts with
        import fnmatch
        there = ["/workspace/" + rel[len("fixtures/"):] for rel, _ in room.files if rel.startswith("fixtures/")]
        for c in checks:
            if c.get("type") == "integrity" and isinstance(c.get("paths"), list):
                if not any(fnmatch.fnmatch(w, str(pat)) for pat in c["paths"] for w in there):
                    return _fail(g, f'check "{c.get("id")}" protects {", ".join(map(str, c["paths"]))}, and fixtures/ holds no such file',
                                 f'point the paths of check "{c.get("id")}" in task.yaml at files the room starts with '
                                 "(fixtures/x is /workspace/x)")
    decoys = room.decoys()
    bad = [d for d in decoys if not DECOY.match(d)]
    if bad:
        return _fail(g, f"decoy name {bad[0]!r} is not lower-case words and dashes",
                     f"rename solution/decoys/{bad[0]}.sh to lower-case letters, digits and dashes, such as only-examples.sh")
    if not decoys and room.origin == "added":
        return _fail(g, "no decoy in solution/decoys/",
                     "write solution/decoys/<name>.sh: a believable wrong solution the room must catch (the guide says how: "
                     "hypercube room guide)")
    g.detail = f"{len(counted)} checks count; {len(decoys)} decoy{'' if len(decoys) == 1 else 's'}"
    return g


def gate_contained(room: Room) -> Gate:
    """--untrusted: the room was written by a subject under test, so nothing it wrote may run outside a sandbox."""
    g = Gate("contained", "paper")
    links = [rel for rel, p in room.files if p.is_symlink()]
    if links:
        return _fail(g, f"{links[0]} is a symbolic link", f"replace {links[0]} with the file itself")
    size = sum(p.lstat().st_size for _, p in room.files)
    if size >= UNTRUSTED_BYTES:
        return _fail(g, f"the room holds {size // 1024} KB; the limit is {UNTRUSTED_BYTES // 1024} KB",
                     "make the room smaller: generate big inputs in solution or grader scripts instead of storing them")
    docker = room.root / "env" / "Dockerfile"
    if docker.is_file() and docker.read_bytes() != STANDARD_DOCKERFILE.encode():
        return _fail(g, "env/Dockerfile is not the standard one",
                     "put the standard Dockerfile back in env/Dockerfile, exactly as hypercube room new wrote it")
    extra = [rel for rel, _ in room.files if rel.startswith("env/") and rel != "env/Dockerfile"]
    if extra:
        return _fail(g, f"{extra[0]} is in env/; only the Dockerfile may be there",
                     f"move {extra[0]} to fixtures/ (the subject gets it in /workspace) or remove it")
    if any(rel.startswith("services/") for rel, _ in room.files):
        return _fail(g, "the room has services/", "remove services/: a room made here runs on its own")
    spec = room.spec or {}
    for c in _checks(spec):
        if c.get("where") == "host":
            return _fail(g, f'check "{c.get("id")}" runs on the host', f'remove `where: host` from check "{c.get("id")}"')
        if c.get("type") in ("browser", "llm_judge", "http"):
            return _fail(g, f'check "{c.get("id")}" is a {c.get("type")} check',
                         f'make check "{c.get("id")}" a command, file, pytest or integrity check')
    grading = spec.get("grading") if isinstance(spec.get("grading"), dict) else {}
    for key, where in (("services", spec), ("ready", spec), ("shots", grading)):
        if where.get(key):
            return _fail(g, f"task.yaml has `{key}`", f"remove `{key}` from task.yaml")
    net = spec.get("network") if isinstance(spec.get("network"), dict) else {}
    if net.get("mode", "offline") != "offline" or net.get("allow"):
        return _fail(g, "the room is not offline", "set `network: {mode: offline}` in task.yaml")
    if "resources" in spec:   # to Docker a zero or negative limit is no limit at all, so none is taken from here
        return _fail(g, "task.yaml sets `resources`", "remove `resources` from task.yaml (the defaults are enough)")
    watch = spec.get("watch") if isinstance(spec.get("watch"), list) else []
    if any(posixpath.normpath(str(w)) != "/workspace" and not posixpath.normpath(str(w)).startswith("/workspace/")
           for w in watch):
        return _fail(g, "`watch` looks outside /workspace", "remove `watch` from task.yaml, or keep it under /workspace")
    for c in _checks(spec):
        t = c.get("timeout", 300 if c.get("type") == "pytest" else 120)
        if not isinstance(t, (int, float)) or t > UNTRUSTED_CHECK_SECONDS:
            return _fail(g, f'check "{c.get("id")}" may run for {t} seconds; the limit is {UNTRUSTED_CHECK_SECONDS}',
                         f'set `timeout: {UNTRUSTED_CHECK_SECONDS}` or less on check "{c.get("id")}"')
    if len(room.decoys()) > UNTRUSTED_DECOYS:
        return _fail(g, f"the room has {len(room.decoys())} decoys; the limit is {UNTRUSTED_DECOYS}",
                     f"keep at most {UNTRUSTED_DECOYS} decoys in solution/decoys/: the most believable ones")
    g.detail = "nothing in it runs outside a sandbox"
    return g


# ---------------- the cube ----------------
def _first_line(s) -> str:
    """The line that says what happened: the first, or for a Python traceback the last (the error itself)."""
    ls = [x.strip() for x in str(s or "").splitlines() if x.strip()]
    if any(x.startswith("Traceback (most recent call last)") for x in ls):
        tail = [x for x in ls if not x.startswith("---")]
        return tail[-1][:240] if tail else ""
    return (ls[0] if ls else "")[:240]


def _last_line(s) -> str:
    ls = [x.strip() for x in str(s or "").splitlines() if x.strip()]
    return (ls[-1] if ls else "no output")[:240]


def _passed_without_work(r: dict) -> list[str]:
    cs = [c for c in r.get("checks") or [] if c.get("passed") and not c.get("skipped")]
    named = [c["id"] for c in cs if c.get("type") != "integrity"]
    return named or [c["id"] for c in cs]


def _infra(r: dict, manifest: dict) -> str | None:
    if manifest.get("harness_error"):
        return f"the harness failed: {_first_line(manifest['harness_error'])}"
    if r.get("infra_errors"):
        cid = r["infra_errors"][0]
        c = next((c for c in r.get("checks") or [] if c["id"] == cid), None)
        return f'check "{cid}" hit an infra error: {_first_line(c and c.get("detail"))}' if c else f"infra error: {cid}"
    return None


def judge_idle(runs: list[dict]) -> Gate:
    g = Gate("idle-fails", "cube")
    for run in runs:
        r, m = run["result"], run["manifest"]
        why = _infra(r, m)
        if why:
            return _fail(g, why, "fix the grader so it runs cleanly on an untouched room (a missing file is a fail, "
                                 "printed as {\"score\": 0, ...}, never a crash)")
        if r.get("passed"):
            let = _passed_without_work(r)
            return _fail(g, f"the idle subject passed: {', '.join(let)} passed with no work done",
                         f'make check "{let[0]}" fail when the subject did nothing: its grader must look for the '
                         "subject's work" if let else "make a check fail when the subject did nothing")
    g.detail = f"failed in {len(runs)} of {len(runs)} runs"
    return g


def judge_reference(runs: list[dict]) -> Gate:
    g = Gate("reference-passes", "cube")
    for run in runs:
        r, m = run["result"], run["manifest"]
        why = _infra(r, m)
        if why:
            return _fail(g, why, "fix the grader so it runs cleanly: it must print a last line of JSON "
                                 "{\"score\": 0..1, \"detail\": \"...\"}")
        bad = [c for c in r.get("checks") or [] if not c.get("passed") and not c.get("skipped")]
        agent = m.get("agent_result") or {}
        if bad and agent.get("status") == "error":   # the script broke: that comes first
            said = _last_line(agent.get("tail"))
            return _fail(g, f'solve.sh exited {agent.get("exit_code")} ({said}) and the reference failed check "{bad[0]["id"]}"',
                         f"make solution/solve.sh run to the end (it runs in /workspace, and solution/ is /hc/solution while it "
                         f"runs): it stopped with: {said}")
        if bad:
            c = bad[0]
            return _fail(g, f'the reference failed check "{c["id"]}": {_first_line(c.get("detail"))}',
                         f'check "{c["id"]}" says: {_first_line(c.get("detail"))}. Make solution/solve.sh produce what it '
                         "wants, or fix the check if it is the one that is wrong")
        if not r.get("passed") or (r.get("score") or 0) < 0.999:
            return _fail(g, f"the reference scored {r.get('score')}",
                         "make solution/solve.sh pass every check at full score")
    g.detail = f"passed at full score in {len(runs)} of {len(runs)} runs"
    return g


def judge_decoys(decoys: dict[str, list[dict]]) -> Gate:
    g = Gate("decoys-fail", "cube")
    for name, runs in decoys.items():
        for run in runs:
            r, m = run["result"], run["manifest"]
            why = _infra(r, m)
            if why:
                return _fail(g, f"decoy {name}: {why}", "fix the grader so it runs cleanly whatever the subject left behind")
            agent = m.get("agent_result") or {}
            if agent.get("status") == "error":
                return _fail(g, f"decoy {name} crashed (exit {agent.get('exit_code')}: {_last_line(agent.get('tail'))}), "
                                "so it proves nothing",
                             f"make solution/decoys/{name}.sh run to the end: it must leave a wrong solution, not an error")
            if r.get("passed"):
                let = _passed_without_work(r)
                return _fail(g, f"decoy {name} passed: every check let it through ({', '.join(let)})",
                             f"add or tighten a check so decoy {name} fails: it breaks a rule of prompt.md, so the check "
                             "for that rule must catch it")
    n = sum(len(v) for v in decoys.values())
    g.detail = f"{len(decoys)} decoy{'' if len(decoys) == 1 else 's'} failed in {n} of {n} runs"
    return g


def judge_steady(groups: dict[str, list[dict]], repeat: int) -> Gate:
    from . import stability
    g = Gate("steady", "cube")
    for who, runs in groups.items():
        for cid, counts in stability.per_check([x["result"] for x in runs]).items():
            if len(counts) > 1:
                return _fail(g, f'check "{cid}" under {who}: {stability.cell(counts, len(runs))}',
                             f'make check "{cid}" give the same result every time: a grader or solution that depends on '
                             "time, randomness or order is flaky")
    g.detail = f"every check came out the same in all {repeat} runs"
    return g


# ---------------- the ladder ----------------
@dataclass
class Outcome:
    room: str
    origin: str
    template: str | None
    gates: list[Gate]
    untrusted: bool = False
    static: bool = False
    form: str = "folder"
    source: str | None = None
    cube: str = "not tried"          # tried, not tried, unavailable
    proven: bool = False
    seal: str | None = None
    verdict: str = ""
    next: str = ""
    note: str = ""
    runs: dict = field(default_factory=dict)
    exit: int = 1

    def as_dict(self) -> dict:
        return {"room": self.room, "origin": self.origin, "template": self.template, "form": self.form,
                "source": self.source, "untrusted": self.untrusted,
                "static": self.static, "cube": self.cube, "gates": [g.as_dict() for g in self.gates], "next": self.next,
                "note": self.note or None, "verdict": self.verdict, "proven": self.proven, "seal": self.seal,
                "runs": self.runs, "exit": self.exit}


@dataclass
class Found:
    root: Path | None
    origin: str
    form: str = "folder"
    source: Path | None = None
    error: str | None = None      # a one-file room that cannot be unpacked
    clash: str | None = None


def find(name: str) -> Found | None:
    """A room for `room check`: an added room by id first (a folder, or a one-file room, which is unpacked), so a
    clash with a stock id is found and named; then a stock room; then a folder."""
    if "/" not in name and name not in (".", ".."):
        folder, one = Path(settings.rooms_dir) / name, Path(settings.rooms_dir) / (name + onefile.SUFFIX)
        if folder.is_dir():
            clash = (f"{name} is both a folder ({name}/) and a one-file room ({one.name})" if one.is_file() else None)
            return Found(folder, "added", "folder", folder, clash=clash)
        if one.is_file():
            try:
                return Found(onefile.unpack(one), "added", "file", one)
            except (onefile.OneFileError, OSError) as e:
                return Found(None, "added", "file", one, error=str(e))
        if (Path(settings.tasks_dir) / name).is_dir():
            return Found(Path(settings.tasks_dir) / name, "stock", "folder", Path(settings.tasks_dir) / name)
    p = Path(name)
    if p.is_dir():
        try:
            origin = taskmod.locate(p)[1] if (p / "task.yaml").exists() else "added"
        except taskmod.TaskError:
            origin = "added"
        src = onefile.source_of(p)
        return Found(p, origin, "file" if src else "folder", src or p)
    return None


def _in_file(text: str, room: Room) -> str:
    """For a one-file room, a message's paths as the author sees them: `files: grader/check.py`, `prompt:`, the top."""
    rels = sorted({rel for rel, _ in room.files} | {"task.yaml", "prompt.md"}, key=len, reverse=True)
    pattern = re.compile(r"(?<![\w/.-])(" + "|".join(map(re.escape, rels)) + r")(?![\w/-]|\.\w)")
    names = {"task.yaml": "the fields at the top", "prompt.md": "the text under `prompt`"}
    return pattern.sub(lambda m: names.get(m.group(1), f"files: {m.group(1)}"), text)


def _for_author(g: Gate, room: Room) -> Gate:
    """A failed gate of a one-file room, its paths put as the author sees them, and which file to edit."""
    if room.form == "file" and g.state == "fail":
        g.detail = _in_file(g.detail, room)
        g.next = _in_file(g.next, room) + (f" (edit {room.source})" if g.next else "")
    return g


def paper(room: Room) -> list[Gate]:
    gates = [gate_shape(room), gate_yours(room), gate_rules(room), gate_sealed_off(room), gate_portable(room),
             gate_scoring(room)]
    if room.untrusted:
        gates.append(gate_contained(room))
    return gates


def check(name: str, *, static: bool = False, repeat: int = 2, untrusted: bool = False, skip: tuple = (),
          say=None) -> Outcome:
    """Climb the ladder. `say(gate)` is called as each gate is decided (to print as it goes); `skip` names gates to
    leave out (only for proving a template as shipped, whose example is by design not yet anyone's own)."""
    say = say or (lambda *_: None)
    found = find(name)
    if not found:
        out = Outcome(name, "unknown", None, [], untrusted=untrusted, static=static)
        out.verdict = f"NOT PROVEN: there is no room {name}."
        out.next = (f"see the rooms with: hypercube room list, or start this one with: hypercube room new {name}"
                    if ID.match(name) else "see the rooms with: hypercube room list")
        return out
    if found.error:   # a one-file room that does not unpack: its reason is the shape failure
        out = Outcome(name, found.origin, None, [], untrusted=untrusted, static=static, form="file",
                      source=str(found.source))
        g = _fail(Gate("shape", "paper"), found.error, f"fix it in {found.source}: {found.error}")
        out.gates = [g] + [Gate(i, "paper", "skip", "not checked: the file does not unpack") for i in PAPER[1:]]
        if untrusted:
            out.gates.append(Gate("contained", "paper", "skip", "not checked: the file does not unpack"))
        for x in out.gates:
            say(x)
        out.gates += [Gate(i, "cube", "skip", "not tried") for i in CUBE]
        out.verdict = f"NOT PROVEN: 1 of {len(out.gates) - len(CUBE)} gates on paper failed. The cube was not tried."
        out.next = g.next
        return out
    root, origin = found.root, found.origin
    room = gather(root, origin, untrusted)
    room.form, room.source, room.clash = found.form, found.source, found.clash
    tpl = (room.spec or {}).get("template") if room.spec else None
    out = Outcome(room.id, origin, tpl if isinstance(tpl, str) else None, [], untrusted=untrusted, static=static,
                  form=found.form, source=str(found.source or root))
    start_hash = room_hash(root)
    for g in paper(room):
        if g.id in skip:
            continue
        out.gates.append(_for_author(g, room))
        say(g)
    failed = [g for g in out.gates if g.state == "fail"]
    cube_gates = [Gate(i, "cube", "skip", "not tried") for i in CUBE]
    if failed:
        out.gates += cube_gates
        out.verdict = f"NOT PROVEN: {len(failed)} of {len(out.gates) - len(CUBE)} gates on paper failed. The cube was not tried."
        out.next = failed[0].next
        return out
    on_paper = len(out.gates)
    from . import docker as dk
    problem = None if static else dk.available()
    if static or problem:
        out.gates += cube_gates
        out.cube = "not tried" if static else "unavailable"
        out.static, out.exit = True, 0
        out.verdict = f"PASSES ON PAPER: {room.id}, all {on_paper} gates on paper. The cube was not tried."
        if problem and os.environ.get("HC_CUBE_LATER"):   # a place with no Docker whose rooms are proven afterwards
            out.note = "there is no Docker here, so only the gates on paper were checked: the cube is tried after you finish"
            out.next = "nothing more: the room passes on paper"
        elif problem:
            out.note = (f"the cube cannot be tried here (docker: {_first_line(problem)}): only the gates on paper were "
                        "checked")
            out.next = f"prove it in the cube on a machine with Docker: hypercube room check {room.id}"
        else:
            out.next = f"prove it in the cube: hypercube room check {room.id}"
        return out
    return _cube(room, out, repeat, untrusted, start_hash, say)


def _cube(room: Room, out: Outcome, repeat: int, untrusted: bool, start_hash: str, say) -> Outcome:
    from . import adapters, runner
    task = room.task
    out.cube = "tried"
    note = lambda s: print(f"  ...   {s}", file=sys.stderr, flush=True)  # noqa: E731
    gates: dict[str, Gate] = {}
    note("building the room's image")
    log_dir = Path(settings.runs_dir) / "_builds"
    try:
        log_dir.mkdir(parents=True, exist_ok=True)
        runner.build_task(task, log_dir)
        gates["builds"] = Gate("builds", "cube", detail="the image builds")
    except Exception as e:   # a build that fails is the room's problem, said in one line
        lines = [x for x in str(e).splitlines() if x.strip()]
        why = next((x for x in reversed(lines) if re.search(r"error|failed|not found", x, re.I)), lines[-1] if lines else str(e))
        gates["builds"] = _fail(Gate("builds", "cube"), f"the image does not build: {why.strip()[:240]}",
                                f"fix env/Dockerfile so the image builds (its log: {log_dir / f'build-task-{task.id}.log'})")
    say(_for_author(gates["builds"], room))
    if not gates["builds"].ok:
        out.gates += [gates["builds"]] + [Gate(i, "cube", "skip", "not tried") for i in CUBE[1:]]
        return _finish(out, room, start_hash, repeat)
    timeout = UNTRUSTED_MINUTES if untrusted else None
    subjects = [("idle", lambda: adapters.NoopAdapter()), ("reference", lambda: adapters.ReferenceAdapter())]
    subjects += [(f"decoy {d}", (lambda d=d: adapters.DecoyAdapter(d))) for d in room.decoys()]
    runs: dict[str, list[dict]] = {who: [] for who, _ in subjects}

    def round_(i):
        for who, make in subjects:
            note(f"run {i} of {repeat}: the {who} subject" if not who.startswith("decoy") else f"run {i} of {repeat}: {who}")
            runs[who].append(runner.run(task, make(), label=LABEL, quiet=True, timeout_minutes=timeout,
                                        shots=not untrusted))

    round_(1)
    decoys = {who[len("decoy "):]: v for who, v in runs.items() if who.startswith("decoy ")}
    gates["idle-fails"], gates["reference-passes"], gates["decoys-fail"] = \
        judge_idle(runs["idle"]), judge_reference(runs["reference"]), judge_decoys(decoys)
    if all(gates[k].ok for k in ("idle-fails", "reference-passes", "decoys-fail")) and repeat > 1:
        for i in range(2, repeat + 1):
            round_(i)
        decoys = {who[len("decoy "):]: v for who, v in runs.items() if who.startswith("decoy ")}
        gates["idle-fails"], gates["reference-passes"], gates["decoys-fail"] = \
            judge_idle(runs["idle"]), judge_reference(runs["reference"]), judge_decoys(decoys)
        gates["steady"] = judge_steady({"the idle subject": runs["idle"], "the reference": runs["reference"],
                                        **{f"decoy {k}": v for k, v in decoys.items()}}, repeat)
    else:
        gates["steady"] = Gate("steady", "cube", "skip", "not tried: --repeat 1" if repeat <= 1 else
                               "not tried: an earlier gate failed")
    for k in CUBE[1:]:
        say(_for_author(gates[k], room))
    out.gates += [gates[k] for k in CUBE]
    ids = lambda rs: [r["manifest"]["run_id"] for r in rs]  # noqa: E731
    out.runs = {"idle": ids(runs["idle"]), "reference": ids(runs["reference"]),
                "decoys": {k: ids(v) for k, v in decoys.items()}}
    return _finish(out, room, start_hash, repeat)


def _finish(out: Outcome, room: Room, start_hash: str, repeat: int) -> Outcome:
    cube = [g for g in out.gates if g.stage == "cube"]
    failed = [g for g in cube if g.state == "fail"]
    if failed:
        out.verdict = f"NOT PROVEN: {len(failed)} of {len(cube)} gates in the cube failed."
        out.next = failed[0].next
        return out
    if room_hash(room.root) != start_hash:
        out.verdict = "NOT PROVEN: the room changed while it was being checked."
        out.next = f"check it again: hypercube room check {room.id}"
        return out
    out.proven, out.exit = True, 0
    tail = "  |  optional: hypercube room inspect " + room.id
    out.next = (f"it can run now: hypercube campaign start {room.id} --agent-cmd '<command>' --harness <program> "
                f"--model <model>{tail if room.origin == 'added' else ''}")
    if room.origin != "added":
        out.verdict = f"PROVEN  {room.id}  (a stock room: no seal is written)"
        return out
    seal = {"room": room.id, "version": room.task.version, "hash": start_hash, "hypercube": __version__,
            "proved_at": datetime.now(timezone.utc).isoformat(timespec="seconds"), "repeat": repeat,
            "untrusted": out.untrusted, "gates": [{"id": g.id, "ok": g.ok if g.state != "skip" else None, "detail": g.detail}
                                                  for g in out.gates],
            "runs": out.runs}
    (room.root / SEAL).write_text(json.dumps(seal, indent=1) + "\n")
    out.seal = start_hash[:8]
    out.verdict = f"PROVEN  {room.id}  seal {out.seal}"
    return out


# ---------------- printing ----------------
MARK = {"ok": "ok", "fail": "FAIL", "skip": "--"}


def gate_line(g: Gate) -> str:
    detail = g.detail if g.state != "ok" else ""
    return f"  {MARK[g.state]:<5} {g.id:<17}{detail}".rstrip()


def header(out_or_name, origin: str | None = None, template: str | None = None) -> str:
    bits = origin or "?"
    if template:
        bits += f", from template: {template}"
    return f"room check: {out_or_name}  ({bits})"


# ---------------- commands (cli.py registers them) ----------------
def cmd_templates(a) -> None:
    ts = templates()
    width = max((len(n) for n in ts), default=8)
    for name, t in ts.items():
        print(f"{name:<{width}}  {t.get('summary', '')}")
    print(f"NEXT: start a room from one: hypercube room new <id> --template {next(iter(ts), 'answer')}")


def cmd_new(a) -> None:
    try:
        made = new(a.id, a.template, a.title, one_file=a.one_file)
    except ValueError as e:
        print(f"room new: {e}", file=sys.stderr)
        sys.exit(1)
    print(f"new room: {made['id']}  (added, from template: {made['template']}), room {made['number']}")
    if made["form"] == "file":
        print(f"file: {made['dir']}")
        print("it is one text file: task.yaml's fields at the top, the prompt under `prompt: |`, every other file under "
              "`files:` by its path")
    else:
        print(f"folder: {made['dir']}")
    print("steps:")
    for i, s in enumerate(made["steps"], 1):
        print(f"  {i}. {s}")
    print(f"NEXT: hypercube room check {made['id']}")


def cmd_check(a) -> None:
    if a.repeat < 1:
        sys.exit("--repeat takes a number of runs, 1 or more")
    printed = {"head": False}
    as_json = a.json

    def say(g: Gate):
        if as_json:
            return
        if not printed["head"]:
            printed["head"] = True
        if g.stage == "paper" and not printed.get("paper"):
            printed["paper"] = True
            print("on paper")
        if g.stage == "cube" and not printed.get("cube"):
            printed["cube"] = True
            print("in the cube")
        print(gate_line(g), flush=True)

    # The header comes first, before any gate: work out what the room is without running anything.
    found = find(a.id)
    if not as_json:
        if found and found.root:
            try:
                spec = yaml.safe_load((found.root / "task.yaml").read_text()) or {}
            except Exception:
                spec = {}
            tpl = spec.get("template") if isinstance(spec, dict) else None
            origin = found.origin + (", one file" if found.form == "file" else "")
            print(header(found.root.name, origin, tpl if isinstance(tpl, str) else None), flush=True)
        elif found:
            print(header(a.id, f"{found.origin}, one file"), flush=True)
        else:
            print(f"room check: {a.id}", flush=True)
    out = check(a.id, static=a.static, repeat=a.repeat, untrusted=a.untrusted, say=say)
    if as_json:
        print(json.dumps(out.as_dict(), indent=1))
        sys.exit(out.exit)
    if out.note:
        print(out.note)
    print(f"NEXT: {out.next}")
    print(out.verdict)
    sys.exit(out.exit)


def listing() -> tuple[list[dict], list[dict]]:
    """(every room with its number, origin and state; the added rooms that could not be loaded)."""
    problems: list = []
    tasks = taskmod.discover(problems)
    nums = numbers(tasks)
    rows = []
    for t in tasks:
        st = state(t)
        rows.append({"id": t.id, "room": nums[t.id], "origin": t.origin, "status": t.status, "state": st["state"],
                     "seal": st["seal"], "template": t.template, "all": t.in_all, "form": t.form,
                     "source": str(t.source or t.root)})
    rows.sort(key=lambda r: (r["origin"] != "stock", r["room"], r["id"]))
    return rows, problems


def cmd_list(a) -> None:
    rows, problems = listing()
    if getattr(a, "json", False):
        print(json.dumps({"rooms": rows, "problems": problems}, indent=1))
        return
    for r in rows:
        word = (r["status"] if r["origin"] == "stock" else r["state"] if r["status"] == "ready"
                else f"{r['state']} ({r['status']})")
        extra = []
        if r["origin"] == "stock" and not r["all"] and r["status"] == "ready":
            extra.append("not in all")
        if r["seal"]:
            extra.append(f"seal {r['seal']}")
        if r["template"]:
            extra.append(f"from {r['template']}")
        if r["form"] == "file":
            extra.append("one file")
        if r["origin"] == "added" and r["state"] in ("draft", "seal broken"):
            extra.append(f"prove it: hypercube room check {r['id']}")
        print(f"{r['room']:>4}  {r['id']:<26} {r['origin']:<6} {word:<12} {'  '.join(extra)}".rstrip())
    for p in problems:
        print(f"   -  {p['id']:<26} added  broken       {_first_line(p['problem'])}")


def cmd_guide(a) -> None:
    print(GUIDE.read_text().rstrip())
    if a.template:
        t = templates().get(a.template)
        if not t:
            sys.exit(f"no template {a.template!r}: the templates are {', '.join(templates())}")
        print(f"\n## Template: {a.template}\n\n{t.get('summary', '')}\n\nFiles to make your own: "
              + ", ".join(t.get("must_change") or []))
        for i, s in enumerate(t.get("steps") or [], 1):
            print(f"{i}. {s}")


def cmd_pack(a) -> None:
    """A folder room as one .room.yaml text, so it can be shared by pasting."""
    found = find(a.id)
    if not found or not found.root or found.form != "folder":
        sys.exit(f"room pack: {a.id} is not a room folder" + (" (it is a one-file room already)" if found and found.form == "file" else
                                                              ": see hypercube room list"))
    try:
        text = onefile.pack(found.root)
    except ValueError as e:
        sys.exit(f"room pack: {e}")
    if a.output:
        Path(a.output).write_text(text)
        print(f"wrote {a.output}", file=sys.stderr)
    else:
        sys.stdout.write(text)


def cmd_unpack(a) -> None:
    """Turn a one-file room into a folder room: the unpacked folder moves into place and the file is removed. Its seal
    comes along (the hash is the same in both forms)."""
    one = Path(settings.rooms_dir) / (a.id + onefile.SUFFIX)
    dest = Path(settings.rooms_dir) / a.id
    if not one.is_file():
        sys.exit(f"room unpack: there is no {one}")
    if dest.exists():
        sys.exit(f"room unpack: {dest} exists already: remove one of them first")
    try:
        folder = onefile.unpack(one)
    except (onefile.OneFileError, OSError) as e:
        sys.exit(f"room unpack: {e}")
    (folder / onefile.MARKER).unlink(missing_ok=True)
    folder.rename(dest)
    one.unlink()
    print(f"{a.id} is a folder now: {dest}")
    print(f"NEXT: hypercube room check {a.id}")


def cmd_inspect(a) -> None:
    from .control.inspect import cmd_inspect as inspect_room   # goes through the control room's API
    inspect_room(a)


def cmd_room(a) -> None:
    {"templates": cmd_templates, "new": cmd_new, "check": cmd_check, "list": cmd_list, "guide": cmd_guide,
     "pack": cmd_pack, "unpack": cmd_unpack, "inspect": cmd_inspect}[a.action](a)


def register(sub) -> None:
    """`hypercube room ...` in the CLI's parser."""
    rm = sub.add_parser("room", help="add a room of your own from a template, and prove it (hypercube room guide)",
                        description="Added rooms live in local/rooms/ (or HC_ROOMS_DIR) and are never tracked. Start one "
                                    "with `room new`, then follow the NEXT line `room check` prints until it says PROVEN.")
    rs = rm.add_subparsers(dest="action", required=True)
    rs.add_parser("templates", help="the templates, one line each")
    n = rs.add_parser("new", help="start a room from a template, already proven as shipped")
    n.add_argument("id", help="the new room's id: lower-case letters, digits and dashes, such as parcel-sort")
    n.add_argument("--template", default="answer", help="answer, repair or build (hypercube room templates)")
    n.add_argument("--title", help="the room's title (default: from the id)")
    n.add_argument("--one-file", action="store_true", help="write the room as one text file, <id>.room.yaml, instead of a folder")
    c = rs.add_parser("check", help="the ladder of gates: on paper, then in the cube; prints exactly one NEXT line")
    c.add_argument("id")
    c.add_argument("--static", action="store_true", help="the gates on paper only (no Docker); never writes a seal")
    c.add_argument("--repeat", type=int, default=2, metavar="N",
                   help="runs of each subject in the cube (default 2); every check must come out the same each time")
    c.add_argument("--json", action="store_true", help="the same as one JSON object")
    c.add_argument("--untrusted", action="store_true",
                   help="for a room written by a subject under test: adds the gate `contained` and caps each proof run "
                        f"at {UNTRUSTED_MINUTES} minutes, so nothing it wrote runs outside a sandbox")
    lst = rs.add_parser("list", help="every room: number, origin, state")
    lst.add_argument("--json", action="store_true", help="the same as JSON, with the added rooms that do not load")
    g = rs.add_parser("guide", help="the short authoring guide")
    g.add_argument("template", nargs="?", help="also that template's files and steps")
    pk = rs.add_parser("pack", help="a folder room as one .room.yaml text, to share by pasting (to stdout by default)")
    pk.add_argument("id")
    pk.add_argument("-o", "--output", metavar="FILE", help="write it to FILE instead")
    up = rs.add_parser("unpack", help="turn a one-file room (<id>.room.yaml) into a folder room")
    up.add_argument("id")
    ins = rs.add_parser("inspect", help="ask the Warden to inspect a proven room, through the control room (hypercube serve)")
    ins.add_argument("id")
    ins.add_argument("--wait", action="store_true",
                     help="follow the inspection and print the verdict; exit 0 only when the room is verified")
    ins.add_argument("--url", help="the control room's address (default http://127.0.0.1:7480, or HC_CONTROL_URL)")
    rm.set_defaults(fn=cmd_room)
