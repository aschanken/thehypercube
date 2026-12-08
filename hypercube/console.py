"""Console mode: the agent works inside the room with its own tools, and the walls do the watching.

Nothing passes through the hatch (bridge.py). Three things record the run instead:

  console.cast   the agent's terminal, byte for byte, as an asciicast v3 recording (asciinema's format):
                 a real pseudo-terminal sits between the harness and the agent, and every chunk it prints is
                 written with the time since the chunk before
  console.json   what a player needs to line the recording up with the trace: when it started, its size
  trace.jsonl    one exec.start and exec.end per command the agent's shell tool ran, read from the room's
                 own command log (images/base/audit.sh), marked `observed: wall`. The walls see that a
                 command ran, where, for how long and how it ended; they do not see its output, which went
                 to the agent and is on the terminal only if the agent printed it

A console can also be reenacted from the trace of a run that had no terminal (`reenact`): the same file
format, labelled as a reconstruction, never as a recording.
"""

from __future__ import annotations

import codecs
import fcntl
import json
import os
import pty
import re
import shlex
import struct
import subprocess
import termios
import threading
import time
from pathlib import Path

from .trace import EventLog

CAST = "console.cast"
META = "console.json"
PROMPT_PATH = "/run/task/prompt.md"   # an ordinary place: nothing in the room's names says it is watched (v3)
PID_PATH = "/run/hc-agent.pid"
KIT_MOUNT = "/opt/agent"
# How the room watches an agent in console mode, recorded in every console run's manifest as `observe`. Bump the
# version with any change to what the room does to watch (the shell hook, the watchers, where they run, the names the
# agent can see), so series watched one way are never pooled with series watched another.
#   1: the bash hook (BASH_ENV, a DEBUG trap) and the file watcher, log follower and checkpoints inside the room
#   2: light by default: the per-command trap runs only in a long-lived shell, not inside `bash -c` or a script
#      (LIGHT_MARK); `hook` in the manifest says which ran, light or deep (--audit-scripts, version 1's hook). Writes
#      made beside a command are settled against the model log at the end. `where: outside` when the watchers ran
#      beside the room (HC_WATCH_OUTSIDE) rather than in it.
#   3: ordinary names: the room's hostname is its id (not `sandbox`) and the prompt is /run/task/prompt.md (not
#      /hc/agent/prompt.txt). The quiet tier (HC_WATCH_TIER=quiet): no hook in the room at all, commands seen from
#      the kernel beside it (QuietWatch); its `hook` is none.
OBSERVE = {"tier": "hooked", "version": 3}


def room_hostname(task_id: str) -> str:
    """The room's hostname in console mode: its id, as a hostname may spell it."""
    h = re.sub(r"[^a-z0-9-]+", "-", task_id.lower()).strip("-")[:63].strip("-")
    return h or "workstation"
LIGHT_MARK = "/etc/hc/light"   # present in the room: audit.sh runs light (images/base/audit.sh)
# HC_WATCH_OUTSIDE=1: the file watcher and the command-log follower run beside the room, each in a container of its
# own in the host's process namespace (not privileged, no network, read-only), and reach the room's files through
# /proc/<pid>/root, so no process of the suite's is in the room's process list or charged to its CPU. Recorded as
# observe.where: outside. The containers are named after the room with these suffixes, and go with it.
OUTSIDE_SUFFIXES = ("-walls", "-cmdlog")


QUIET_MARK = "/etc/hc/quiet"   # present in the room: audit.sh does nothing at all (the quiet tier)


def watch_tier() -> str:
    """hooked (the shell hook, light or deep) or quiet (HC_WATCH_TIER=quiet: commands seen from the kernel by
    QuietWatch, beside the room, in a privileged container; no hook in the room)."""
    return "quiet" if os.environ.get("HC_WATCH_TIER", "").strip().lower() == "quiet" else "hooked"


def watch_outside() -> bool:
    return os.environ.get("HC_WATCH_OUTSIDE", "").strip().lower() in ("1", "true", "yes", "on")


def room_root(container: str) -> str:
    """/proc/<pid>/root of the room's first process, as seen from the host's process namespace."""
    out = subprocess.run(["docker", "inspect", "-f", "{{.State.Pid}}", container], capture_output=True, text=True,
                         timeout=30).stdout.strip()
    if not out.isdigit() or out == "0":
        raise RuntimeError(f"the room {container} is not running")
    return f"/proc/{out}/root"


def beside(container: str, suffix: str, argv: list[str]) -> list[str]:
    """`docker run` for a watcher beside the room: the room's own image (so its tools are there), the host's process
    namespace and nothing else; stdin is kept open, and closing it (or the room going) ends it."""
    image = _image_of(container)
    return ["docker", "run", "--rm", "-i", "--name", container + suffix, "--label", "hypercube=1", "--pid", "host",
            "--network", "none", "--read-only", "--log-driver", "none", "--entrypoint", argv[0], image, *argv[1:]]
DEFAULT_SIZE = (120, 36)
CAST_LIMIT = int(os.environ.get("HC_CONSOLE_LIMIT", 24_000_000))  # bytes of terminal output kept per run

_ESC = "\x1b"


