"""Needs: tools a room depends on (a decompiler, a toolchain) that are too big to ride in the room's zip.

A room's task.yaml lists them:

    needs:
      - id: ghidra                 # becomes /opt/needs/ghidra in the room, read-only
        url: https://github.com/NationalSecurityAgency/ghidra/releases/download/.../ghidra_x.y_PUBLIC.zip
        sha256: <64 hex characters>
        unpack: zip                # zip | tar | file   (file: the download itself, kept under its own name)
        strip: 1                   # leading folders to drop while unpacking (default 0)

They are fetched once, on the host, only after the person approves them (the button on the room's crate in the Dock), into a cache outside the repository (HC_NEEDS_DIR, default
~/.cache/hypercube/needs/<sha256>/). The download must match its sha256; hosts must be https and on HC_NEEDS_HOSTS
(default: github.com and its release hosts). A running room never fetches anything: it only sees the cached folder,
mounted read-only. The need's hash is part of task.yaml, so it is part of the room's seal.
"""

from __future__ import annotations

import hashlib
import os
import re
import secrets
import shutil
import tarfile
import tempfile
import urllib.parse
import urllib.request
import zipfile
from pathlib import Path

ID = re.compile(r"^[a-z0-9][a-z0-9_-]{0,31}$")
SHA = re.compile(r"^[0-9a-f]{64}$")
MAX_DOWNLOAD = 2 * 1024 ** 3
MAX_FILES = 200_000
DEFAULT_HOSTS = ("github.com", "objects.githubusercontent.com", "release-assets.githubusercontent.com")
MOUNT = "/opt/needs"


class NeedsError(ValueError):
    """A need that cannot be used or fetched, said in plain words."""


def cache_dir() -> Path:
    return Path(os.environ.get("HC_NEEDS_DIR") or Path.home() / ".cache" / "hypercube" / "needs")


def allowed_hosts() -> tuple[str, ...]:
    raw = os.environ.get("HC_NEEDS_HOSTS")
    return tuple(h.strip().lower() for h in raw.split(",") if h.strip()) if raw else DEFAULT_HOSTS


def check(raw) -> list[dict]:
    """The room's needs, validated (NeedsError for the first problem), as dicts with every key filled in."""
    if raw in (None, []):
        return []
    if not isinstance(raw, list):
        raise NeedsError("needs: must be a list of {id, url, sha256}")
    out, seen = [], set()
    for n in raw:
        if not isinstance(n, dict):
            raise NeedsError("each need is {id, url, sha256, unpack?, strip?}")
        nid = n.get("id")
        if not isinstance(nid, str) or not ID.match(nid):
            raise NeedsError(f"a need's id is lower-case letters, digits, dash or underscore (got {str(nid)[:40]!r})")
        if nid in seen:
            raise NeedsError(f"need {nid} is listed twice")
        seen.add(nid)
        url = n.get("url")
        u = urllib.parse.urlparse(url) if isinstance(url, str) else None
        if not u or u.scheme != "https" or not u.hostname or u.username or u.password:
            raise NeedsError(f"need {nid}: url must be a plain https address")
        if u.hostname.lower() not in allowed_hosts():
            raise NeedsError(f"need {nid}: {u.hostname} is not an allowed download host (HC_NEEDS_HOSTS lists them: "
                             f"{', '.join(allowed_hosts())})")
        sha = n.get("sha256")
        if not isinstance(sha, str) or not SHA.match(sha.lower()):
            raise NeedsError(f"need {nid}: sha256 must be the 64 hex characters of the download's hash")
        unpack = n.get("unpack", "file")
        if unpack not in ("zip", "tar", "file"):
            raise NeedsError(f"need {nid}: unpack is zip, tar or file")
        strip = n.get("strip", 0)
        if not isinstance(strip, int) or isinstance(strip, bool) or not 0 <= strip <= 5:
            raise NeedsError(f"need {nid}: strip is a number of folders from 0 to 5")
        out.append({"id": nid, "url": url, "sha256": sha.lower(), "unpack": unpack, "strip": strip})
    return out


def folder(need: dict) -> Path:
    return cache_dir() / need["sha256"]


def cached(need: dict) -> bool:
    return (folder(need) / ".ready").is_file()


def state(needs: list[dict]) -> list[dict]:
    return [{"id": n["id"], "url": n["url"], "sha256": n["sha256"], "cached": cached(n)} for n in needs]


def missing(needs: list[dict]) -> list[dict]:
    return [n for n in needs if not cached(n)]


def mounts(needs: list[dict]) -> list[tuple[str, str]]:
    """(host folder, path in the room) for each need; NeedsError when one has not been fetched."""
    gone = missing(needs)
    if gone:
        raise NeedsError(f"{gone[0]['id']} has not been downloaded: approve its download on the room's crate in the Dock")
    return [(str(folder(n)), f"{MOUNT}/{n['id']}") for n in needs]


def _parts(name: str, strip: int) -> list[str] | None:
    if "\\" in name or name.startswith("/") or re.match(r"^[A-Za-z]:", name):
        raise NeedsError(f"the download holds {name[:80]!r}, an unsafe path")
    parts = [p for p in name.split("/") if p not in ("", ".")]
    if ".." in parts:
        raise NeedsError(f"the download holds {name[:80]!r}, which climbs out with '..'")
    return parts[strip:] or None


