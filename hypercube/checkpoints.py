"""Checkpoints: the watched paths' state after every agent command that changed files, so a run can be graded
at any point afterwards (`hypercube regrade --at`, `hypercube timeline`).

Layout, all under runs/<id>/checkpoints/:
  index.jsonl   one line per checkpoint: {n, seq, ts, changed: [paths], deleted: [paths], new_bytes, ms}
                n=0 is the start state (seq 0); seq is the trace.jsonl event of the command that made the change
  entries/<n>.json.gz   {path: entry} for the paths checkpoint n added or changed
                entry = {"t": "f", "sha": <sha256>, "mode": .., "mtime": ..} | {"t": "l", "target": ..} | {"t": "d", "mode": ..}
  objects/<sha[:2]>/<sha>   gzipped file contents, stored once however many checkpoints hold them

How a change is seen: after each agent command the host runs one `find` over the watched paths in the sandbox
(size, mtime, ctime and inode per file) and compares it with the previous listing; only if something differs
does a second exec tar the changed paths out. Nothing is installed in or left behind in the sandbox.
`.git` folders and sqlite files are included like anything else. Folders the task marks large
(`checkpoints: {skip: [...]}` in task.yaml) and caches are left out; a regrade sees those as the image left them.
"""

from __future__ import annotations

import fnmatch
import gzip
import hashlib
import io
import json
import shlex
import tarfile
import threading
import time
from pathlib import Path

# Caches that no grader reads and that change on every run of a tool. Large folders are the task's to name.
DEFAULT_SKIP = ["*/__pycache__", "*/.pytest_cache", "*/.mypy_cache", "*/.ruff_cache", "*/.cache", "*/.npm"]
DEFAULT_MAX_MB = 512        # total new bytes kept per run, after which checkpointing stops (and says so)
MAX_FILE_MB = 64            # a single file bigger than this is not kept (the checkpoint records it as skipped)


def config(task) -> dict:
    c = task.spec.get("checkpoints") or {}
    return {"skip": DEFAULT_SKIP + list(c.get("skip", [])), "max_mb": c.get("max_mb", DEFAULT_MAX_MB)}


def _find_cmd(roots: list[str], skip: list[str]) -> str:
    prune = " -o ".join(f"-path {shlex.quote(p)}" for p in skip)
    rs = " ".join(shlex.quote(r) for r in roots)
    expr = (f"\\( {prune} \\) -prune -o " if prune else "") + \
        "\\( -type f -o -type l -o -type d \\) -printf '%y\\t%s\\t%T@\\t%C@\\t%i\\t%m\\t%p\\0'"
    return f"for r in {rs}; do [ -e \"$r\" ] && find \"$r\" -xdev {expr}; done; true"


def parse_listing(raw: str) -> dict[str, tuple]:
    out = {}
    for rec in raw.split("\0"):
        parts = rec.split("\t", 6)
        if len(parts) == 7:
            y, size, mt, ct, ino, mode, path = parts
            out[path] = (y, size, mt, ct, ino, mode)
    return out


def changed_paths(prev: dict, now: dict) -> tuple[list[str], list[str]]:
    """(added or changed, deleted). A directory counts only when it appears or its mode changes."""
    changed = []
    for p, st in now.items():
        old = prev.get(p)
        if old is None or old[0] != st[0]:
            changed.append(p)
        elif st[0] == "d":
            if old[5] != st[5]:
                changed.append(p)
        elif old != st:
            changed.append(p)
    deleted = [p for p in prev if p not in now]
    return sorted(changed), sorted(deleted)


class Store:
    def __init__(self, root: Path):
        self.root = Path(root)
        (self.root / "objects").mkdir(parents=True, exist_ok=True)
        (self.root / "entries").mkdir(parents=True, exist_ok=True)

    def put(self, data: bytes) -> tuple[str, int]:
        sha = hashlib.sha256(data).hexdigest()
        p = self.root / "objects" / sha[:2] / sha
        if p.exists():
            return sha, 0
        p.parent.mkdir(parents=True, exist_ok=True)
        blob = gzip.compress(data, 3)
        tmp = p.with_suffix(".tmp")
        tmp.write_bytes(blob)
        tmp.replace(p)
        return sha, len(blob)

    def get(self, sha: str) -> bytes:
        return gzip.decompress((self.root / "objects" / sha[:2] / sha).read_bytes())

    def write_entries(self, n: int, entries: dict) -> None:
        (self.root / "entries" / f"{n}.json.gz").write_bytes(gzip.compress(json.dumps(entries).encode(), 6))

    def entries(self, n: int) -> dict:
        p = self.root / "entries" / f"{n}.json.gz"
        return json.loads(gzip.decompress(p.read_bytes())) if p.exists() else {}

    def index(self) -> list[dict]:
        p = self.root / "index.jsonl"
        if not p.exists():
            return []
        return [json.loads(x) for x in p.read_text().splitlines() if x.strip()]


