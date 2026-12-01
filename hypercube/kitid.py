"""Which harness a run used, by content rather than by name.

A kit is mounted by its tag (`hypercube/kit-pi:latest`), and a tag can point at a new build between two attempts: a
rebuild by hand, or `HC_KIT_SYNC_<KIT>`. So each console run records its kit's identity in the manifest:

  image     the tag it was mounted by
  image_id  Docker's id for that build (changes with every rebuild, even an identical one)
  tree      a hash of everything under /opt/agent: each path, its kind, whether it is executable, and its content or
            link target. Timestamps and owners are left out, so two builds of the same files have the same tree.
  files, bytes   how much the kit holds

The tree is what series are compared by. It is read inside the room before the agent starts (nothing runs there
while it is read), and kept per image id under ~/.cache/hypercube/kit-identity/, so a kit is read once per build.
A run with --agent-dir hashes that folder on this machine instead, every time, since it can change at any moment.
"""
from __future__ import annotations

import inspect
import json
import os
import tempfile
from pathlib import Path

from . import docker as dk

MOUNT = "/opt/agent"


def tree_digest(root: str) -> dict:
    """The tree hash of a folder: one line per entry, sorted by path, hashed together. Standard library only, as it
    also runs inside the room (sent there as source)."""
    import hashlib
    import os
    import stat
    whole = hashlib.sha256()
    files = size = 0
    for here, dirs, names in os.walk(root, followlinks=False):
        dirs.sort()
        rel = os.path.relpath(here, root)
        entries = sorted(names + [d for d in dirs if os.path.islink(os.path.join(here, d))])
        if rel != ".":
            whole.update(f"d\t{rel}\n".encode())
        for name in entries:
            path = os.path.join(here, name)
            key = name if rel == "." else f"{rel}/{name}"
            st = os.lstat(path)
            if stat.S_ISLNK(st.st_mode):
                whole.update(f"l\t{key}\t{os.readlink(path)}\n".encode())
            elif stat.S_ISREG(st.st_mode):
                h = hashlib.sha256()
                with open(path, "rb") as f:
                    for chunk in iter(lambda: f.read(1 << 20), b""):
                        h.update(chunk)
                whole.update(f"f\t{key}\t{1 if st.st_mode & 0o111 else 0}\t{h.hexdigest()}\n".encode())
                files += 1
                size += st.st_size
            else:
                whole.update(f"o\t{key}\n".encode())
    return {"tree": "sha256:" + whole.hexdigest(), "files": files, "bytes": size}


_ROOM_SCRIPT = inspect.getsource(tree_digest) + "\nimport json, sys\nprint(json.dumps(tree_digest(sys.argv[1])))\n"


def _cache_dir() -> Path:
    return Path(os.environ.get("HC_KIT_ID_CACHE") or Path.home() / ".cache" / "hypercube" / "kit-identity")


def mounted_image_id(sb) -> str | None:
    """The id of the build actually mounted in room `sb`: read off its kit container, which holds the image it was
    created from. The tag may already point at a newer build by now."""
    p = dk.docker("inspect", "--format", "{{.Image}}", f"{sb.name}-kit", timeout=30, check=False)
    return p.stdout.decode().strip() or None if p.returncode == 0 else None


def identity(sb, kit_image: str | None = None, agent_dir: str | None = None) -> dict | None:
    """The identity of the harness mounted in room `sb` at /opt/agent, or None when nothing is mounted.

    Never raises: a kit that cannot be read is recorded with an `error`, and the run goes on.
    """
    if agent_dir:
        try:
            return {"dir": agent_dir, **tree_digest(agent_dir)}
        except OSError as e:
            return {"dir": agent_dir, "error": f"{type(e).__name__}: {e}"}
    if not kit_image:
        return None
    out: dict = {"image": kit_image}
    try:
        iid = mounted_image_id(sb)
        out["image_id"] = iid
        cached = _cache_dir() / f"{(iid or '').replace(':', '-')}.json" if iid else None
        if cached is not None and cached.is_file():
            return {**out, **json.loads(cached.read_text())}
        res = sb.exec(f"python3 -I - {MOUNT}", actor="harness", log=False, timeout=300, stdin=_ROOM_SCRIPT.encode())
        if res.exit_code != 0:
            return {**out, "error": (res.stderr or res.stdout or "").strip()[-300:] or f"exit {res.exit_code}"}
        got = json.loads(res.stdout.strip().splitlines()[-1])
        if cached is not None:
            cached.parent.mkdir(parents=True, exist_ok=True)
            fd, tmp = tempfile.mkstemp(dir=cached.parent, prefix=".", suffix=".tmp")   # one per writer
            with os.fdopen(fd, "w") as f:
                f.write(json.dumps(got))
            os.replace(tmp, cached)
        return {**out, **got}
    except Exception as e:  # noqa: BLE001 - an identity we cannot read must never cost the attempt
        return {**out, "error": f"{type(e).__name__}: {e}"}


def short(tree: str | None) -> str | None:
    """`sha256:1a2b3c4d5e6f` for a tree hash: enough to tell builds apart when they are listed."""
    return tree[:19] if tree else None
