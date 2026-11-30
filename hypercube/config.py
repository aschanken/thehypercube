"""Settings read from the environment, so the same suite runs on a PC or in the cloud."""

from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
PACKAGE_DIR = Path(__file__).resolve().parent


@dataclass
class Settings:
    # Image the shared base layer starts from. Point at a mirror when Docker Hub rate-limits.
    base_image: str = field(default_factory=lambda: os.environ.get("HC_BASE_IMAGE", "ubuntu:24.04"))
    # Optional PEM bundle to trust during image builds only (for TLS-intercepting proxies).
    build_ca: str | None = field(default_factory=lambda: os.environ.get("HC_BUILD_CA"))
    # Optional HTTP(S) proxy used during image builds only. Never passed to a running sandbox.
    build_proxy: str | None = field(default_factory=lambda: os.environ.get("HC_BUILD_PROXY"))
    tasks_dir: Path = field(default_factory=lambda: Path(os.environ.get("HC_TASKS_DIR", REPO_ROOT / "tasks")))
    # Rooms an operator added (`hypercube room new`): never tracked, so they live under local/ or wherever HC_ROOMS_DIR says.
    rooms_dir: Path = field(default_factory=lambda: Path(os.environ.get("HC_ROOMS_DIR", REPO_ROOT / "local" / "rooms")))
    # Presets as files (`hypercube preset save`, or pasted): one LaunchConfig per <name>.json or .yaml, never tracked.
    presets_dir: Path = field(default_factory=lambda: Path(os.environ.get("HC_PRESETS_DIR", REPO_ROOT / "local" / "presets")))
    runs_dir: Path = field(default_factory=lambda: Path(os.environ.get("HC_RUNS_DIR", REPO_ROOT / "runs")))
    # Bytes of stdout/stderr kept per command in the trace (the rest is counted, not stored).
    trace_output_limit: int = int(os.environ.get("HC_TRACE_OUTPUT_LIMIT", 256_000))

    @property
    def build_network_host(self) -> bool:
        return bool(self.build_proxy)


settings = Settings()