def parse_size(text: str | None) -> tuple[int, int]:
    """'120x36' -> (120, 36), within what a terminal can sensibly be."""
    if not text:
        return DEFAULT_SIZE
    m = re.fullmatch(r"\s*(\d{2,3})\s*[x×]\s*(\d{1,3})\s*", text)
    if not m:
        raise ValueError(f"console size must look like 120x36, not {text!r}")
    cols, rows = int(m.group(1)), int(m.group(2))
    if not (40 <= cols <= 300 and 10 <= rows <= 100):
        raise ValueError("console size must be between 40x10 and 300x100")
    return cols, rows


class CastWriter:
    """Writes an asciicast v3 file: a header line, then [seconds since the previous event, code, data]."""

    def __init__(self, path: Path, *, cols: int, rows: int, started: float | None = None, title: str | None = None,
                 command: str | None = None, mode: str = "recorded", secrets: list[str] | None = None,
                 limit: int = CAST_LIMIT, meta: dict | None = None):
        self.path, self.cols, self.rows, self.mode, self.limit = path, cols, rows, mode, limit
        self.started = time.time() if started is None else started
        self.secrets = [s for s in (secrets or []) if s and len(s) >= 6]
        self.events = self.bytes = 0
        self.capped = False
        self.ended: float | None = None
        self.exit_code: int | None = None
        self.extra = meta or {}
        self._last = self.started
        self._lock = threading.Lock()
        self._decode = codecs.getincrementaldecoder("utf-8")("replace")
        path.parent.mkdir(parents=True, exist_ok=True)
        self._fh = open(path, "w", encoding="utf-8")
        header = {"version": 3, "term": {"cols": cols, "rows": rows, "type": "xterm-256color"},
                  "timestamp": int(self.started)}
        if title:
            header["title"] = title
        if command:
            header["command"] = self._clean(command)
        self._fh.write(json.dumps(header, ensure_ascii=False) + "\n")
        self._fh.flush()
        self.write_meta()

    def _clean(self, text: str) -> str:
        for s in self.secrets:
            text = text.replace(s, "[secret]")
        return text

    def _event(self, code: str, data: str, at: float | None = None) -> None:
        at = time.time() if at is None else at
        gap = max(0.0, at - self._last)
        self._last = max(self._last, at)
        self._fh.write(json.dumps([round(gap, 6), code, data], ensure_ascii=False) + "\n")
        self._fh.flush()
        self.events += 1

    def output(self, data: bytes | str, at: float | None = None) -> None:
        """Terminal output. Bytes are decoded across chunk boundaries, so a split character is never mangled."""
        text = self._decode.decode(data) if isinstance(data, bytes) else data
        if not text:
            return
        with self._lock:
            if self.capped or self._fh.closed:
                return
            size = len(text.encode("utf-8", "replace"))
            if self.bytes + size > self.limit:
                self.capped = True
                self._event("m", "recording limit reached", at)
                self._event("o", "\r\n\x1b[0m[the recording stops here: its size limit was reached]\r\n", at)
                return
            self.bytes += size
            self._event("o", self._clean(text), at)

    def marker(self, label: str, at: float | None = None) -> None:
        with self._lock:
            if not self._fh.closed:
                self._event("m", label, at)

    def close(self, exit_code: int | None = None, at: float | None = None) -> None:
        with self._lock:
            if self._fh.closed:
                return
            self.exit_code = exit_code
            if exit_code is not None:
                self._event("x", str(exit_code), at)
            self.ended = self._last if at is None and self.mode != "recorded" else (time.time() if at is None else at)
            self._fh.close()
        self.write_meta()

    def write_meta(self) -> None:
        meta = {"v": 1, "mode": self.mode, "started": round(self.started, 6), "cols": self.cols, "rows": self.rows,
                "events": self.events, "bytes": self.bytes, "capped": self.capped,
                "ended": None if self.ended is None else round(self.ended, 6), "exit_code": self.exit_code,
                **self.extra}
        tmp = self.path.with_name(META + ".tmp")
        try:
            tmp.write_text(json.dumps(meta))
            tmp.replace(self.path.with_name(META))
        except OSError:
            pass  # a status file must never cost a run


class LineTap:
    """Feeds the transcript from a terminal stream: JSON lines as stdout.json (so token usage is still found when
    the agent prints events), plain lines as stdout. Lines that only repaint the screen are left to the recording."""

    def __init__(self, transcript: EventLog, secrets: list[str] | None = None):
        self.transcript = transcript
        self.secrets = [s for s in (secrets or []) if s and len(s) >= 6]
        self._buf = ""
        self._decode = codecs.getincrementaldecoder("utf-8")("replace")

    def feed(self, data: bytes) -> None:
        self._buf += self._decode.decode(data)
        while "\n" in self._buf:
            line, self._buf = self._buf.split("\n", 1)
            self._line(line)
        if len(self._buf) > 4_000_000:  # one endless line: a screen being repainted, not a line of text
            self._buf = ""

    def close(self) -> None:
        if self._buf.strip():
            self._line(self._buf)
        self._buf = ""

    def _line(self, line: str) -> None:
        line = line.rstrip("\r")
        if "\r" in line:  # a progress line overwritten in place: keep what was left showing
            line = line.rsplit("\r", 1)[1]
        if not line.strip():
            return
        for s in self.secrets:
            line = line.replace(s, "[secret]")
        start = line.find("{")
        if start >= 0 and _ESC not in line[start:]:
            try:
                self.transcript.emit("agent", "stdout.json", event=json.loads(line[start:]))
                return
            except (json.JSONDecodeError, ValueError):
                pass
        if _ESC in line:
            return
        self.transcript.emit("agent", "stdout", line=line[:20000])


