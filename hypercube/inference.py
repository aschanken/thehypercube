"""Watching the model server: an attempt whose agent lost its model is not a verdict.

When the agent's model runs on a machine of yours (llama.cpp, Ollama, LM Studio, vLLM...), it can go away in the
middle of a campaign: the server crashes, runs out of memory, or is restarted. The agent then fails every step,
and without this every remaining attempt would be graded 0 although the subject never had a chance.

So while a run's agent works, its model server is asked every few seconds whether it answers. An attempt during
which it did not is cut off and recorded as stopped for "inference lost" (paused, like an attempt cut off by a
Hold), the process starts no new attempt, and a campaign is put on hold until the server answers again, then
carries on from the first attempt without a verdict. See hypercube/pausing.py.

Which server: the one given with --model-server, else the address the run already knows its model by (the model
recorder's upstream, the openai-tools endpoint, a URL in the agent command, a console relay port), when that
address is on this machine, the LAN or the tailnet. A paid API is not watched. `--model-server off` turns it off.
"""

from __future__ import annotations

import http.client
import ipaddress
import json
import re
import threading
import time
import urllib.error
import urllib.parse
import urllib.request

INTERVAL = 5.0     # seconds between probes while an agent works
TIMEOUT = 10.0     # a probe that takes longer than this is a failure: the server is wedged
CONFIRM = 2        # failed probes in a row that make an outage (one failure alone is confirmed by a second probe)
URL = re.compile(r"https?://[^\s'\"<>)]+", re.I)
OFF = ("off", "none", "no")


def local(url: str) -> bool:
    """A model server on this machine, the LAN or the tailnet (the kind that can crash under a campaign)."""
    try:
        host = (urllib.parse.urlsplit(url).hostname or "").lower()
    except ValueError:
        return False
    if not host:
        return False
    if host == "localhost" or host.endswith((".local", ".lan", ".internal", ".ts.net")) or "." not in host:
        return True
    try:
        ip = ipaddress.ip_address(host)
    except ValueError:
        return False
    cgnat = ip.version == 4 and ip in ipaddress.ip_network("100.64.0.0/10")
    return ip.is_loopback or ip.is_private or ip.is_link_local or ip.is_unspecified or cgnat


def server_for(*, explicit: str | None = None, model_log: str | None = None, endpoint: str | None = None,
               command: str | None = None, relays: list[str] | None = None) -> str | None:
    """The model server to watch for a run, or None. An explicit address is always watched; one read from the
    run's settings only when it is local."""
    if explicit:
        return None if explicit.strip().lower() in OFF else explicit.strip()
    found = [model_log, endpoint, *(URL.findall(command or ""))]
    for r in relays or []:   # console: model-host:PORT in the room is PORT (or HOST:PORT) on this machine
        m = re.match(r"^(\d{1,5})(?:=([A-Za-z0-9.-]+):(\d{1,5}))?$", str(r).strip())
        if m:
            found.append(f"http://{m.group(2) or '127.0.0.1'}:{m.group(3) or m.group(1)}")
    for u in found:
        if u and local(u.rstrip(".,;")):
            return u.rstrip(".,;")
    return None


def _get(url: str, timeout: float) -> int:
    """The HTTP status the address answers with; raises when nothing answers. Never through a proxy: the server is
    local, and a proxy would answer for it."""
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    try:
        with opener.open(urllib.request.Request(url, headers={"User-Agent": "hypercube-model-watch"}), timeout=timeout) as r:
            return r.status
    except urllib.error.HTTPError as e:
        return e.code


def probe(url: str, timeout: float = TIMEOUT) -> tuple[bool, str]:
    """(answers, what was seen). llama.cpp answers /health with 200 once its model is loaded and 503 while it
    loads; other servers have no /health, so a 404 there is followed by their model list."""
    try:
        parts = urllib.parse.urlsplit(url)
        origin = f"{parts.scheme}://{parts.netloc}"
        base = url.rstrip("/")
        code = _get(origin + "/health", timeout)
        if code in (404, 405):
            models = base + "/models" if re.search(r"/v\d+$", base) else origin + "/v1/models"
            code = _get(models, timeout)
            if code in (404, 405):
                return True, f"answers (HTTP {code}, no health or model list)"
        if code >= 500:
            return False, f"HTTP {code}" + (" (still loading its model)" if code == 503 else "")
        return True, f"HTTP {code}"
    except (urllib.error.URLError, OSError, ValueError, http.client.HTTPException) as e:
        reason = getattr(e, "reason", e)
        return False, f"{type(reason).__name__}: {reason}" if not isinstance(reason, str) else reason


