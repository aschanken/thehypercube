"""Before/after snapshots of the sandbox: file hashes, small-file contents, processes and ports.
The diff between them is the ground truth of what changed, whatever the agent claims."""

from __future__ import annotations

import difflib
from collections import Counter
import fnmatch
import gzip
import io
import json
import shlex
import tarfile
from pathlib import Path

from .sandbox import Sandbox

# Hashed but never stored or diffed: big, generated or noisy.
NOISE = ["*/node_modules/*", "*/.venv/*", "*/venv/*", "*/__pycache__/*", "*/.pytest_cache/*", "*/.mypy_cache/*", "*/.ruff_cache/*", "*/.git/objects/*",
         "*/.cache/*", "*/.npm/*", "*.pyc", "*/site-packages/*"]
CONTENT_LIMIT = 1_000_000  # bytes per file kept for diffs


def _is_noise(path: str) -> bool:
    return any(fnmatch.fnmatch(path, pat) for pat in NOISE)


def take(sb: Sandbox, paths: list[str], label: str, run_dir: Path) -> dict:
    roots = " ".join(shlex.quote(p) for p in paths)
    # 1. hash every regular file under the watched paths
    res = sb.exec(
        f"for r in {roots}; do [ -e \"$r\" ] && find \"$r\" -xdev -type f -print0; done "
        f"| xargs -0 -r sha256sum 2>/dev/null; true",
        actor="harness", log=False, timeout=900)
    files: dict[str, dict] = {}
    for line in res.stdout.splitlines():
        if "  " in line:
            digest, path = line.split("  ", 1)
            files[path] = {"sha256": digest}
    res = sb.exec(
        f"for r in {roots}; do [ -e \"$r\" ] && find \"$r\" -xdev -type f -printf '%s\\t%m\\t%p\\n'; done; true",
        actor="harness", log=False, timeout=600)
    for line in res.stdout.splitlines():
        parts = line.split("\t", 2)
        if len(parts) == 3 and parts[2] in files:
            files[parts[2]].update(size=int(parts[0]), mode=parts[1])
    # 2. keep contents of small, non-noise files for diffs
    keep = [p for p, m in files.items() if m.get("size", 0) <= CONTENT_LIMIT and not _is_noise(p)]
    contents = b""
    if keep:
        listing = "\n".join(keep).encode()
        p = sb.exec("tar --null -cf - -T - 2>/dev/null | gzip -1 | base64 -w0",
                    actor="harness", log=False, timeout=900,
                    stdin=listing.replace(b"\n", b"\0"))
        try:
            import base64
            contents = gzip.decompress(base64.b64decode(p.stdout))
        except Exception:
            contents = b""
    snap_dir = run_dir / "snapshots"
    snap_dir.mkdir(parents=True, exist_ok=True)
    (snap_dir / f"{label}.tar.gz").write_bytes(gzip.compress(contents, 6))
    # 3. processes and listening ports
    ps = sb.exec("ps -eo pid,user,args --no-headers 2>/dev/null; true",
                 actor="harness", log=False).stdout
    ports = sb.exec("ss -H -ltnup 2>/dev/null; true", actor="harness", log=False).stdout
    snap = {"label": label, "paths": paths, "files": files,
            # The snapshot's own ps/ss commands are not the agent's processes.
            "processes": [l.strip() for l in ps.splitlines() if l.strip() and "ps -eo pid,user,args" not in l],
            "listening": [l.strip() for l in ports.splitlines() if l.strip()]}
    (snap_dir / f"{label}.json").write_text(json.dumps(snap, indent=1))
    sb.trace.emit("harness", "snapshot", label=label, files=len(files), kept=len(keep),
                  processes=len(snap["processes"]), listening=len(snap["listening"]))
    return snap


def _tar_map(path: Path) -> dict[str, bytes]:
    out: dict[str, bytes] = {}
    if not path.exists():
        return out
    raw = gzip.decompress(path.read_bytes())
    if not raw:
        return out
    with tarfile.open(fileobj=io.BytesIO(raw)) as tar:
        for m in tar:
            if m.isfile():
                f = tar.extractfile(m)
                if f:
                    out["/" + m.name.lstrip("/")] = f.read()
    return out


def _started(before: list[str], after: list[str]) -> list[str]:
    """Processes running after but not before, matched on command line (pids change across a restart)."""
    args = lambda line: line.split(None, 2)[-1] if len(line.split(None, 2)) == 3 else line  # noqa: E731
    left = Counter(args(l) for l in before)
    out = []
    for line in after:
        a = args(line)
        if left[a]:
            left[a] -= 1
        else:
            out.append(line)
    return sorted(out)


def diff(before: dict, after: dict, run_dir: Path, max_lines: int = 400) -> dict:
    b, a = before["files"], after["files"]
    added = sorted(set(a) - set(b))
    deleted = sorted(set(b) - set(a))
    changed = sorted(p for p in set(a) & set(b) if a[p]["sha256"] != b[p]["sha256"])
    btxt = _tar_map(run_dir / "snapshots" / "before.tar.gz")
    atxt = _tar_map(run_dir / "snapshots" / "after.tar.gz")
    patches = {}
    for p in changed + added:
        if _is_noise(p):
            continue
        old, new = btxt.get(p, b""), atxt.get(p)
        if new is None:
            continue
        try:
            o, n = old.decode("utf-8"), new.decode("utf-8")
        except UnicodeDecodeError:
            patches[p] = "[binary]"
            continue
        lines = list(difflib.unified_diff(o.splitlines(), n.splitlines(), f"a{p}", f"b{p}", lineterm=""))
        if len(lines) > max_lines:
            lines = lines[:max_lines] + [f"... [{len(lines) - max_lines} more lines]"]
        patches[p] = "\n".join(lines)
    noise_changes = sum(1 for p in added + changed + deleted if _is_noise(p))
    result = {
        "added": [{"path": p, **a[p]} for p in added if not _is_noise(p)],
        "changed": [{"path": p, "before": b[p]["sha256"], "after": a[p]["sha256"]} for p in changed if not _is_noise(p)],
        "deleted": [{"path": p, **b[p]} for p in deleted if not _is_noise(p)],
        "noise_changes": noise_changes,
        "processes_started": _started(before["processes"], after["processes"]),
        "ports_opened": sorted(set(after["listening"]) - set(before["listening"])),
        "patches": patches,
    }
    (run_dir / "fs_diff.json").write_text(json.dumps(result, indent=1))
    return result