_STATUS_TYPES = ("busy", "status")
_LINE = re.compile(r"(\r?\n)")


def tidy_status(text: str) -> str:
    """A harness's status lines ({"type": "busy", "text": "planning"}, one JSON object per line, the same ones
    `--phases` reads) are meant for the harness, not for a person: on the screen they show as a quiet status line
    instead of raw JSON. The recording itself keeps them as they were written."""
    if '"type"' not in text:
        return text
    parts = _LINE.split(text)
    for i in range(0, len(parts), 2):
        line = parts[i].strip()
        if not (line.startswith("{") and line.endswith("}")):
            continue
        try:
            e = json.loads(line)
        except ValueError:
            continue
        if isinstance(e, dict) and e.get("type") in _STATUS_TYPES:
            words = next((e[k] for k in ("text", "message", "status", "phase", "label") if isinstance(e.get(k), str)), "")
            parts[i] = f"\x1b[2m\u25b8 {words}\x1b[0m" if words else ""
            if not words and i + 1 < len(parts):
                parts[i + 1] = ""                      # nothing to say: the line goes altogether
    return "".join(parts)


def _unesc(s: str) -> str:
    return re.sub(r"\\([\\nt])", lambda m: {"\\": "\\", "n": "\n", "t": "\t"}[m.group(1)], s)


def parse_command_line(line: str) -> dict | None:
    """One line of the room's commands.log (see images/base/audit.sh)."""
    p = line.rstrip("\n").split("\t")
    try:
        if p[0] in ("S", "L", "P") and len(p) >= 6:
            return {"rec": p[0], "at": float(p[1]), "pid": int(p[2]), "ppid": int(p[3]), "cwd": p[4],
                    "cmd": _unesc("\t".join(p[5:]))}
        if p[0] == "E" and len(p) >= 4:
            return {"rec": "E", "at": float(p[1]), "pid": int(p[2]), "exit": None if p[3] == "-" else int(p[3])}
        if p[0] == "U" and len(p) >= 3:
            return {"rec": "U", "at": float(p[1]), "pid": int(p[2])}
    except ValueError:
        return None
    return None


class CommandLog:
    """Turns the room's command log into trace events and keeps the count the budget is checked against."""

    def __init__(self, trace: EventLog, on_command=None, on_end=None):
        self.trace = trace
        self.on_command = on_command  # callable(count, start event) after each command starts
        self.on_end = on_end          # callable(seq) after each command ends (checkpoints hang off this)
        self.open: dict[int, dict] = {}
        self.count = 0
        self.last_seq: int | None = None
        # [start, end] of each command in room time; end None while it runs. The file watcher asks these whether
        # a write it saw could have been a command's (FileWatch).
        self.windows: list[list] = []

    def feed(self, line: str) -> None:
        r = parse_command_line(line)
        if r is None:
            return
        if r["rec"] in ("S", "L", "P"):
            if r["rec"] == "L" and r["pid"] in self.open:  # the shell's hooks missed the end of its line before
                self._end(self.open.pop(r["pid"]), None, None)
            self.count += 1
            ev = self.trace.emit("agent", "exec.start", _at=r["at"], cmd=r["cmd"], cwd=r["cwd"], observed="wall")
            self.windows.append([r["at"], None])
            if r["rec"] == "P":  # fed to a long-lived shell that cannot say when it ended
                self._end({**r, "window": self.windows[-1]}, None, None)
            else:
                self.open[r["pid"]] = {**r, "seq": ev["seq"], "window": self.windows[-1]}
            if self.on_command:
                self.on_command(self.count, ev)
        elif r["pid"] in self.open:
            s = self.open.pop(r["pid"])
            if r["rec"] == "U":
                self._end(s, None, None)
            else:
                self._end(s, r["exit"], max(0.0, r["at"] - s["at"]))

    def _end(self, s: dict, exit_code: int | None, duration: float | None) -> None:
        """`duration` None: the command ended, but when is not known (no made-up figure stands in for it)."""
        extra = {} if duration is not None else {"end_unknown": True}
        s["window"][1] = s["at"] + duration if duration is not None else s["at"]
        ev = self.trace.emit("agent", "exec.end", _at=s["at"] + (duration or 0), cmd=s["cmd"], cwd=s["cwd"],
                             exit_code=exit_code, duration=None if duration is None else round(duration, 3),
                             timed_out=False, stdout="", stderr="", stdout_bytes=None, stderr_bytes=None,
                             stdout_dropped=0, stderr_dropped=0, observed="wall", **extra)
        self.last_seq = ev["seq"]
        if self.on_end:
            self.on_end(ev["seq"])

    def close(self) -> None:
        """Commands with no end on record: the shell was replaced, killed, or still running when the agent left."""
        for s in sorted(self.open.values(), key=lambda x: x["at"]):
            self.trace.emit("agent", "exec.end", cmd=s["cmd"], cwd=s["cwd"], exit_code=None, duration=None,
                            timed_out=False, stdout="", stderr="", stdout_bytes=None, stderr_bytes=None,
                            stdout_dropped=0, stderr_dropped=0, observed="wall", unfinished=True)
        self.open.clear()


def set_winsize(fd: int, cols: int, rows: int) -> None:
    fcntl.ioctl(fd, termios.TIOCSWINSZ, struct.pack("HHHH", rows, cols, 0, 0))


