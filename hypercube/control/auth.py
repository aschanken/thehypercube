"""Who may use the control room.

Two ways in (docs/control-room.md, "Login"): a Tailscale identity header on a request that came through
`tailscale serve` (so from loopback), or the access key, which is exchanged for a signed session cookie.
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import ipaddress
import json
import os
import secrets
import time
from pathlib import Path

COOKIE = "hc_session"
SESSION_DAYS = 30
TS_LOGIN, TS_NAME = "tailscale-user-login", "tailscale-user-name"


def config_path() -> Path:
    return Path(os.environ.get("HC_CONTROL_CONFIG") or Path.home() / ".config" / "hypercube" / "control.json")


class Auth:
    def __init__(self, path: Path | None = None, new_key: bool = False, open: bool = False):
        self.path = Path(path or config_path())
        self.open = open   # no sign-in at all: for a server only its owner can reach (loopback, their own tailnet)
        cfg = {}
        try:
            cfg = json.loads(self.path.read_text())
        except (OSError, ValueError):
            pass
        changed = False
        if new_key or not cfg.get("key"):
            cfg["key"], changed = secrets.token_urlsafe(24), True
        if new_key or not cfg.get("secret"):  # a new key also signs everyone out
            cfg["secret"], changed = secrets.token_hex(32), True
        cfg.setdefault("allowed_logins", [])
        if changed:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            self.path.write_text(json.dumps(cfg, indent=1))
            try:
                self.path.chmod(0o600)
            except OSError:
                pass
        self.key, self.secret = cfg["key"], cfg["secret"].encode()
        self.allowed_logins = [str(x).lower() for x in cfg["allowed_logins"]]

    # ---- access key and cookie ----
    def key_ok(self, key: str | None) -> bool:
        return bool(key) and hmac.compare_digest(str(key).encode(), self.key.encode())

    def _sign(self, body: str) -> str:
        return hmac.new(self.secret, body.encode(), hashlib.sha256).hexdigest()

    def issue(self, user: str = "key") -> str:
        body = f"{int(time.time()) + SESSION_DAYS * 86400}.{base64.urlsafe_b64encode(user.encode()).decode()}"
        return f"{body}.{self._sign(body)}"

    def cookie_user(self, value: str | None) -> str | None:
        try:
            exp, user, sig = (value or "").split(".")
            if not hmac.compare_digest(sig, self._sign(f"{exp}.{user}")) or int(exp) < time.time():
                return None
            return base64.urlsafe_b64decode(user.encode()).decode()
        except (ValueError, TypeError):
            return None

    # ---- tailscale identity ----
    def tailscale_user(self, client_host: str | None, headers) -> str | None:
        """The login `tailscale serve` vouches for. Only trusted from loopback, where `tailscale serve` connects
        from; anyone else could have typed the header themselves."""
        login = (headers.get(TS_LOGIN) or "").strip().lower()
        if not login:
            return None
        try:
            if not ipaddress.ip_address(client_host or "").is_loopback:
                return None
        except ValueError:
            return None
        if self.allowed_logins and login not in self.allowed_logins:
            return None
        return login

    def identify(self, client_host: str | None, headers, cookies) -> dict | None:
        user = self.tailscale_user(client_host, headers)
        if user:
            return {"user": user, "name": headers.get(TS_NAME) or user, "method": "tailscale"}
        user = self.cookie_user(cookies.get(COOKIE))
        if user:
            return {"user": user, "name": user, "method": "key"}
        if self.open:
            return {"user": "owner", "name": "owner", "method": "open"}
        return None
