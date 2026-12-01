"""Thin wrapper over the docker CLI. No SDK dependency, so it works wherever `docker` does."""

from __future__ import annotations

import hashlib
import os
import shutil
import subprocess
import tempfile
from pathlib import Path

from .config import settings


class DockerError(RuntimeError):
    pass


def docker(*args: str, input: bytes | None = None, timeout: float | None = None,
           check: bool = True, capture: bool = True) -> subprocess.CompletedProcess:
    cmd = ["docker", *args]
    try:
        proc = subprocess.run(cmd, input=input, timeout=timeout,
                              stdout=subprocess.PIPE if capture else None,
                              stderr=subprocess.PIPE if capture else None)
    except subprocess.TimeoutExpired as e:
        raise DockerError(f"timed out: {' '.join(cmd[:4])}") from e
    if check and proc.returncode != 0:
        err = (proc.stderr or b"").decode(errors="replace")[-2000:]
        raise DockerError(f"{' '.join(cmd[:4])} failed ({proc.returncode}): {err}")
    return proc


def available() -> str | None:
    """Return None if docker works, else a reason."""
    if not shutil.which("docker"):
        return "docker CLI not found"
    p = docker("info", "--format", "{{.ServerVersion}}", check=False, timeout=20)
    if p.returncode != 0:
        return "docker daemon not reachable: " + p.stderr.decode(errors="replace").strip()[:300]
    return None


def hash_tree(*paths: Path, extra: str = "") -> str:
    """Stable content hash of files under paths, used to tag and cache images."""
    h = hashlib.sha256(extra.encode())
    for root in paths:
        if not root.exists():
            continue
        files = [root] if root.is_file() else sorted(p for p in root.rglob("*") if p.is_file())
        for f in files:
            rel = f.relative_to(root.parent if root.is_file() else root).as_posix()
            if "__pycache__" in rel:
                continue
            h.update(rel.encode())
            h.update(f.read_bytes())
            h.update(oct(f.stat().st_mode & 0o111).encode())
    return h.hexdigest()[:16]


def image_exists(tag: str) -> bool:
    return docker("image", "inspect", tag, check=False, timeout=30).returncode == 0


_BUILDX: bool | None = None


def has_buildx() -> bool:
    """BuildKit via the buildx plugin. Without it Docker falls back to the legacy builder, which takes no --progress."""
    global _BUILDX
    if _BUILDX is None:
        _BUILDX = subprocess.run(["docker", "buildx", "version"], stdout=subprocess.DEVNULL,
                                 stderr=subprocess.DEVNULL).returncode == 0
    return _BUILDX


def build(context: Path, tag: str, build_args: dict[str, str] | None = None,
          log_path: Path | None = None, quiet: bool = True, extra_args: list[str] | None = None) -> None:
    """Build an image. Build-time proxy and CA settings never reach the runtime container."""
    args = ["build", "-t", tag] + (["--progress=plain"] if has_buildx() else []) + list(extra_args or [])
    for k, v in (build_args or {}).items():
        args += ["--build-arg", f"{k}={v}"]
    if settings.build_proxy:
        args += ["--network", "host",
                 "--build-arg", f"HTTPS_PROXY={settings.build_proxy}",
                 "--build-arg", f"HTTP_PROXY={settings.build_proxy}",
                 "--build-arg", f"https_proxy={settings.build_proxy}",
                 "--build-arg", f"http_proxy={settings.build_proxy}"]
    args.append(str(context))
    proc = subprocess.run(["docker", *args], stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
    out = proc.stdout.decode(errors="replace")
    if log_path:
        log_path.parent.mkdir(parents=True, exist_ok=True)
        log_path.write_text(out)
    if not quiet:
        print(out)
    if proc.returncode != 0:
        raise DockerError(f"build of {tag} failed:\n{out[-4000:]}")


def staged_context(src: Path, extra_files: dict[str, bytes] | None = None) -> tempfile.TemporaryDirectory:
    """Copy a build context to a temp dir and add files (such as a build-only CA bundle)."""
    tmp = tempfile.TemporaryDirectory(prefix="hc-ctx-")
    shutil.copytree(src, tmp.name, dirs_exist_ok=True)
    for rel, data in (extra_files or {}).items():
        p = Path(tmp.name) / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_bytes(data)
    return tmp


def build_ca_bytes() -> bytes:
    if settings.build_ca and os.path.exists(settings.build_ca):
        return Path(settings.build_ca).read_bytes()
    return b""


def bridge_gateway() -> str:
    """This machine's address on Docker's default bridge: where a container's host-gateway points."""
    p = docker("network", "inspect", "bridge", "-f", "{{(index .IPAM.Config 0).Gateway}}", check=False, timeout=20)
    ip = (p.stdout or b"").decode().strip()
    return ip or "172.17.0.1"