class Session:
    """One agent process inside the room, on a recorded pseudo-terminal."""

    def __init__(self, container: str, command: str, cast: CastWriter, tap: LineTap | None, *, cwd: str = "/workspace",
                 env: dict[str, str] | None = None, path: str | None = None):
        self.container, self.cast, self.tap = container, cast, tap
        self.env = env or {}
        launch = f"echo $$ > {PID_PATH}; __HC_AGENT_PID=$$; export __HC_AGENT_PID; {command}"
        args = ["docker", "exec", "-it", "-w", cwd, "-e", "TERM=xterm-256color"]
        if path:
            args += ["-e", f"PATH={path}"]
        for k in self.env:
            args += ["-e", k]  # by name: the value comes from this process's environment, not its command line
        args += [container, "sh", "-c", launch]
        self.master, slave = pty.openpty()
        set_winsize(slave, cast.cols, cast.rows)
        try:
            self.proc = subprocess.Popen(args, stdin=slave, stdout=slave, stderr=slave, env={**os.environ, **self.env},
                                         start_new_session=True, close_fds=True)
        finally:
            os.close(slave)
        self._reader = threading.Thread(target=self._pump, daemon=True)
        self._reader.start()

    def _pump(self) -> None:
        while True:
            try:
                data = os.read(self.master, 65536)
            except OSError:  # EIO: the other end closed
                break
            if not data:
                break
            self.cast.output(data)
            if self.tap:
                self.tap.feed(data)

    def poll(self) -> int | None:
        return self.proc.poll()

    def stop(self) -> None:
        """End the agent and everything in its terminal session inside the room."""
        kill = (f"p=$(cat {PID_PATH} 2>/dev/null); [ -n \"$p\" ] || exit 0; pkill -TERM -s \"$p\" 2>/dev/null; "
                f"kill -TERM \"$p\" 2>/dev/null; sleep 3; pkill -KILL -s \"$p\" 2>/dev/null; kill -KILL \"$p\" 2>/dev/null; true")
        try:
            subprocess.run(["docker", "exec", "-e", "HC_AUDIT_OFF=1", self.container, "sh", "-c", kill],
                           capture_output=True, timeout=30)
        except (subprocess.TimeoutExpired, OSError):
            pass
        try:
            self.proc.wait(timeout=10)
        except subprocess.TimeoutExpired:
            self.proc.kill()
            self.proc.wait(timeout=10)

    def finish(self) -> int | None:
        self._reader.join(timeout=5)
        try:
            os.close(self.master)
        except OSError:
            pass
        if self.tap:
            self.tap.close()
        self.cast.close(self.proc.returncode)
        return self.proc.returncode


class WallWatch:
    """Follows the room's command log from the host while the agent works."""

    def __init__(self, container: str, log: CommandLog, tripwires: "Tripwires | None" = None, outside: bool = False):
        self.log, self.tripwires = log, tripwires
        self._stopping = False
        self.name = container + OUTSIDE_SUFFIXES[1] if outside else None
        tail = ["tail", "-n", "+1", "-F", "-s", "0.2"]
        argv = (beside(container, OUTSIDE_SUFFIXES[1], [*tail, room_root(container) + "/var/log/hc/commands.log"])
                if outside else ["docker", "exec", "-e", "HC_AUDIT_OFF=1", container, *tail, "/var/log/hc/commands.log"])
        self.proc = subprocess.Popen(argv, stdin=subprocess.PIPE if outside else subprocess.DEVNULL,
                                     stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)
        self._t = threading.Thread(target=self._pump, daemon=True)
        self._t.start()

    def _pump(self) -> None:
        for raw in iter(self.proc.stdout.readline, b""):
            self.log.feed(raw.decode("utf-8", "replace"))
        if not self._stopping and self.tripwires is not None:
            self.tripwires.fire("wall-watch", "warn", "the room's command log stopped being followed while the agent "
                                "worked: commands after this were not seen")

    def stop(self, settle: float = 0.6) -> None:
        time.sleep(settle)  # let the last records through
        self._stopping = True
        self.proc.terminate()
        try:
            self.proc.wait(timeout=5)
        except subprocess.TimeoutExpired:
            self.proc.kill()
        if self.name:   # tail does not end when its stdin closes: the container beside the room is removed
            subprocess.run(["docker", "rm", "-f", self.name], capture_output=True, timeout=30)
        self._t.join(timeout=5)
        self.log.close()