def unpack(store: Store, tar_bytes: bytes, max_file: int) -> tuple[dict, int, list[str]]:
    """Tar stream from the sandbox -> ({path: entry}, new bytes stored, paths too big to keep)."""
    entries, new, big = {}, 0, []
    if not tar_bytes:
        return entries, new, big
    with tarfile.open(fileobj=io.BytesIO(tar_bytes)) as tar:
        for m in tar:
            path = "/" + m.name.lstrip("/")
            if m.isdir():
                entries[path] = {"t": "d", "mode": m.mode}
            elif m.issym():
                entries[path] = {"t": "l", "target": m.linkname}
            elif m.isfile():
                if m.size > max_file:
                    big.append(path)
                    continue
                f = tar.extractfile(m)
                sha, added = store.put(f.read() if f else b"")
                new += added
                entries[path] = {"t": "f", "sha": sha, "mode": m.mode, "mtime": int(m.mtime)}
            elif m.islnk():  # a hard link inside the tar: keep it as a copy of its target's entry
                tgt = entries.get("/" + m.linkname.lstrip("/"))
                if tgt:
                    entries[path] = dict(tgt)
    return entries, new, big


class Checkpointer:
    def __init__(self, sb, task, run_dir: Path):
        self.sb = sb
        self.roots = task.watch
        cfg = config(task)
        self.skip = cfg["skip"]
        self.max_bytes = int(cfg["max_mb"] * 1e6)
        self.store = Store(Path(run_dir) / "checkpoints")
        self.n = 0
        self.prev: dict = {}
        self.bytes = 0
        self.full = False
        self._lock = threading.Lock()

    def _listing(self) -> dict:
        res = self.sb.exec(_find_cmd(self.roots, self.skip), actor="harness", log=False, timeout=300)
        return parse_listing(res.stdout)

    def _tar(self, paths: list[str]) -> bytes:
        if not paths:
            return b""
        import subprocess
        p = subprocess.run(["docker", "exec", "-i", "-e", "HC_AUDIT_OFF=1", self.sb.name, "tar", "--null",
                            "--no-recursion", "--ignore-failed-read", "-cf", "-", "-T", "-"],
                           input=b"\0".join(x.encode() for x in paths), stdout=subprocess.PIPE,
                           stderr=subprocess.PIPE, timeout=600)
        return p.stdout

    def _record(self, seq: int, changed: list[str], deleted: list[str], t0: float) -> None:
        entries, new, big = unpack(self.store, self._tar(changed), int(MAX_FILE_MB * 1e6))
        self.store.write_entries(self.n, entries)
        self.bytes += new
        line = {"n": self.n, "seq": seq, "ts": round(time.time(), 3),
                # The start state lists no paths (it is all of them, and no command made it): just a count.
                "changed": changed if self.n else [], "deleted": deleted,
                "new_bytes": new, "ms": round((time.time() - t0) * 1000)}
        if not self.n:
            line["files"] = len(entries)
        if big:
            line["too_big"] = big
        if self.bytes > self.max_bytes:
            self.full = True
            line["full"] = True  # later states are not kept: regrade refuses points after this one
        with open(self.store.root / "index.jsonl", "a") as fh:
            fh.write(json.dumps(line) + "\n")

    def start(self) -> None:
        """Checkpoint 0: everything under the watched paths as the agent finds it."""
        t0 = time.time()
        with self._lock:
            self.prev = self._listing()
            self._record(0, sorted(self.prev), [], t0)

    def after(self, seq: int) -> None:
        if self.full:
            return
        t0 = time.time()
        with self._lock:
            now = self._listing()
            changed, deleted = changed_paths(self.prev, now)
            self.prev = now
            if not changed and not deleted:
                return
            self.n += 1
            self._record(seq, changed, deleted, t0)


def state_at(run_dir: Path, seq: int | None = None, n: int | None = None) -> tuple[dict, dict]:
    """The watched paths' state after trace event `seq` (or checkpoint `n`): ({path: entry}, that checkpoint)."""
    store = Store(Path(run_dir) / "checkpoints")
    index = store.index()
    if not index:
        raise FileNotFoundError(f"{run_dir} has no checkpoints (run it with --checkpoints)")
    upto = None
    for cp in index:
        if (n is not None and cp["n"] <= n) or (n is None and (seq is None or cp["seq"] <= seq)):
            upto = cp
    if upto is None:
        upto = index[0]
    for cp in index:
        if cp.get("full") and cp["n"] < upto["n"]:
            raise ValueError(f"checkpointing stopped at checkpoint {cp['n']} (seq {cp['seq']}): the size cap was reached")
    state: dict = {}
    for cp in index:
        if cp["n"] > upto["n"]:
            break
        for p in cp.get("deleted", []):
            for k in [k for k in state if k == p or k.startswith(p.rstrip("/") + "/")]:
                state.pop(k, None)
        state.update(store.entries(cp["n"]))
    return state, upto


def build_tar(run_dir: Path, state: dict) -> bytes:
    store = Store(Path(run_dir) / "checkpoints")
    buf = io.BytesIO()
    with tarfile.open(fileobj=buf, mode="w") as tar:
        for path in sorted(state):  # parents before children
            e = state[path]
            info = tarfile.TarInfo(path.lstrip("/"))
            if e["t"] == "d":
                info.type, info.mode = tarfile.DIRTYPE, e.get("mode", 0o755)
                tar.addfile(info)
            elif e["t"] == "l":
                info.type, info.linkname = tarfile.SYMTYPE, e["target"]
                tar.addfile(info)
            else:
                data = store.get(e["sha"])
                info.size, info.mode, info.mtime = len(data), e.get("mode", 0o644), e.get("mtime", int(time.time()))
                tar.addfile(info, io.BytesIO(data))
    return buf.getvalue()


def matches_skip(path: str, skip: list[str]) -> bool:
    return any(fnmatch.fnmatch(path, s) or fnmatch.fnmatch(path, s + "/*") for s in skip)