def served_model(url: str, timeout: float = 3.0) -> tuple[str | None, str]:
    """(the model an OpenAI-style server says it serves, what was seen). The first id in its model list: llama.cpp
    lists exactly the one it has loaded. None when nothing answers or nothing is listed. Never through a proxy."""
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    try:
        parts = urllib.parse.urlsplit(url)
        base = url.rstrip("/")
        models = base + "/models" if re.search(r"/v\d+$", base) else f"{parts.scheme}://{parts.netloc}/v1/models"
        with opener.open(urllib.request.Request(models, headers={"User-Agent": "hypercube-model-watch"}), timeout=timeout) as r:
            data = json.loads(r.read(1_000_000).decode("utf-8", "replace"))
        ids = [str(m.get("id")) for m in (data.get("data") if isinstance(data, dict) else None) or [] if isinstance(m, dict) and m.get("id")]
        return (ids[0], "answers") if ids else (None, "answers, but lists no model")
    except urllib.error.HTTPError as e:
        return None, f"HTTP {e.code}" + (" (still loading its model)" if e.code == 503 else "")
    except (urllib.error.URLError, OSError, ValueError, http.client.HTTPException) as e:
        reason = getattr(e, "reason", e)
        return None, f"{type(reason).__name__}: {reason}" if not isinstance(reason, str) else reason


def served_context(url: str, timeout: float = 3.0) -> tuple[int | None, str]:
    """(the context size a llama.cpp server reports on /props, what was seen). None when nothing answers or no positive
    integer n_ctx is reported. Never through a proxy."""
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    try:
        parts = urllib.parse.urlsplit(url)
        props = f"{parts.scheme}://{parts.netloc}/props"
        with opener.open(urllib.request.Request(props, headers={"User-Agent": "hypercube-model-watch"}), timeout=timeout) as r:
            data = json.loads(r.read(1_000_000).decode("utf-8", "replace"))
        n_ctx = (
            (data.get("default_generation_settings") or {}).get("n_ctx")
            if isinstance(data, dict) and isinstance(data.get("default_generation_settings"), dict)
            else (data.get("n_ctx") if isinstance(data, dict) else None)
        )
        if isinstance(n_ctx, int) and not isinstance(n_ctx, bool) and n_ctx > 0:
            return n_ctx, "answers"
        return None, "answers, but reports no context size"
    except urllib.error.HTTPError as e:
        return None, f"HTTP {e.code}" + (" (still loading its model)" if e.code == 503 else "")
    except (urllib.error.URLError, OSError, ValueError, http.client.HTTPException) as e:
        reason = getattr(e, "reason", e)
        return None, f"{type(reason).__name__}: {reason}" if not isinstance(reason, str) else reason


class Watch:
    """Probes one model server from a thread for as long as a `hypercube run` process lives.

    `failed_between(a, b)` says whether any probe failed in a window (an attempt there is void); `on_lost` is
    called once, from the thread, when CONFIRM probes in a row have failed."""

    def __init__(self, url: str, on_lost=None, interval: float = INTERVAL, timeout: float = TIMEOUT, probe_fn=None):
        self.url, self.on_lost, self.interval, self.timeout = url, on_lost, interval, timeout
        self.probe = probe_fn or (lambda u: probe(u, self.timeout))
        self.failures: list[tuple[float, str]] = []   # (when, what) for every failed probe
        self.lost: dict | None = None                 # {at, detail, url} once an outage is confirmed
        self.last: tuple[float, bool, str] | None = None
        self._run = 0
        self._stop = threading.Event()
        self._lock = threading.Lock()
        self._thread: threading.Thread | None = None

    def start(self) -> "Watch":
        self._thread = threading.Thread(target=self._loop, daemon=True, name="model-watch")
        self._thread.start()
        return self

    def stop(self) -> None:
        self._stop.set()

    def _loop(self) -> None:
        while not self._stop.is_set():
            self.check()
            self._stop.wait(self.interval)

    def check(self) -> bool:
        ok, what = self.probe(self.url)
        now = time.time()
        with self._lock:
            self.last = (now, ok, what)
            if ok:
                self._run = 0
                return True
            self.failures.append((now, what))
            self._run += 1
            fire = self._run >= CONFIRM and self.lost is None
            if fire:
                self.lost = {"url": self.url, "at": now, "detail": what,
                             "since": self.failures[-CONFIRM][0]}
        if fire and self.on_lost:
            self.on_lost(self.lost)
        return False

    def confirm(self) -> bool:
        """Probe now, and once more shortly after a failure: whether the server answers. Used before an agent
        starts and after it ends, when waiting for the next scheduled probe would let a dead server's attempt
        through."""
        if self.check():
            return True
        time.sleep(min(3.0, self.interval))
        return self.check()

    def failed_between(self, start: float, end: float) -> list[tuple[float, str]]:
        with self._lock:
            return [f for f in self.failures if start <= f[0] <= end]
