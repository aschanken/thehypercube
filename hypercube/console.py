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
PROMPT_PATH = "/hc/agent/prompt.txt"
PID_PATH = "/run/hc-agent.pid"
KIT_MOUNT = "/opt/agent"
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


def _unesc(s: str) -> str:
    return re.sub(r"\\([\\nt])", lambda m: {"\\": "\\", "n": "\n", "t": "\t"}[m.group(1)], s)


def parse_command_line(line: str) -> dict | None:
    """One line of the room's commands.log (see images/base/audit.sh)."""
    p = line.rstrip("\n").split("\t")
    try:
        if p[0] in ("S", "P") and len(p) >= 6:
            return {"rec": p[0], "at": float(p[1]), "pid": int(p[2]), "ppid": int(p[3]), "cwd": p[4],
                    "cmd": _unesc("\t".join(p[5:]))}
        if p[0] == "E" and len(p) >= 4:
            return {"rec": "E", "at": float(p[1]), "pid": int(p[2]), "exit": int(p[3])}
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

    def feed(self, line: str) -> None:
        r = parse_command_line(line)
        if r is None:
            return
        if r["rec"] in ("S", "P"):
            self.count += 1
            ev = self.trace.emit("agent", "exec.start", _at=r["at"], cmd=r["cmd"], cwd=r["cwd"], observed="wall")
            if r["rec"] == "S":
                self.open[r["pid"]] = {**r, "seq": ev["seq"]}
            else:
                self._end(r, None, 0.0)
            if self.on_command:
                self.on_command(self.count, ev)
        elif r["pid"] in self.open:
            s = self.open.pop(r["pid"])
            self._end(s, r["exit"], max(0.0, r["at"] - s["at"]))

    def _end(self, s: dict, exit_code: int | None, duration: float) -> None:
        ev = self.trace.emit("agent", "exec.end", _at=s["at"] + duration, cmd=s["cmd"], cwd=s["cwd"],
                             exit_code=exit_code, duration=round(duration, 3), timed_out=False, stdout="", stderr="",
                             stdout_bytes=None, stderr_bytes=None, stdout_dropped=0, stderr_dropped=0, observed="wall")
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

    def __init__(self, container: str, log: CommandLog):
        self.log = log
        self.proc = subprocess.Popen(
            ["docker", "exec", "-e", "HC_AUDIT_OFF=1", container, "tail", "-n", "+1", "-F", "-s", "0.2",
             "/var/log/hc/commands.log"], stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)
        self._t = threading.Thread(target=self._pump, daemon=True)
        self._t.start()

    def _pump(self) -> None:
        for raw in iter(self.proc.stdout.readline, b""):
            self.log.feed(raw.decode("utf-8", "replace"))

    def stop(self, settle: float = 0.6) -> None:
        time.sleep(settle)  # let the last records through
        self.proc.terminate()
        try:
            self.proc.wait(timeout=5)
        except subprocess.TimeoutExpired:
            self.proc.kill()
        self._t.join(timeout=5)
        self.log.close()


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