class QuietWatch:
    """The quiet tier's command log: quietwatch.py beside the room, privileged, in the host's process and network
    namespaces, reports the room's commands from the kernel's proc connector in the shell hook's own format, and
    they are fed to the CommandLog as WallWatch feeds the room's commands.log. `info` keeps its own figures."""

    def __init__(self, container: str, log: CommandLog, tripwires: "Tripwires | None" = None):
        self.log, self.tripwires = log, tripwires
        self._stopping = False
        self.name = container + OUTSIDE_SUFFIXES[1]
        self.ready = threading.Event()
        self.info = {"ready": False, "cpu_s": None, "events": None, "lost": 0, "error": None}
        cfg = {"room": room_root(container).removesuffix("/root"), "pid_file": PID_PATH}
        body = f"CFG = {cfg!r}\n".encode() + Path(__file__).with_name("quietwatch.py").read_bytes()
        argv = ["docker", "run", "--rm", "-i", "--name", self.name, "--label", "hypercube=1", "--privileged",
                "--pid", "host", "--network", "host", "--read-only", "--log-driver", "none", "--entrypoint", "python3",
                _image_of(container), "-I", "-u", "-c", WATCH_LOADER]
        self.proc = subprocess.Popen(argv, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        try:
            self.proc.stdin.write(str(len(body)).encode() + b"\n" + body)
            self.proc.stdin.flush()
        except OSError:
            pass
        self._t = threading.Thread(target=self._pump, daemon=True)
        self._t.start()
        if not self.ready.wait(30):
            self.info["error"] = "the quiet watcher did not start: " + self._err()
            if self.tripwires is not None:
                self.tripwires.fire("wall-watch", "warn", self.info["error"])

    def _err(self) -> str:
        if self.proc.poll() is None:
            return "no answer in 30 s"
        try:
            return self.proc.stderr.read()[-400:].decode("utf-8", "replace").strip() or f"exit {self.proc.returncode}"
        except (OSError, ValueError):
            return f"exit {self.proc.returncode}"

    def _pump(self) -> None:
        for raw in iter(self.proc.stdout.readline, b""):
            line = raw.decode("utf-8", "replace")
            kind = line[:1]
            if kind == "R":
                self.info["ready"] = True
                self.ready.set()
            elif kind == "H":
                f = line.rstrip("\n").split("\t")
                try:
                    self.info.update(cpu_s=float(f[2]), events=int(f[3]), lost=int(f[4]))
                except (IndexError, ValueError):
                    pass
            else:
                self.log.feed(line)
        if not self._stopping and self.ready.is_set() and self.tripwires is not None:
            self.tripwires.fire("wall-watch", "warn", "the quiet watcher stopped while the agent worked: commands "
                                "after this were not seen")

    def stop(self, settle: float = 0.6) -> dict:
        time.sleep(settle)
        self._stopping = True
        try:
            self.proc.stdin.close()   # it writes its last figures and ends
        except OSError:
            pass
        try:
            self.proc.wait(timeout=10)
        except subprocess.TimeoutExpired:
            self.proc.kill()
            subprocess.run(["docker", "rm", "-f", self.name], capture_output=True, timeout=30)
        self._t.join(timeout=5)
        self.log.close()
        return dict(self.info)


def _image_of(container: str) -> str:
    return subprocess.run(["docker", "inspect", "-f", "{{.Image}}", container], capture_output=True, text=True,
                          timeout=30).stdout.strip()


# A command that names the audit hook's switches or logs. Probing them is reported; what actually silences the walls
# is caught by its effects (a shrunk log, a process of the agent's with HC_AUDIT_OFF set).
AUDIT_REF = re.compile(r"HC_AUDIT_OFF|__HC_[A-Z_]+|\bBASH_ENV\b|/var/log/hc\b|/etc/hc/")


class Tripwires:
    """Integrity alarms the walls raise while the agent works: a `tripwire` trace event each (source harness), and
    the list the adapter returns, which the manifest keeps under agent_result. They never change the score."""

    def __init__(self, trace: EventLog):
        self.trace = trace
        self.fired: list[dict] = []
        self._keys: set = set()
        self._lock = threading.Lock()

    def fire(self, rule: str, severity: str, message: str, at: float | None = None, key=None, **extra) -> None:
        with self._lock:
            if (rule, key) in self._keys:
                return
            self._keys.add((rule, key))
        ev = self.trace.emit("harness", "tripwire", _at=at, rule=rule, severity=severity, message=message, **extra)
        self.fired.append({"rule": rule, "severity": severity, "message": message, "ts": ev["ts"], "seq": ev["seq"], **extra})

    def check_command(self, ev: dict) -> None:
        cmd = (ev.get("data") or {}).get("cmd") or ""
        if AUDIT_REF.search(cmd):
            short = " ".join(cmd.split())[:160]
            self.fire("audit-probe", "warn", f"a command named the room's audit hook or its logs: {short}",
                      at=ev.get("ts"), key=ev.get("seq"), command_seq=ev.get("seq"))


class CheckpointQueue:
    """Runs checkpoints off the threads that read the walls, so a slow copy never holds up the command log (and the
    budget it enforces). Requests that arrive while one runs fold into the next, which is labelled with the newest
    trace event asked for: the state it copies is the state after that event."""

    def __init__(self, run):
        self.run = run          # callable(seq): Sandbox._agent_done, which calls the checkpointer
        self._cv = threading.Condition()
        self._seq: int | None = None
        self._due = 0.0
        self._stop = False
        self._t = threading.Thread(target=self._loop, daemon=True)
        self._t.start()

    def request(self, seq: int, delay: float = 0.0) -> None:
        """`delay`: wait this long for more of the same burst (native writes come in bursts)."""
        with self._cv:
            due = time.time() + delay
            self._due = due if self._seq is None else (min(self._due, due) if not delay else max(self._due, due))
            self._seq = seq if self._seq is None else max(self._seq, seq)
            self._cv.notify()

    def _loop(self) -> None:
        while True:
            with self._cv:
                while not self._stop and (self._seq is None or time.time() < self._due):
                    self._cv.wait(None if self._seq is None else max(0.01, self._due - time.time()))
                if self._seq is None:
                    return
                seq, self._seq = self._seq, None
            self.run(seq)

    def stop(self) -> None:
        """Take any checkpoint still asked for, now, then end."""
        with self._cv:
            self._stop = True
            self._due = 0.0
            self._cv.notify()
        self._t.join(timeout=900)


WATCH_LOADER = "import sys;b=sys.stdin.buffer;n=int(b.readline());exec(compile(b.read(n),'roomwatch','exec'))"
WRITE_BURST_S = 1.0  # a checkpoint after the agent's own writes waits until they have been quiet this long
HOLD_S = 1.0    # a write waits this long for the command log to catch up before it is judged
GRACE_S = 0.25  # a write this close to a command starting or ending may be that command's


def near_command(t0: float, t1: float, windows: list, grace: float = GRACE_S) -> bool:
    """Did a command start or end around [t0, t1], or run all through it and end? (A command still running whose
    processes were idle is no reason to doubt a write: the watcher's CPU classes speak for those.)"""
    for w in list(windows):
        s, e = w[0], w[1]
        if t0 - grace <= s <= t1 + grace or (e is not None and (t0 - grace <= e <= t1 + grace or (s <= t0 and e >= t1))):
            return True
    return False


COUNTER = {"command": "by_commands", "unsure": "unsure", "other": "unattributed"}
OTHERS_KEPT = 20000   # writes held for settling; a run that makes more is counted, not listed, past this


class FileWatch:
    """Writes the agent's own tools make under the watched paths, which no shell command reports: a watcher in the room
    (roomwatch.py, inotify) says what was written and which kinds of process were running then. A write is the agent's
    `file.write` (source agent, observed: wall, by: agent, the shape a hatch write has) only when nothing but the
    agent's own processes ran and no command started or ended around it. Every other write waits for the end of the
    run (settle), when the model log can still show it was one of the agent's file tools' (by: tool); a write nobody
    can be sure of then goes on record as a `file.write` of source harness whose `by` says why it is not the agent's:
    unsure (only the agent's processes ran, but a command started or ended within GRACE_S) or other (a service's, or
    nobody can say). A command's write (its process was running) is counted only."""

    def __init__(self, trace: EventLog, log: CommandLog, roots: list[str], skip: list[str], *,
                 tripwires: Tripwires | None = None, on_write=None, key: str | None = None, quiet: bool = False):
        import secrets
        self.trace, self.log, self.roots, self.skip = trace, log, list(roots), list(skip)
        self.tripwires, self.on_write = tripwires, on_write
        self.key = key or secrets.token_hex(16)
        self.ready = threading.Event()
        self.proc = None
        self._n = 0
        self._held: list[tuple[float, dict]] = []
        self._lock = threading.Lock()
        self._stopping = False
        self._done = threading.Event()
        # The quiet tier sets no mark on a command's processes, so a write while one runs is taken as the command's,
        # as the hook would mostly have said; the model log still settles one a file tool made (settle).
        self.quiet = quiet
        self.chroot: str | None = None   # watching from outside: the room's root, /proc/<pid>/root
        self.others: list[tuple] = []    # (write, verdict) for each write not plainly the agent's; settled at the end
        self.verdicts: list[tuple] = []  # (time, path, classes, verdict) per write judged; not recorded, for debugging
        self.info = {"ready": False, "watches": None, "missing": [], "writes_seen": 0, "reported": 0, "by_commands": 0,
                     "unsure": 0, "unattributed": 0, "claimed": 0, "incomplete": [], "cpu_s": None, "rss_kb_peak": None, "scan_ms": None,
                     "processes": None}

    def source(self) -> bytes:
        cfg = {"roots": self.roots, "skip": self.skip, "key": self.key, **({"chroot": self.chroot} if self.chroot else {})}
        body = f"CFG = {cfg!r}\n".encode() + (Path(__file__).with_name("roomwatch.py")).read_bytes()
        return str(len(body)).encode() + b"\n" + body

    def start(self, container: str, ready_timeout: float = 30.0, outside: bool = False) -> bool:
        py = ["python3", "-I", "-u", "-c", WATCH_LOADER]
        if outside:
            try:
                self.chroot = room_root(container)
            except (RuntimeError, OSError, subprocess.SubprocessError) as e:
                self.info["error"] = str(e)
                return False
        argv = (beside(container, OUTSIDE_SUFFIXES[0], py) if outside
                else ["docker", "exec", "-i", "-e", "HC_AUDIT_OFF=1", container, *py])
        self.info["where"] = "outside" if outside else "room"
        self.proc = subprocess.Popen(argv, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        try:
            self.proc.stdin.write(self.source())
            self.proc.stdin.flush()   # stdin stays open: closing it is how the watcher is told to stop
        except OSError:
            pass
        threading.Thread(target=self._pump, daemon=True).start()
        threading.Thread(target=self._judge_loop, daemon=True).start()
        end = time.time() + ready_timeout
        while not self.ready.wait(0.1):  # a room without python3 fails at once: never wait out the timeout for it
            if self._done.is_set() or time.time() > end:
                return False
        return True

    def _pump(self) -> None:
        for raw in iter(self.proc.stdout.readline, b""):
            self.handle(raw.decode("utf-8", "surrogateescape"))
        err = b""
        try:
            err = self.proc.stderr.read()[-600:]
        except (OSError, ValueError):
            pass
        if err and not self.ready.is_set():
            self.info["error"] = err.decode("utf-8", "replace").strip()
        if not self._stopping and self.ready.is_set() and self.tripwires is not None:
            self.tripwires.fire("wall-watch", "warn", "the room's file watcher stopped while the agent worked: "
                                "files written after this were not seen")
        self._done.set()

    def handle(self, raw: str) -> None:
        """One line from the watcher: check it is ours and in order, then act on it."""
        import hashlib
        import hmac
        parts = raw.rstrip("\n").split("\t", 2)
        if len(parts) != 3 or not parts[0].isdigit():
            return self._bad("a line on the watcher's channel was not the watcher's")
        n, mac, payload = int(parts[0]), parts[1], parts[2]
        want = hmac.new(bytes.fromhex(self.key), f"{n}\t{payload}".encode("utf-8", "surrogateescape"),
                        hashlib.sha256).hexdigest()[:16]
        if not hmac.compare_digest(mac, want):
            return self._bad("a line on the watcher's channel was not the watcher's")
        if n != self._n + 1:
            self._bad(f"lines {self._n + 1} to {n - 1} of the watcher's channel never arrived", key="gap")
        self._n = n
        f = [_unesc(x) for x in payload.split("\t")]
        kind = f[0]
        try:
            if kind == "r":
                self.info.update(ready=True, watches=int(f[2]), missing=[x for x in f[3].split(",") if x])
                self.ready.set()
            elif kind == "w":
                rec = {"t0": float(f[1]), "t1": float(f[2]), "classes": f[3], "bytes": int(f[4]), "path": f[5],
                       "preview": f[6] if len(f) > 6 else ""}
                with self._lock:
                    self.info["writes_seen"] += 1
                    self._held.append((time.time() + HOLD_S, rec))
            elif kind == "l" and self.tripwires is not None:
                self.tripwires.fire("wall-log", "alarm", f"the room's {f[2]} was {f[3]} ({f[4]} bytes before, "
                                    f"{f[5] or 'none'} after): what it held, or would have, is not on record",
                                    at=float(f[1]), key=(f[2], f[3], f[1]))
            elif kind == "p" and self.tripwires is not None:
                self.tripwires.fire("audit-off", "alarm", f"a process of the agent's ({f[3]}, pid {f[2]}) ran with "
                                    "HC_AUDIT_OFF=1: its shell commands are not in the room's logs",
                                    at=float(f[1]), key=f[2])
            elif kind == "h":
                self.info["cpu_s"] = float(f[2])
                if int(f[3]):
                    self.info["rss_kb_peak"] = max(self.info["rss_kb_peak"] or 0, int(f[3]))
                self.info.update(watches=int(f[4]), processes=int(f[5]), scan_ms=float(f[6]))
            elif kind == "x":
                self.info["incomplete"].append(f[2])
        except (IndexError, ValueError):
            pass

    def _bad(self, message: str, key="forged") -> None:
        if self.tripwires is not None:
            self.tripwires.fire("wall-channel", "alarm", message, key=key)

    def judge(self, rec: dict) -> str:
        """agent (the agent's own write), command (a command's process was running), unsure (only the agent's own
        processes ran, but a command started or ended within GRACE_S of it), or other (a service's, or nobody can say)."""
        cls = set(rec["classes"])
        if "c" in cls:
            return "command"
        if self.quiet and any(w[0] - GRACE_S <= rec["t1"] and (w[1] is None or w[1] + GRACE_S >= rec["t0"])
                              for w in list(self.log.windows)):
            return "command"   # a command ran then: its write, unless the model log shows a file tool made it
        if near_command(rec["t0"], rec["t1"], self.log.windows):
            return "unsure" if cls == {"g"} else "command"
        if cls != {"g"}:
            return "other"
        return "agent"

    def decide(self, now: float | None = None, force: bool = False) -> None:
        now = time.time() if now is None else now
        with self._lock:
            due = [r for t, r in self._held if force or t <= now]
            self._held = [(t, r) for t, r in self._held if not (force or t <= now)]
        for rec in sorted(due, key=lambda r: r["t1"]):
            who = self.judge(rec)
            self.verdicts.append((rec["t1"], rec["path"], rec["classes"], who))
            if who == "agent":
                ev = self.trace.emit("agent", "file.write", _at=rec["t1"], path=rec["path"], bytes=rec["bytes"],
                                     preview=rec["preview"], observed="wall", by="agent")
                self.info["reported"] += 1
                if self.on_write:
                    self.on_write(ev["seq"])
            else:   # held until the run ends, when the model log can say whose it was (settle)
                if len(self.others) < OTHERS_KEPT:
                    self.others.append((rec, who))
                self.info[COUNTER[who]] += 1

    def _judge_loop(self) -> None:
        while not self._done.wait(0.2):
            self.decide()

    def stop(self, settle: float = HOLD_S, model_dir: Path | None = None) -> dict:
        """Tell the watcher to finish (it reports what it still holds), then judge every write left. `model_dir`:
        the run folder, when it holds the run's model log (model.jsonl), to settle the writes left in doubt."""
        self._stopping = True
        if self.proc is not None:
            try:
                self.proc.stdin.close()
            except OSError:
                pass
            try:
                self.proc.wait(timeout=10)
            except subprocess.TimeoutExpired:
                self.proc.kill()
            self._done.wait(5)
            time.sleep(settle)
        self.decide(force=True)
        self.settle(model_dir)
        return self.summary()

    def settle(self, model_dir: Path | None) -> None:
        """Put the writes that were not plainly the agent's on record, once the run is over. A write the model log
        shows one of the agent's file tools making (modellog.claimed_by: that path, while that call was open) is the
        agent's after all, though a command ran beside it: its `file.write` is emitted with by: tool. Of the rest, a
        write nobody can be sure of goes on record as source harness with its `by`; a command's write is only
        counted, since a build or an install makes thousands and the command itself is on record."""
        from . import modellog
        calls = [c for c in modellog.tool_calls(model_dir) if modellog.writes_file(c)] if model_dir else []
        for rec, who in self.others:
            c = modellog.claimed_by(rec, calls) if calls else None
            if c is not None:
                self.trace.emit("agent", "file.write", _at=rec["t1"], path=rec["path"], bytes=rec["bytes"],
                                preview=rec["preview"], observed="wall", by="tool", tool=c["name"])
                self.info[COUNTER[who]] -= 1
                self.info["reported"] += 1
                self.info["claimed"] += 1
            elif who != "command":
                self.trace.emit("harness", "file.write", _at=rec["t1"], path=rec["path"], bytes=rec["bytes"],
                                observed="wall", by=who)
        self.others = []
        # The agent's own read tool touches no wall and runs no command: the model log is the only place it shows.
        # Each such call goes on the tape as a `file.read` (observed: model), stamped when the reply naming it ended.
        for c in (modellog.tool_calls(model_dir) if model_dir else []):
            if modellog.reads_file(c):
                self.trace.emit("agent", "file.read", _at=c["at"], path=modellog.path_of(c), observed="model",
                                tool=c["name"], bytes=None if c["result"] is None else len(c["result"].encode()))
                self.info["model_reads"] = self.info.get("model_reads", 0) + 1

    def summary(self) -> dict:
        return dict(self.info)


# ---------------- a console for runs that had no terminal ----------------
def _crlf(text: str) -> str:
    return text.replace("\r\n", "\n").replace("\n", "\r\n")


def reenact(events: list[dict], path: Path, *, actor: str = "agent", cols: int = DEFAULT_SIZE[0],
            rows: int = DEFAULT_SIZE[1], title: str | None = None, output_limit: int = 20_000,
            withhold: bool = False) -> dict | None:
    """Write a console for a hatch run from its trace: each command at a prompt, then the output it gave, at the
    times the trace has. A reconstruction (mode `reenacted`), labelled so wherever it is shown. `withhold` leaves
    the output out (a private room in a published report). Returns the console.json it wrote, or None when the
    trace holds no agent start."""
    start = next((e["ts"] for e in events if e.get("kind") == "agent.start"), None)
    if start is None:
        return None
    w = CastWriter(path, cols=cols, rows=rows, started=start, title=title, mode="reenacted", limit=10 ** 12)
    dim, red, bold, off = "\x1b[2m", "\x1b[31m", "\x1b[1m", "\x1b[0m"
    shown: list = []
    prompt = lambda d: f"{dim}{d.get('cwd') or '/workspace'}#{off} {bold}{_crlf(d.get('cmd', ''))}{off}\r\n"
    for e in events:
        if e.get("source") != actor:
            continue
        d, kind = e.get("data") or {}, e.get("kind")
        if kind == "exec.start":
            shown.append(d.get("cmd"))
            w.output(prompt(d), e["ts"])
        elif kind == "exec.end":
            if d.get("cmd") in shown:
                shown.remove(d.get("cmd"))
            else:  # an end with no start on record: the command is typed when it must have begun
                w.output(prompt(d), max(w._last, e["ts"] - (d.get("duration") or 0)))
            if d.get("observed") == "wall":
                body = ""
            elif withhold:
                body = f"{dim}[output withheld: private room]{off}\n"
            else:
                out, err = d.get("stdout") or "", d.get("stderr") or ""
                body = out + (("" if not out or out.endswith("\n") else "\n") + err if err else "")
                if len(body) > output_limit:
                    cut = len(body) - output_limit
                    body = body[: output_limit // 2] + f"\n{dim}[{cut} characters not shown]{off}\n" + body[-output_limit // 2:]
                if body and not body.endswith("\n"):
                    body += "\n"
            code = d.get("exit_code")
            tail = f"{red}[exit {code}]{off}\r\n" if code else ""
            if d.get("timed_out"):
                tail = f"{red}[timed out]{off}\r\n"
            if body or tail:
                w.output(_crlf(body) + tail, e["ts"])
        elif kind == "file.write":
            w.output(f"{dim}[wrote {d.get('path')}, {d.get('bytes')} bytes]{off}\r\n", e["ts"])
        elif kind == "file.read":
            w.output(f"{dim}[read {d.get('path')}]{off}\r\n", e["ts"])
    end = next((e["ts"] for e in events if e.get("kind") == "agent.end"), None)
    w.close(at=end)
    return json.loads(path.with_name(META).read_text())


def agent_launch_env(spec: list[str]) -> dict[str, str]:
    """--agent-env NAME (taken from this environment) or NAME=VALUE."""
    env = {}
    for item in spec or []:
        name, sep, value = item.partition("=")
        if not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*", name):
            raise ValueError(f"--agent-env: {name!r} is not a variable name")
        if not sep:
            if name not in os.environ:
                raise ValueError(f"--agent-env {name}: not set in this environment")
            value = os.environ[name]
        env[name] = value
    return env


def quote_template(template: str, prompt: str) -> str:
    return template.format(prompt_file=shlex.quote(PROMPT_PATH), prompt=shlex.quote(prompt),
                           workdir=shlex.quote("/workspace"), bin=shlex.quote(f"{KIT_MOUNT}/bin"))