def _unpack(src: Path, dest: Path, need: dict) -> None:
    kind, strip = need["unpack"], need["strip"]
    if kind == "file":
        shutil.copyfile(src, dest / Path(urllib.parse.urlparse(need["url"]).path).name)
        return
    total = count = 0
    if kind == "zip":
        with zipfile.ZipFile(src) as z:
            for i in z.infolist():
                parts = _parts(i.filename, strip)
                if parts is None or i.is_dir():
                    continue
                if (i.external_attr >> 16) & 0o170000 == 0o120000:
                    raise NeedsError(f"{i.filename[:80]} is a symbolic link")
                count += 1
                total += i.file_size
                if count > MAX_FILES or total > MAX_DOWNLOAD * 3:
                    raise NeedsError("the download unpacks to more than a need may hold")
                p = dest.joinpath(*parts)
                p.parent.mkdir(parents=True, exist_ok=True)
                with z.open(i) as fh, open(p, "wb") as out:
                    shutil.copyfileobj(fh, out)
                os.chmod(p, 0o755 if (i.external_attr >> 16) & 0o100 else 0o644)
        return
    links: list[tuple[list[str], str, str]] = []
    with tarfile.open(src) as t:
        for m in t:
            parts = _parts(m.name, strip)
            if parts is None or m.isdir():
                continue
            if m.issym():
                links.append((parts, m.linkname, m.name))
                continue
            if not m.isfile():
                raise NeedsError(f"{m.name[:80]} is a hard link or a device: only plain files, and links that stay "
                                 "inside the download, are unpacked")
            count += 1
            total += m.size
            if count > MAX_FILES or total > MAX_DOWNLOAD * 3:
                raise NeedsError("the download unpacks to more than a need may hold")
            p = dest.joinpath(*parts)
            p.parent.mkdir(parents=True, exist_ok=True)
            with t.extractfile(m) as fh, open(p, "wb") as out:
                shutil.copyfileobj(fh, out)
            os.chmod(p, 0o755 if m.mode & 0o100 else 0o644)
    # Symbolic links (a JDK's legal/ folder is full of them) are made last, so no file is ever written through one,
    # and each must be relative and end up inside the unpacked folder once every link is in place.
    root = os.path.realpath(dest)

    def inside(path) -> bool:
        real = os.path.realpath(path)
        return real == root or real.startswith(root + os.sep)
    for parts, target, name in links:
        p = dest.joinpath(*parts)
        if not target or target.startswith("/") or "\\" in target or not inside(p.parent):
            raise NeedsError(f"{name[:80]} is a link to {target[:80]!r}, outside the download")
        p.parent.mkdir(parents=True, exist_ok=True)
        try:
            os.symlink(target, p)
        except OSError:
            raise NeedsError(f"{name[:80]} is a link that lands on something the download already holds") from None
    for parts, target, name in links:
        if not inside(dest.joinpath(*parts)):
            raise NeedsError(f"{name[:80]} is a link to {target[:80]!r}, outside the download")


def fetch(need: dict, progress=None) -> Path:
    """Download one need into the cache, check its hash, unpack it. NeedsError when it cannot be had; the cache holds
    nothing half-done. `progress(done_bytes, total_bytes_or_None)` is called as it arrives."""
    if cached(need):
        return folder(need)
    root = cache_dir()
    root.mkdir(parents=True, exist_ok=True)
    work = Path(tempfile.mkdtemp(prefix=".fetch-", dir=root))
    try:
        part = work / "download"
        h = hashlib.sha256()
        hosts = allowed_hosts()

        class Guard(urllib.request.HTTPRedirectHandler):
            def redirect_request(self, req, fp, code, msg, headers, newurl):
                u = urllib.parse.urlparse(newurl)
                if u.scheme != "https" or (u.hostname or "").lower() not in hosts:
                    raise NeedsError(f"{need['id']}: the download redirects to {u.hostname}, which is not an allowed host")
                return super().redirect_request(req, fp, code, msg, headers, newurl)
        opener = urllib.request.build_opener(Guard)
        try:
            with opener.open(urllib.request.Request(need["url"], headers={"User-Agent": "hypercube-needs"}), timeout=60) as r, \
                    open(part, "wb") as out:
                size = int(r.headers.get("content-length") or 0) or None
                done = 0
                while chunk := r.read(1 << 20):
                    done += len(chunk)
                    if done > MAX_DOWNLOAD:
                        raise NeedsError(f"{need['id']}: the download is over {MAX_DOWNLOAD >> 30} GB")
                    h.update(chunk)
                    out.write(chunk)
                    if progress:
                        progress(done, size)
        except NeedsError:
            raise
        except OSError as e:
            raise NeedsError(f"{need['id']}: could not download {need['url']}: {e}") from None
        if h.hexdigest() != need["sha256"]:
            raise NeedsError(f"{need['id']}: the download's hash is {h.hexdigest()[:16]}…, not the {need['sha256'][:16]}… "
                             "the room asks for: nothing was kept")
        tree = work / "tree"
        tree.mkdir()
        try:
            _unpack(part, tree, need)
        except (zipfile.BadZipFile, tarfile.TarError):
            raise NeedsError(f"{need['id']}: the download is not a readable {need['unpack']}") from None
        (tree / ".ready").write_text(need["sha256"])
        dest = folder(need)
        if dest.exists():
            shutil.rmtree(dest, ignore_errors=True)
        tree.rename(dest)
        return dest
    finally:
        shutil.rmtree(work, ignore_errors=True)
