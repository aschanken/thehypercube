"""Keep the control room running: a systemd user service, written from the shell it is installed from.

A campaign runs whatever agent command the form names (`pi`, `claude`, ...) and talks to Docker, so the service
must see the same PATH and HC_* settings as the terminal where those work. Installing captures them. Secrets
do not belong in a unit file: put `NAME=value` lines in `~/.config/hypercube/control.env` (mode 600) instead.
"""

from __future__ import annotations

import os
import shlex
import shutil
import subprocess
import sys
from pathlib import Path

NAME = "hypercube-control"


def unit_path() -> Path:
    return Path(os.environ.get("XDG_CONFIG_HOME") or Path.home() / ".config") / "systemd" / "user" / f"{NAME}.service"


def env_file() -> Path:
    return Path(os.environ.get("XDG_CONFIG_HOME") or Path.home() / ".config") / "hypercube" / "control.env"


def _quote(value: str) -> str:
    return '"' + value.replace("\\", "\\\\").replace('"', '\\"').replace("%", "%%") + '"'


def unit_text(python: str, port: int, runs_dir: Path, workdir: Path, env: dict[str, str],
              no_auth: bool = False, base_path: str = "") -> str:
    keep = {k: v for k, v in sorted(env.items()) if k == "PATH" or (k.startswith("HC_") and v)}
    lines = [
        "[Unit]",
        "Description=TheHypercube control room",
        "After=network-online.target docker.service",
        "",
        "[Service]",
        f"WorkingDirectory={workdir}",
        f"ExecStart={shlex.quote(python)} -m hypercube.cli serve --port {port} --runs {shlex.quote(str(runs_dir))}"
        + (" --no-auth" if no_auth else "") + (f" --base-path {shlex.quote(base_path)}" if base_path else ""),
        *[f"Environment={_quote(f'{k}={v}')}" for k, v in keep.items()],
        f"EnvironmentFile=-{env_file()}",
        "Restart=on-failure",
        "RestartSec=3",
        # Campaigns are their own processes and must outlive a restart of the control room.
        "KillMode=process",
        "",
        "[Install]",
        "WantedBy=default.target",
        "",
    ]
    return "\n".join(lines)


def install(port: int, runs_dir: Path, start: bool = True, no_auth: bool = False, base_path: str = "") -> list[str]:
    """Write the unit, and enable and start it when systemd is there. Returns what to tell the person."""
    path = unit_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(unit_text(sys.executable, port, Path(runs_dir).resolve(), Path.cwd(), dict(os.environ),
                              no_auth=no_auth, base_path=base_path))
    path.chmod(0o600)   # HC_REDACT names things that are private
    said = [f"wrote {path}"]
    if not shutil.which("systemctl"):
        return said + ["systemctl was not found: start it yourself with `hypercube serve`"]
    if start:
        for cmd in (["systemctl", "--user", "daemon-reload"], ["systemctl", "--user", "enable", "--now", NAME],
                    ["systemctl", "--user", "restart", NAME]):
            r = subprocess.run(cmd, capture_output=True, text=True)
            if r.returncode:
                return said + [f"`{' '.join(cmd)}` failed: {(r.stderr or r.stdout).strip()[:300]}"]
        said.append(f"started: systemctl --user status {NAME}")
    said += [
        f"logs:    journalctl --user -u {NAME} -f",
        "to keep it running while you are logged out:  loginctl enable-linger $USER",
        f"to reach it from your tailnet over HTTPS:     tailscale serve --bg{f' --set-path {base_path}' if base_path else ''} {port}",
        f"secrets the agents need (API keys) go in {env_file()} as NAME=value lines, mode 600",
    ]
    return said
