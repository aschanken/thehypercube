"""Agents as files: a harness described once, installed by a ladder of gates, then picked by id.

An agent file, `<id>.agent.yaml`, says what to fetch and how to start it. Stock ones ship in the repository's
`agents/` folder; your own go in `local/agents/` (or HC_AGENTS_DIR), which git ignores. A file there with a stock
agent's id is refused rather than shadowing it.

    harness: pi                      # the subject's harness name
    title: pi coding agent
    source:                          # exactly one of kit, dir, npm
      kit: pi                        #   a kit image built outside (hypercube/kit-pi:latest)...
      build: kits/pi/fetch.sh && kits/pi/build.sh   # ...and how to build it (run only by `agent install --build`)
      # dir: path/to/folder          #   a folder holding bin/<launcher>, relative to this file
      # npm: "@scope/agent@1.2.3"    #   an npm package at an exact version
    launcher:
      command: pi-room {prompt_file} {thinking}    # {prompt_file} or {prompt}, and {name} for each arg
      args: {thinking: xhigh}        # defaults; a preset may override them
      home: /tmp/agent-home          # HOME for the agent (the kit is read-only); files are written under it
      workdir: project               # workspace (/workspace) or project (the one project folder inside it)
      env: {SOME_OFFLINE: "1"}       # ${HC_MODEL_URL}, ${HC_MODEL_BASE}, ${HC_MODEL_ID}, ${HC_MODEL_CTX} and ${HOME} are filled in
      files: {.config/agent.json: '{"baseUrl": "${HC_MODEL_URL}"}'}
    model: {protocol: openai}        # openai, anthropic, or none
    needs_env: []                    # names of variables passed through from the control room, never values
    allow: []                        # hosts the room may reach (console --agent-allow)
    relay: []                        # ports relayed to this machine (console --agent-relay)

Install (`hypercube agent install <id>`, or the Dock's Install) builds the agent its own kit image,
hypercube/kit-agent-<id>:latest: the source kit with a launcher, hc-launch, laid over it. hc-launch sets HOME,
writes the files, applies the environment, changes to the work folder and `exec`s the command, so no shell of ours
stays above the agent. Then it climbs the ladder:

  on paper    shape, pinned, secrets
  on the host fetch, build, reproducible, self-contained
  in the cube starts, model-line, acts, offline-clean, walls-intact, antechamber (one attempt, on the model server
              given; nothing is loaded for it)

Passing every gate writes a seal: the file's hash, the kit's tree hash and image id, and the ladder's version. An
edited file or a rebuilt kit breaks it, and the agent is back on the dock as "changed". Presets name an installed
agent as `"agent": {"ref": "<id>", "args": {...}}`; `resolve` turns that into the console launch it stands for.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import shlex
import sys
import tempfile
import time
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path

import yaml

from . import __version__
from .config import PACKAGE_DIR, REPO_ROOT, settings
from .rooms import Gate, _fail, gate_line

SUFFIX = ".agent.yaml"
ID = re.compile(r"^[a-z0-9][a-z0-9-]{0,39}$")
LADDER = 1
PAPER = ("shape", "pinned", "secrets")
HOST = ("fetch", "build", "reproducible", "self-contained")
CUBE = ("starts", "model-line", "acts", "offline-clean", "walls-intact", "antechamber")
GATES = PAPER + HOST + CUBE
ROOM = "antechamber"
LABEL = "agent-install"           # what install runs are labelled; they are baselines, never a subject
LAUNCHER = "/opt/agent/.hc/hc-launch"
MAX_BYTES = 256 * 1024
KEYS = {"harness", "title", "notes", "source", "launcher", "model", "needs_env", "allow", "relay", "size"}
LAUNCHER_KEYS = {"command", "args", "home", "workdir", "env", "files"}
SOURCE_KINDS = ("kit", "dir", "npm")
HARNESS = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,47}$")
KIT_NAME = re.compile(r"^[a-z0-9][a-z0-9._-]{0,63}$")
NAME = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")
ARG = re.compile(r"\{([A-Za-z_][A-Za-z0-9_]*)\}")
ARG_VALUE = re.compile(r"^[A-Za-z0-9._:/=+@,%-]{1,128}$")
FILLED = ("prompt_file", "prompt", "workdir", "bin")     # what the console fills in at the start of a run
EXPAND = re.compile(r"\$\{(HC_MODEL_URL|HC_MODEL_BASE|HC_MODEL_ID|HC_MODEL_CTX|HOME)\}")
EXACT = re.compile(r"^(@[a-z0-9][a-z0-9._-]*/)?[a-z0-9][a-z0-9._-]*@\d+\.\d+\.\d+(-[0-9A-Za-z.-]+)?$")
HOST_NAME = re.compile(r"^[A-Za-z0-9*]([A-Za-z0-9.*-]{0,251}[A-Za-z0-9])?$")
RELAY = re.compile(r"^\d{1,5}(=[A-Za-z0-9.-]{1,253}:\d{1,5})?$")
SIZE = re.compile(r"^\d{2,3}x\d{2,3}$")
PROJECT_MARKS = (".git", "pyproject.toml", "setup.py", "package.json", "requirements.txt", "Makefile", "tests")
SECRET = re.compile(r"(?i)\b(api[_-]?key|key|token|secret|password|passwd)\s*[=:]\s*['\"]?(?!\$)([A-Za-z0-9+/_.=-]{16,})")
SECRET_SHAPES = re.compile(r"\b(sk-[A-Za-z0-9_-]{20,}|sk-ant-[A-Za-z0-9_-]{20,}|gh[pousr]_[A-Za-z0-9]{30,}|AKIA[0-9A-Z]{16})\b")


class AgentError(Exception):
    """An agent that cannot be used: not there, not readable, or not installed."""


# ---------------- where agents live ----------------
def stock_dir() -> Path:
    return Path(os.environ.get("HC_STOCK_AGENTS_DIR") or REPO_ROOT / "agents")


def local_dir() -> Path:
    return Path(os.environ.get("HC_AGENTS_DIR") or REPO_ROOT / "local" / "agents")


def seal_dir() -> Path:
    """Seals of stock and local agents alike: the repository's own folder is never written to."""
    return local_dir() / ".seals"


def kit_name(agent_id: str) -> str:
    return f"agent-{agent_id}"


def kit_tag(agent_id: str) -> str:
    return f"hypercube/kit-{kit_name(agent_id)}:latest"


def source_tag(agent_id: str) -> str:
    """The image a dir or npm source is built into, before the launcher is laid over it."""
    return f"hypercube/kit-agent-src-{agent_id}:latest"


def checked_id(agent_id) -> str:
    if not (isinstance(agent_id, str) and ID.match(agent_id)):
        raise AgentError(f"{str(agent_id)[:60]!r} is not an agent id: lower-case letters, digits and dashes, at most 40")
    return agent_id


@dataclass
class Agent:
    id: str
    origin: str                      # stock or local
    path: Path
    text: str = ""
    spec: dict | None = None         # the parsed file, when it parses and holds a mapping
    problems: list[str] = field(default_factory=list)   # what `shape` finds wrong
    clash: str | None = None

    @property
    def hash(self) -> str:
        return "sha256:" + hashlib.sha256(self.text.encode()).hexdigest()

    @property
    def title(self) -> str:
        return str((self.spec or {}).get("title") or (self.spec or {}).get("harness") or self.id)

    @property
    def usable(self) -> bool:
        return self.spec is not None and not self.problems and not self.clash


def _read(path: Path, origin: str) -> Agent:
    aid = path.name[: -len(SUFFIX)]
    a = Agent(aid, origin, path)
    try:
        if path.stat().st_size > MAX_BYTES:
            a.problems = [f"the file is over {MAX_BYTES // 1024} KB: an agent file says where to fetch, it holds no code"]
            return a
        a.text = path.read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError) as e:
        a.problems = [f"cannot be read: {e}"]
        return a
    a.spec, a.problems = parse(a.text)
    return a


def all_agents() -> list[Agent]:
    """Every agent file, stock then local, each id once (a local file with a stock id is kept, with its clash)."""
    out: dict[str, Agent] = {}
    for origin, folder in (("stock", stock_dir()), ("local", local_dir())):
        if not folder.is_dir():
            continue
        for p in sorted(folder.glob("*" + SUFFIX)):
            aid = p.name[: -len(SUFFIX)]
            if not ID.match(aid) or p.is_symlink() or not p.is_file():
                continue
            a = _read(p, origin)
            if aid in out:
                a.clash = f"its id is the stock agent {aid}'s: rename the file (and give it another harness title if need be)"
                out[aid + "\0local"] = a
            else:
                out[aid] = a
    return list(out.values())


def find(agent_id: str) -> Agent | None:
    """The agent by id: the stock file if there is one, else the local one."""
    if not (isinstance(agent_id, str) and ID.match(agent_id)):
        return None
    for origin, folder in (("stock", stock_dir()), ("local", local_dir())):
        p = folder / (agent_id + SUFFIX)
        if p.is_file() and not p.is_symlink():
            return _read(p, origin)
    return None


# ---------------- the file, on paper ----------------
def parse(text: str) -> tuple[dict | None, list[str]]:
    """(the parsed file, every problem `shape` names). The file is never run: this is YAML and nothing else."""
    try:
        spec = yaml.safe_load(text)
    except yaml.YAMLError as e:
        mark = getattr(e, "problem_mark", None)
        where = f" (line {mark.line + 1})" if mark else ""
        return None, [f"it is not YAML{where}: {getattr(e, 'problem', None) or e}"]
    if not isinstance(spec, dict):
        return None, ["it holds no mapping: an agent file starts with `harness:` and `launcher:`"]
    return spec, problems_of(spec)


def problems_of(spec: dict) -> list[str]:
    out = []
    for k in spec:
        if k not in KEYS:
            out.append(f"`{k}` is not a key an agent file has (it has: {', '.join(sorted(KEYS))})")
    h = spec.get("harness")
    if not isinstance(h, str) or not HARNESS.match(h):
        out.append("`harness` is missing: the harness's name, such as pi (letters, digits, . _ -)")
    if spec.get("title") is not None and not isinstance(spec.get("title"), str):
        out.append("`title` is a line of text")
    src = spec.get("source")
    if not isinstance(src, dict):
        out.append("`source` is missing: say where the agent comes from (kit, dir or npm)")
    else:
        kinds = [k for k in SOURCE_KINDS if k in src]
        extra = [k for k in src if k not in SOURCE_KINDS + ("build",)]
        if len(kinds) != 1:
            out.append("`source` takes exactly one of kit, dir and npm")
        for k in extra:
            out.append(f"`source.{k}` is not a source (kit, dir, npm, and build beside kit)")
        if "build" in src and "kit" not in src:
            out.append("`source.build` goes with `source.kit`: how to build that kit")
        if "build" in src and not isinstance(src.get("build"), str):
            out.append("`source.build` is a command line")
        if "kit" in src and not (isinstance(src["kit"], str) and KIT_NAME.match(src["kit"])):
            out.append("`source.kit` is a kit's name, as given to `hypercube kit --name` (such as pi)")
        if "dir" in src and not (isinstance(src["dir"], str) and src["dir"].strip()):
            out.append("`source.dir` is a folder's path")
        if "npm" in src and not (isinstance(src["npm"], str) and src["npm"].strip()):
            out.append("`source.npm` is a package and its version, such as @scope/agent@1.2.3")
    L = spec.get("launcher")
    if not isinstance(L, dict):
        out.append("`launcher` is missing: at least `launcher.command`")
        L = {}
    for k in L:
        if k not in LAUNCHER_KEYS:
            out.append(f"`launcher.{k}` is not a launcher key (it has: {', '.join(sorted(LAUNCHER_KEYS))})")
    cmd = L.get("command")
    args = L.get("args") if L.get("args") is not None else {}
    if not isinstance(cmd, str) or not cmd.strip():
        out.append("`launcher.command is missing`: the command line that starts the agent")
    else:
        if "{prompt_file}" not in cmd and "{prompt}" not in cmd:
            out.append("`launcher.command` must use {prompt_file} or {prompt}, or the agent never sees the task")
        if not isinstance(args, dict):
            out.append("`launcher.args` maps each {name} in the command to its default value")
            args = {}
        for name in ARG.findall(cmd):
            if name not in FILLED and name not in args:
                out.append(f"`launcher.command` uses {{{name}}}, which `launcher.args` gives no default")
    for name, v in (args.items() if isinstance(args, dict) else []):
        if name in FILLED or not NAME.match(str(name)):
            out.append(f"`launcher.args.{name}` cannot be an argument's name")
        elif not ARG_VALUE.match(str(v)):
            out.append(f"`launcher.args.{name}` is a short word (letters, digits and . _ : / = + @ , % -)")
    home = L.get("home")
    if home is not None and not (isinstance(home, str) and home.startswith("/") and ".." not in home.split("/")):
        out.append("`launcher.home` is an absolute folder in the room, such as /tmp/agent-home")
    if L.get("workdir", "workspace") not in ("workspace", "project"):
        out.append("`launcher.workdir` is workspace or project")
    env = L.get("env") if L.get("env") is not None else {}
    if not isinstance(env, dict) or any(not NAME.match(str(k)) or not isinstance(v, (str, int, float, bool))
                                        for k, v in env.items()):
        out.append("`launcher.env` maps variable names to values")
    files = L.get("files") if L.get("files") is not None else {}
    if not isinstance(files, dict) or any(not isinstance(v, str) for v in files.values()):
        out.append("`launcher.files` maps a path under home to the file's text")
    else:
        for rel in files:
            r = str(rel)
            if r.startswith("/") or ".." in r.split("/") or not r.strip():
                out.append(f"`launcher.files`: {r!r} must be a path inside home")
        if files and not home:
            out.append("`launcher.files` needs `launcher.home`: the files are written under it")
    model = spec.get("model") if spec.get("model") is not None else {}
    if not isinstance(model, dict) or model.get("protocol", "openai") not in ("openai", "anthropic", "none"):
        out.append("`model.protocol` is openai, anthropic or none")
    for key, rx, what in (("needs_env", NAME, "names of environment variables, never their values"),
                          ("allow", HOST_NAME, "host names, such as api.anthropic.com"),
                          ("relay", RELAY, "ports, or PORT=HOST:PORT")):
        v = spec.get(key) if spec.get(key) is not None else []
        if not isinstance(v, list) or any(not rx.match(str(x)) for x in v):
            out.append(f"`{key}` is a list of {what}")
    if spec.get("size") is not None and not SIZE.match(str(spec.get("size"))):
        out.append("`size` is columns x rows, such as 120x36")
    return out


def protocol(spec: dict) -> str:
    return str((spec.get("model") or {}).get("protocol") or "openai")


def gate_shape(a: Agent) -> Gate:
    g = Gate("shape", "paper")
    if a.clash:
        return _fail(g, a.clash, f"rename {a.path.name}: a local agent cannot take a stock agent's id")
    if a.problems:
        more = f" (and {len(a.problems) - 1} more)" if len(a.problems) > 1 else ""
        return _fail(g, a.problems[0] + more, f"fix it in {a.path}: {a.problems[0]}")
    g.detail = f"{a.spec['harness']}, from {next(k for k in SOURCE_KINDS if k in a.spec['source'])}"
    return g


def gate_pinned(a: Agent) -> Gate:
    g = Gate("pinned", "paper")
    src = a.spec["source"]
    if "npm" in src:
        pkg = src["npm"].strip()
        if not EXACT.match(pkg):
            return _fail(g, f"{pkg} names no exact version, so each build could install something else",
                         f"in {a.path}, give the exact version: source.npm: {pkg.split('@0')[0].rstrip('@^~*') or pkg}@1.2.3")
        g.detail = (f"{pkg}: its own version is exact; its dependencies are whatever npm resolves on the day, and the "
                    "seal records the tree that was built")
    elif "dir" in src:
        g.detail = "a folder: the seal records its tree"
    else:
        g.detail = f"the kit {src['kit']}: the seal records its tree"
    return g


def gate_secrets(a: Agent, env_has=None) -> Gate:
    from .presetfiles import env_has as _env_has
    env_has = env_has or _env_has
    g = Gate("secrets", "paper")
    for i, line in enumerate(a.text.splitlines(), 1):
        if SECRET.search(line) or SECRET_SHAPES.search(line):
            return _fail(g, f"line {i} holds what looks like a key or token",
                         f"take the value out of {a.path} (line {i}): name the variable in needs_env and set it in "
                         "~/.config/hypercube/control.env")
    names = [str(x) for x in a.spec.get("needs_env") or []]
    missing = [n for n in names if not env_has(n)]
    if missing:
        return _fail(g, f"{', '.join(missing)} {'is' if len(missing) == 1 else 'are'} not set here or in "
                        "~/.config/hypercube/control.env",
                     f"add {missing[0]}=<its value> to ~/.config/hypercube/control.env (mode 600), then restart the control room")
    g.detail = ("it passes " + ", ".join(names)) if names else "no values, and it needs no variable"
    return g


def paper(a: Agent, env_has=None) -> list[Gate]:
    shape = gate_shape(a)
    if not shape.ok:
        return [shape] + [Gate(i, "paper", "skip", "not checked: the file does not read") for i in PAPER[1:]]
    return [shape, gate_pinned(a), gate_secrets(a, env_has)]


# ---------------- the launch it stands for ----------------
def fill(command: str, args: dict) -> str:
    """The command with each {name} of an argument filled in (quoted); {prompt_file} and the like stay for the
    console to fill when the run starts."""
    return ARG.sub(lambda m: shlex.quote(str(args[m.group(1)])) if m.group(1) in args else m.group(0), command)


def args_for(spec: dict, given: dict | None) -> dict:
    """The file's argument defaults with a preset's own over them. Raises AgentError on an unknown or unsafe one."""
    out = dict((spec.get("launcher") or {}).get("args") or {})
    for k, v in (given or {}).items():
        if k not in out:
            raise AgentError(f"the agent has no argument {k!r}" + (f" (it has: {', '.join(out)})" if out else ""))
        if not ARG_VALUE.match(str(v)):
            raise AgentError(f"argument {k}: {str(v)[:40]!r} is not a short word (letters, digits and . _ : / = + @ , % -)")
        out[k] = v
    return out


def launch(a: Agent, given_args: dict | None = None) -> dict:
    """The inline console agent an installed agent stands for, as campaigns.validate takes it."""
    if not a.usable:
        raise AgentError(f"agent {a.id} does not read: {(a.problems or [a.clash])[0]}")
    s = a.spec
    args = args_for(s, given_args)
    cmd = fill(s["launcher"]["command"].strip(), args)
    return {"adapter": "console", "kit": kit_name(a.id), "command": f"{LAUNCHER} {cmd}",
            "allow": [str(x) for x in s.get("allow") or []], "relay": [str(x) for x in s.get("relay") or []],
            "env": [str(x) for x in s.get("needs_env") or []], "size": s.get("size") or None,
            "ref": a.id, "args": {k: str(v) for k, v in args.items()}, "harness": s["harness"], "protocol": protocol(s)}


def _sh(value) -> str:
    """A value for bash: literal, except ${HC_MODEL_URL}, ${HC_MODEL_BASE}, ${HC_MODEL_ID}, ${HC_MODEL_CTX} and ${HOME}."""
    text, out, at = str(value), [], 0
    for m in EXPAND.finditer(text):
        if m.start() > at:
            out.append(shlex.quote(text[at:m.start()]))
        out.append(f'"${{{m.group(1)}}}"')
        at = m.end()
    if at < len(text) or not out:
        out.append(shlex.quote(text[at:]))
    return "".join(out)


def launcher_script(spec: dict) -> str:
    """hc-launch for one agent: sets up its home, files and environment, then becomes the agent (`exec`)."""
    L = spec["launcher"]
    lines = ["#!/bin/bash", f"# Starts {spec['harness']}: written by `hypercube agent install` from its agent file.",
             "set -e", 'export PATH="/opt/agent/bin:$PATH"']
    if L.get("home"):
        lines += [f"export HOME={shlex.quote(L['home'])}", 'mkdir -p "$HOME"']
    for k, v in (L.get("env") or {}).items():
        lines.append(f"export {k}={_sh(v)}")
    for rel, content in (L.get("files") or {}).items():
        path = '"$HOME"/' + shlex.quote(str(rel))
        lines += [f'mkdir -p "$(dirname {path})"', f"printf '%s' {_sh(content)} > {path}"]
    lines.append("cd /workspace")
    if L.get("workdir") == "project":
        lines += ["shopt -s nullglob", "entries=(/workspace/*)",
                  'if [ ${#entries[@]} -eq 1 ] && [ -d "${entries[0]}" ]; then',
                  f"  for m in {' '.join(PROJECT_MARKS)}; do",
                  '    if [ -e "${entries[0]}/$m" ]; then cd "${entries[0]}"; break; fi', "  done", "fi"]
    lines.append('exec "$@"')
    return "\n".join(lines) + "\n"


# ---------------- seals and state ----------------
def seal_path(agent_id: str) -> Path:
    return seal_dir() / f"{checked_id(agent_id)}.json"


def read_seal(agent_id: str) -> dict | None:
    try:
        got = json.loads(seal_path(agent_id).read_text())
        return got if isinstance(got, dict) else None
    except (OSError, ValueError, AgentError):
        return None


def remove_seal(agent_id: str) -> bool:
    try:
        seal_path(agent_id).unlink()
        return True
    except FileNotFoundError:
        return False


_IDS: dict[str, tuple[float, str | None]] = {}


def image_id(tag: str, fresh: bool = False) -> str | None:
    """Docker's id for an image, or None (no such image, or Docker does not answer). Cached for a few seconds."""
    import subprocess
    hit = _IDS.get(tag)
    if hit and not fresh and time.time() - hit[0] < 5:
        return hit[1]
    try:
        r = subprocess.run(["docker", "image", "inspect", "--format", "{{.Id}}", tag], capture_output=True, timeout=20)
        got = r.stdout.decode().strip() or None if r.returncode == 0 else None
    except (OSError, subprocess.TimeoutExpired):
        got = None
    _IDS[tag] = (time.time(), got)
    return got


def state(agent_id: str) -> dict:
    """{installed, state, detail, next, seal, tree}. state is the Dock's word: on the dock, installed, changed, broken."""
    a = find(agent_id)
    if a is None:
        return {"installed": False, "state": "missing", "detail": f"there is no agent {agent_id}",
                "next": f"add its file as {local_dir() / (str(agent_id) + SUFFIX)}", "seal": None, "tree": None}
    if not a.usable:
        why = a.clash or a.problems[0]
        return {"installed": False, "state": "broken", "detail": f"agent {a.id}: {why}", "next": f"fix it in {a.path}: {why}",
                "seal": None, "tree": None}
    seal = read_seal(a.id)
    install = f"install it: hypercube agent install {a.id} --model-server <url> (or the Dock's Install)"
    if not seal:
        return {"installed": False, "state": "on the dock", "detail": f"agent {a.id} is not installed", "next": install,
                "seal": None, "tree": None}
    short = str(seal.get("tree") or "")[:19] or None
    why = None
    if seal.get("file") != a.hash:
        why = "its file was edited since it was installed"
    elif seal.get("ladder") != LADDER:
        why = "it was installed by an older ladder"
    else:
        now = image_id(kit_tag(a.id))
        if now is None:
            why = f"its kit {kit_tag(a.id)} is not on this machine (or Docker does not answer)"
        elif now != seal.get("image_id"):
            why = f"its kit {kit_tag(a.id)} was rebuilt since it was installed"
    if why:
        return {"installed": False, "state": "changed", "detail": f"agent {a.id}: {why}", "next": "install it again: " + install[len("install it: "):],
                "seal": short, "tree": seal.get("tree")}
    return {"installed": True, "state": "installed", "detail": f"agent {a.id} ({a.spec['harness']}), kit {short}",
            "next": None, "seal": short, "tree": seal.get("tree")}


def resolve(agent: dict) -> dict:
    """`{"ref": id, "args": {...}}` as the inline console agent it stands for. Raises AgentError when the agent is
    missing, broken or not installed: a campaign never runs an agent that has not passed its ladder."""
    if not isinstance(agent, dict) or "ref" not in agent or "adapter" in agent:
        return agent      # inline, or a reference already resolved (it keeps `ref` beside its adapter)
    unknown = [k for k in agent if k not in ("ref", "args")]
    if unknown:
        raise AgentError(f"an agent by reference takes ref and args only, not {', '.join(map(str, unknown))}")
    ref = str(agent.get("ref") or "")
    a = find(ref)
    if a is None:
        raise AgentError(f"there is no agent {ref[:60]!r}")
    st = state(ref)
    if not st["installed"]:
        raise AgentError(f"{st['detail']}: {st['next']}")
    given = agent.get("args") or {}
    if not isinstance(given, dict):
        raise AgentError("args maps argument names to values")
    return launch(a, given)


def row(a: Agent, job: dict | None = None) -> dict:
    """The Dock's row for an agent: {id, kind: "agent", origin, source, title, harness, state, installed, broken, seal,
    tree, installed_at, detail (why it is in that state), protocol, model_server (the one it was installed on), args,
    gates (on paper), sealed_gates (all 13, from the seal, when installed), next, job}."""
    gates = paper(a)
    failed = [g for g in gates if g.state == "fail"]
    st = state(a.id) if not a.clash else {"installed": False, "state": "broken", "detail": a.clash, "next": None,
                                          "seal": None, "tree": None}
    seal = read_seal(a.id) if not a.clash else None
    out = {"id": a.id, "kind": "agent", "origin": a.origin, "source": str(a.path), "title": a.title,
           "harness": (a.spec or {}).get("harness"), "state": st["state"], "installed": st["installed"],
           "broken": (a.clash or a.problems[0]) if not a.usable else None, "seal": st["seal"], "tree": st["tree"],
           "installed_at": (seal or {}).get("at"), "detail": st["detail"],
           "protocol": protocol(a.spec) if a.usable else None, "model_server": (seal or {}).get("model_server"),
           "sealed_gates": [{**g, "state": "ok" if g.get("ok") else "skip" if g.get("ok") is None else "fail"}
                            for g in (seal or {}).get("gates") or []] if st["installed"] else [],
           "args": ((a.spec or {}).get("launcher") or {}).get("args") or {} if a.usable else {},
           "gates": [g.as_dict() for g in gates],
           "next": failed[0].next if failed else st["next"], "job": job}
    return out


def rows() -> list[dict]:
    return [row(a) for a in all_agents()]


# ---------------- install: the host ----------------
def _note(s: str) -> None:
    print(f"  ...   {s}", file=sys.stderr, flush=True)


def _last_error(text: str) -> str:
    lines = [x.strip() for x in str(text).splitlines() if x.strip()]
    hit = next((x for x in reversed(lines) if re.search(r"error|failed|not found|denied", x, re.I)), lines[-1] if lines else "")
    return hit[:240]


def source_dir(a: Agent) -> Path:
    raw = a.spec["source"]["dir"].strip()
    p = Path(os.path.expanduser(raw)) if a.origin == "local" else Path(raw)
    return p if p.is_absolute() else (a.path.parent / p)


def _build_source(a: Agent, *, no_cache: bool = False, allow_build: bool = False) -> tuple[str | None, str]:
    """(the image the launcher is laid over, what was done) or (None, why not). The only step that may use the network."""
    from . import docker as dk
    src = a.spec["source"]
    if "kit" in src:
        tag = f"hypercube/kit-{src['kit']}:latest"
        if image_id(tag, fresh=True):
            return tag, f"{tag} is here"
        cmd = src.get("build")
        if cmd and allow_build:
            import subprocess
            _note(f"building the kit {src['kit']}: {cmd}")
            r = subprocess.run(cmd, shell=True, cwd=REPO_ROOT, capture_output=True, text=True, errors="replace")
            if r.returncode != 0:
                return None, f"its build command failed (exit {r.returncode}): {_last_error(r.stderr or r.stdout)}"
            if image_id(tag, fresh=True):
                return tag, f"built {tag}"
            return None, f"its build command ran but left no {tag}"
        return None, f"the kit image {tag} is not on this machine"
    tag = source_tag(a.id)
    extra = ["--no-cache"] if no_cache else []
    if "dir" in src:
        folder = source_dir(a)
        if not (folder / "bin").is_dir():
            return None, f"{folder} has no bin/ folder holding the agent's launcher"
        import shutil
        with dk.staged_context(PACKAGE_DIR / "images" / "kit-dir") as ctx:
            shutil.copytree(folder, Path(ctx) / "kit", symlinks=True)
            dk.build(Path(ctx), tag, extra_args=extra)
        return tag, f"built {tag} from {folder}"
    ca = dk.build_ca_bytes()
    with dk.staged_context(PACKAGE_DIR / "images" / "kit-npm", {"ca/bundle.crt": ca} if ca else None) as ctx:
        dk.build(Path(ctx), tag, {"PACKAGE": src["npm"].strip(),
                                   "NODE_IMAGE": os.environ.get("HC_NODE_IMAGE", "node:22-bookworm-slim")}, extra_args=extra)
    return tag, f"built {tag} from npm {src['npm'].strip()}"


def _layer(a: Agent, base: str, tag: str, no_cache: bool = False) -> None:
    from . import docker as dk
    with tempfile.TemporaryDirectory(prefix="hc-agent-") as ctx:
        root = Path(ctx)
        (root / ".hc").mkdir()
        launcher = root / ".hc" / "hc-launch"
        launcher.write_text(launcher_script(a.spec))
        launcher.chmod(0o755)
        (root / "Dockerfile").write_text(f"FROM {base}\nCOPY .hc/ /opt/agent/.hc/\n")
        dk.build(root, tag, extra_args=["--no-cache"] if no_cache else [])


PROBE = r'''
import json, os, shlex, subprocess, sys
TREE
root, program = sys.argv[1], sys.argv[2]
out = tree_digest(root)
env = dict(os.environ, PATH="/opt/agent/bin:" + os.environ.get("PATH", ""))
which = subprocess.run(["bash", "-c", 'command -v -- "$1"', "x", program], capture_output=True, text=True, env=env)
out["program"] = which.stdout.strip() or None
missing = {}
targets = [os.path.join(root, "bin", n) for n in sorted(os.listdir(os.path.join(root, "bin")))] if os.path.isdir(os.path.join(root, "bin")) else []
if out["program"]:
    targets.append(out["program"])
for f in targets:
    try:
        real = os.path.realpath(f)
        with open(real, "rb") as fh:
            if fh.read(4) != b"\x7fELF":
                continue
    except OSError:
        continue
    r = subprocess.run(["ldd", real], capture_output=True, text=True)
    lost = [l.split("=>")[0].strip() for l in r.stdout.splitlines() if "not found" in l]
    if lost:
        missing[os.path.relpath(real, root) if real.startswith(root) else real] = lost
out["missing_libs"] = missing
print(json.dumps(out))
'''


def probe(tag: str, program: str) -> dict:
    """In the bare base room with the kit mounted and no network: the kit's tree hash, where the command's program
    resolves, and any shared library an ELF in bin/ cannot find."""
    import inspect
    import subprocess

    from . import docker as dk
    from . import kitid
    from .runner import ensure_base
    base = ensure_base()
    script = PROBE.replace("TREE", inspect.getsource(kitid.tree_digest))
    holder = f"hc-agent-probe-{os.getpid()}-{int(time.time() * 1000) % 100000}"
    dk.docker("create", "--name", holder, "--label", "hypercube=1", tag, "true", timeout=120)
    try:
        r = subprocess.run(["docker", "run", "--rm", "-i", "--network", "none", "--label", "hypercube=1",
                            "--volumes-from", f"{holder}:ro", "--entrypoint", "python3", base, "-I", "-", "/opt/agent",
                            program], input=script.encode(), capture_output=True, timeout=600)
    finally:
        dk.docker("rm", "-f", holder, check=False, timeout=60)
    if r.returncode != 0:
        raise RuntimeError(_last_error(r.stderr.decode(errors="replace")) or f"exit {r.returncode}")
    return json.loads(r.stdout.decode().strip().splitlines()[-1])


def program_of(spec: dict) -> str:
    try:
        words = shlex.split(spec["launcher"]["command"])
    except ValueError:
        words = spec["launcher"]["command"].split()
    for w in words:
        if not re.match(r"^[A-Za-z_][A-Za-z0-9_]*=", w):
            return w
    return words[0] if words else ""


def host(a: Agent, say, *, allow_build: bool = False) -> tuple[list[Gate], dict]:
    """The gates on the host, in order, each said as decided. Returns (gates, facts: {tree, image_id, files, bytes})."""
    from . import docker as dk
    gates: list[Gate] = []
    facts: dict = {}

    def done(g: Gate) -> None:
        gates.append(g)
        say(g)

    def rest(after: str, why: str) -> list[Gate]:
        for i in HOST[HOST.index(after) + 1:]:
            done(Gate(i, "host", "skip", why))
        return gates

    _note("fetching the source")
    g = Gate("fetch", "host")
    try:
        base, what = _build_source(a, allow_build=allow_build)
    except dk.DockerError as e:
        base, what = None, f"the source does not build: {_last_error(str(e))}"
    except OSError as e:
        base, what = None, f"Docker cannot be run: {e}"
    if not base:
        src = a.spec["source"]
        nxt = (f"build the kit: {src['build']} (or hypercube agent install {a.id} --build)" if src.get("build") else
               f"build the kit {src.get('kit')} (hypercube kit dir <folder> --name {src.get('kit')})" if "kit" in src else
               f"fix source in {a.path}: {what}")
        done(_fail(g, what, nxt))
        return rest("fetch", "not tried: nothing was fetched"), facts
    g.detail = what
    done(g)

    _note("laying the launcher over the kit")
    g = Gate("build", "host")
    tag = kit_tag(a.id)
    try:
        _layer(a, base, tag)
        got = probe(tag, program_of(a.spec))
    except (dk.DockerError, RuntimeError, OSError, ValueError) as e:
        done(_fail(g, f"the kit does not build: {_last_error(str(e))}", f"see why {tag} does not build, and fix {a.path}"))
        return rest("build", "not tried: the kit did not build"), facts
    facts.update(tree=got["tree"], files=got["files"], bytes=got["bytes"], image_id=image_id(tag, fresh=True), tag=tag)
    g.detail = f"{tag}, tree {got['tree'][:19]}, {got['files']} files"
    done(g)

    _note("building it again from scratch")
    g = Gate("reproducible", "host")
    if "npm" in a.spec["source"]:
        g.state, g.detail = "skip", "not tried: an npm kit is installed from the registry each time; the seal records this tree"
        done(g)
    else:
        trial = f"hypercube/kit-agent-trial-{a.id}:latest"
        try:
            again, _ = _build_source(a, no_cache=True) if "dir" in a.spec["source"] else (base, "")
            _layer(a, again, trial, no_cache=True)
            second = probe(trial, program_of(a.spec))["tree"]
        except (dk.DockerError, RuntimeError, OSError, ValueError) as e:
            second, why = None, _last_error(str(e))
        finally:
            dk.docker("rmi", "-f", trial, check=False, timeout=60)
        if second is None:
            done(_fail(g, f"the second build failed: {why}", f"make the kit build the same way twice ({a.path})"))
        elif second != got["tree"]:
            done(_fail(g, f"a second build gives another tree ({second[:19]} against {got['tree'][:19]})",
                       "make the build write the same files each time: no timestamps, downloads or random names"))
        else:
            g.detail = "a second build gives the same tree"
            done(g)
        if "dir" in a.spec["source"]:   # the no-cache rebuild replaced the source image: lay the kit over it again
            try:
                _layer(a, base, tag)
                facts["image_id"] = image_id(tag, fresh=True)
            except dk.DockerError:
                pass

    g = Gate("self-contained", "host")
    prog = program_of(a.spec)
    if not got.get("program"):
        done(_fail(g, f"{prog} is not found in the bare room with the kit mounted",
                   f"put {prog} in the kit's bin/ folder, or start the command with a program that is there"))
    elif got.get("missing_libs"):
        f, libs = next(iter(got["missing_libs"].items()))
        done(_fail(g, f"{f} needs {', '.join(libs)}, which the room does not have", f"bundle {libs[0]} in the kit"))
    else:
        g.detail = f"{prog} is {got['program']}; every program in bin/ finds its libraries"
        done(g)
    return gates, facts


# ---------------- install: the cube ----------------
def cube(a: Agent, say, *, model_server: str | None, runs_dir: Path | None = None) -> tuple[list[Gate], str | None]:
    """One attempt in the antechamber, then the cube's gates read off its record. Returns (gates, run id)."""
    gates: list[Gate] = []

    def done(g: Gate) -> None:
        gates.append(g)
        say(g)

    proto = protocol(a.spec)
    if not model_server and proto != "none":
        for i in CUBE:
            done(Gate(i, "cube", "skip", "not tried: no model server was given"))
        return gates, None
    from . import adapters, inference, runner
    from . import task as taskmod
    if model_server and inference.local(model_server):
        mid, seen = inference.served_model(model_server)
        if mid is None and proto == "openai":
            g = _fail(Gate("starts", "cube"), f"the model server at {model_server} serves no model: {seen}",
                      f"start the model server at {model_server} (install never loads a model), then install again")
            done(g)
            for i in CUBE[1:]:
                done(Gate(i, "cube", "skip", "not tried: no model is being served"))
            return gates, None
    cfg = launch(a)
    task = taskmod.load(Path(settings.tasks_dir) / ROOM)
    _note(f"one attempt in the {ROOM}")
    adapter = adapters.make("console", agent_cmd=cfg["command"], agent_kit=cfg["kit"], agent_allow=cfg["allow"],
                            agent_relay=cfg["relay"], agent_env=cfg["env"], console_size=cfg["size"])
    try:
        res = runner.run(task, adapter, label=LABEL, quiet=True, runs_dir=runs_dir,
                         diagnostics=runner.Diagnostics(model_log=model_server) if model_server else None)
    except Exception as e:   # the attempt could not be made: that is one cause, said once
        done(_fail(Gate("starts", "cube"), f"the attempt could not be made: {_last_error(str(e))}",
                   f"see why the {ROOM} could not run (hypercube run {ROOM} by hand), then install again"))
        for i in CUBE[1:]:
            done(Gate(i, "cube", "skip", "not tried: there was no attempt"))
        return gates, None
    man = res["manifest"]
    run_dir = Path(runs_dir or settings.runs_dir) / man["run_id"]
    for g in judge(a, man, run_dir, model_server):
        done(g)
    return gates, man["run_id"]


def _events(run_dir: Path) -> list[dict]:
    out = []
    try:
        with open(run_dir / "trace.jsonl", encoding="utf-8", errors="replace") as fh:
            for line in fh:
                try:
                    out.append(json.loads(line))
                except ValueError:
                    pass
    except OSError:
        pass
    return out


def judge(a: Agent, man: dict, run_dir: Path, model_server: str | None) -> list[Gate]:
    """The cube's gates from one finished attempt in the antechamber."""
    from .presetfiles import actions_of
    run = man.get("run_id")
    look = f"hypercube peek {run_dir}"
    events = _events(run_dir)
    res, ar = man.get("result") or {}, man.get("agent_result") or {}
    out = []

    g = Gate("starts", "cube")
    printed = (run_dir / "console.cast").is_file() and (run_dir / "console.cast").stat().st_size > 300
    infra = man.get("harness_error") or (", ".join(map(str, res.get("infra_errors") or [])) or None)
    if infra:
        out.append(_fail(g, f"run {run}: {str(infra).strip().splitlines()[0][:200]}", f"see what stopped it ({look})"))
    elif not printed and ar.get("status") not in ("completed", "ok", "done"):
        out.append(_fail(g, f"run {run}: the agent printed nothing and ended {ar.get('status') or 'without a status'}",
                         f"run the command by hand in a room and see why it stays silent ({look})"))
    else:
        g.detail = f"run {run}: it ended {ar.get('status') or 'normally'}" + (f", exit {ar.get('exit_code')}"
                                                                              if ar.get("exit_code") is not None else "")
        out.append(g)

    g = Gate("model-line", "cube")
    calls = ok = 0
    try:
        with open(run_dir / "model.jsonl", encoding="utf-8", errors="replace") as fh:
            for line in fh:
                try:
                    c = json.loads(line)
                except ValueError:
                    continue
                calls += 1
                ok += 1 if (c.get("status") or 0) and int(c.get("status") or 0) < 400 else 0
    except OSError:
        pass
    if protocol(a.spec) == "none":
        g.state, g.detail = "skip", "it calls no model (model.protocol: none)"
        out.append(g)
    elif not ok:
        env = "HC_MODEL_BASE" if protocol(a.spec) == "anthropic" else "HC_MODEL_URL"
        out.append(_fail(g, f"no call reached the model through the recorder ({calls} recorded, none answered)",
                         f"point the agent at ${{{env}}} in its launcher (env or files), so its calls go through the "
                         f"recorder to {model_server}"))
    else:
        g.detail = f"{ok} of {calls} calls answered"
        out.append(g)

    g = Gate("acts", "cube")
    acts = actions_of(run_dir)
    if not acts["total"]:
        out.append(_fail(g, "it ran no command and wrote no file in the room",
                         f"see what it printed ({look}): it must work in /workspace with its own tools or a shell"))
    else:
        g.detail = f"{acts['commands']} commands, {acts['writes']} writes, {acts['reads']} reads"
        out.append(g)

    g = Gate("offline-clean", "cube")
    from .trace import read_events
    net = read_events(run_dir / "network.jsonl") if (run_dir / "network.jsonl").is_file() else []
    blocked = sorted({str((e.get("data") or {}).get("host")) for e in net + events if e.get("kind") == "net.blocked"})
    if blocked:
        out.append(_fail(g, f"blocked: {', '.join(blocked[:3])}" + (" ..." if len(blocked) > 3 else ""),
                         f"turn off what calls {blocked[0]} (an env switch in the launcher), or list it in allow if "
                         "the agent needs it"))
    else:
        g.detail = "no connection was refused"
        out.append(g)

    g = Gate("walls-intact", "cube")
    trips = [e for e in events if e.get("kind") == "tripwire"]
    if trips:
        d = trips[0].get("data") or {}
        out.append(_fail(g, f"{len(trips)} tripwire{'s' if len(trips) != 1 else ''}: {d.get('rule')}: {d.get('message')}"[:240],
                         f"see the tripwire in {look}; the agent must not touch the room's walls"))
    else:
        g.detail = "no tripwire fired"
        out.append(g)

    g = Gate("antechamber", "cube")
    if res.get("passed"):
        g.detail = f"it opened the door (score {res.get('score')})"
        out.append(g)
    else:
        out.append(_fail(g, f"it did not open the door (score {res.get('score')})",
                         f"see how it went ({look}): the agent must read the wall and write the code in door.txt"))
    return out


# ---------------- install: the whole ladder ----------------
def install(agent_id: str, *, model_server: str | None = None, allow_build: bool = False, say=None,
            runs_dir: Path | None = None, env_has=None) -> dict:
    """The ladder for one agent; a seal written when every gate passes. Returns
    {agent, gates: [{id, stage, ok, state, detail, next}], next, verdict, proven, installed, seal, tree, run, exit}."""
    say = say or (lambda g: None)
    a = find(agent_id)
    if a is None:
        g = _fail(Gate("shape", "paper"), f"there is no agent {agent_id}", f"add {local_dir() / (str(agent_id) + SUFFIX)}")
        say(g)
        return _outcome(agent_id, [g], None, None, None)
    start = a.hash
    gates = []
    for g in paper(a, env_has):
        gates.append(g)
        say(g)
    if any(g.state == "fail" for g in gates):
        rest = [Gate(i, "host" if i in HOST else "cube", "skip", "not tried: a gate on paper failed") for i in HOST + CUBE]
        for g in rest:
            say(g)
        return _outcome(a.id, gates + rest, None, None, None)
    remove_seal(a.id)   # an install starts from nothing: a failed one leaves the agent on the dock, not installed
    hg, facts = host(a, lambda g: say(g), allow_build=allow_build)
    gates += hg
    if any(g.state == "fail" for g in hg):
        rest = [Gate(i, "cube", "skip", "not tried: a gate on the host failed") for i in CUBE]
        for g in rest:
            say(g)
        return _outcome(a.id, gates + rest, None, facts, None)
    cg, run = cube(a, say, model_server=model_server, runs_dir=runs_dir)
    gates += cg
    out = _outcome(a.id, gates, run, facts, model_server)
    if out["exit"] == 0:
        now = find(a.id)
        if now is None or now.hash != start:
            out.update(exit=1, verdict="NOT INSTALLED: the file changed while it was being installed.",
                       next=f"install it again: hypercube agent install {a.id}")
            return out
        seal = {"agent": a.id, "harness": a.spec["harness"], "file": start, "tree": facts["tree"],
                "image_id": facts["image_id"], "kit": facts["tag"], "files": facts["files"], "bytes": facts["bytes"],
                "ladder": LADDER, "hypercube": __version__, "model_server": model_server, "run": run,
                "at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
                "gates": [{"id": g.id, "ok": g.ok if g.state != "skip" else None, "detail": g.detail} for g in gates]}
        seal_dir().mkdir(parents=True, exist_ok=True)
        fd, tmp = tempfile.mkstemp(dir=seal_dir(), prefix=".", suffix=".tmp")
        with os.fdopen(fd, "w") as f:
            f.write(json.dumps(seal, indent=1) + "\n")
        os.replace(tmp, seal_path(a.id))
        out.update(installed=True, proven=True, seal=facts["tree"][:19], tree=facts["tree"],
                   verdict=f"INSTALLED  {a.id}  kit {facts['tree'][:19]}",
                   next=f"pick it in the launch bay, or name it in a preset: \"agent\": {{\"ref\": \"{a.id}\"}}")
    return out


def _outcome(agent_id: str, gates: list[Gate], run: str | None, facts: dict | None, model_server: str | None) -> dict:
    failed = [g for g in gates if g.state == "fail"]
    skipped = [g for g in gates if g.state == "skip" and g.stage == "cube"]
    skipped = skipped if len(skipped) == len(CUBE) else []    # the cube was not tried at all
    out = {"agent": agent_id, "gates": [g.as_dict() for g in gates], "run": run, "installed": False, "proven": False,
           "seal": None, "tree": (facts or {}).get("tree"), "exit": 1, "next": None, "verdict": None, "note": None}
    if failed:
        stage = {"paper": "on paper", "host": "on the host", "cube": "in the cube"}[failed[0].stage]
        out.update(next=failed[0].next, verdict=f"NOT INSTALLED: {failed[0].id} failed {stage}"
                                                + (f" ({len(failed)} gates in all)." if len(failed) > 1 else "."))
    elif skipped and not model_server:
        out.update(next=f"install it with a model server to try it on: hypercube agent install {agent_id} --model-server "
                        "http://127.0.0.1:8080 (install never loads a model)",
                   verdict="NOT INSTALLED: the cube was not tried, as no model server was given.")
    else:
        out["exit"] = 0
    return out


def render(out: dict, verb: str = "install") -> str:
    lines = [f"agent {verb}: {out['agent']}"]
    stage = None
    for g in out["gates"]:
        if g["stage"] != stage:
            stage = g["stage"]
            lines.append({"paper": "on paper", "host": "on the host", "cube": "in the cube"}[stage])
        lines.append(gate_line(Gate(g["id"], g["stage"], g["state"], g["detail"] or "", g["next"] or "")))
    if out.get("next"):
        lines.append(f"NEXT: {out['next']}")
    lines.append(out.get("verdict") or "")
    return "\n".join(lines)


# ---------------- commands (cli.py registers them) ----------------
def cmd_list(a) -> None:
    rs = rows()
    if a.json:
        print(json.dumps({"stock": str(stock_dir()), "local": str(local_dir()), "agents": rs}, indent=1, default=str))
        return
    if not rs:
        print(f"no agents yet (stock in {stock_dir()}, yours in {local_dir()})")
        return
    w = max(len(r["id"]) for r in rs)
    for r in rs:
        extra = r["broken"] or (f"kit {r['seal']}" if r["installed"] else r["next"] or "")
        print(f"{r['id']:<{w}}  {r['origin']:<5}  {r['state']:<11}  {extra}".rstrip())


def cmd_show(a) -> None:
    ag = find(a.id)
    if ag is None:
        sys.exit(f"there is no agent {a.id}")
    if not ag.usable:
        sys.exit(f"agent {a.id} does not read: {(ag.problems or [ag.clash])[0]}")
    given = dict(kv.split("=", 1) for kv in a.arg or [] if "=" in kv)
    try:
        cfg = launch(ag, given)
    except AgentError as e:
        sys.exit(str(e))
    st = state(a.id)
    if a.json:
        print(json.dumps({"agent": a.id, "path": str(ag.path), "state": st, "launch": cfg,
                          "launcher": launcher_script(ag.spec)}, indent=1))
        return
    print(f"agent {a.id}  ({ag.origin}, {st['state']})  {ag.path}")
    print(f"  kit       {cfg['kit']}  (hypercube/kit-{cfg['kit']}:latest)")
    print(f"  command   {cfg['command']}")
    for k in ("allow", "relay", "env"):
        if cfg[k]:
            print(f"  {k:<9} {', '.join(cfg[k])}")
    print("  hc-launch:")
    for line in launcher_script(ag.spec).splitlines():
        print("    " + line)


def cmd_check(a) -> None:
    ag = find(a.id)
    if ag is None:
        sys.exit(f"there is no agent {a.id} (stock in {stock_dir()}, yours in {local_dir()})")
    gates = paper(ag)
    failed = [g for g in gates if g.state == "fail"]
    out = {"agent": ag.id, "gates": [g.as_dict() for g in gates], "state": state(ag.id),
           "next": failed[0].next if failed else f"install it: hypercube agent install {ag.id} --model-server <url>",
           "verdict": f"NOT CHECKED: {failed[0].id} failed on paper." if failed else f"CHECKED  {ag.id}  (on paper)",
           "exit": 1 if failed else 0}
    if a.json:
        print(json.dumps(out, indent=1))
    else:
        print(render(out, "check"))
    sys.exit(out["exit"])


def cmd_install(a) -> None:
    def say(g: Gate) -> None:
        if a.jsonl:
            print(json.dumps({"gate": g.as_dict()}), flush=True)
        elif not a.json:
            print(gate_line(g), flush=True)
    if not a.json and not a.jsonl:
        print(f"agent install: {a.id}", flush=True)
    out = install(a.id, model_server=a.model_server, allow_build=a.build, say=say)
    if a.jsonl:
        print(json.dumps({"outcome": out}, default=str), flush=True)
    elif a.json:
        print(json.dumps(out, indent=1, default=str))
    else:
        if out.get("next"):
            print(f"NEXT: {out['next']}")
        print(out["verdict"])
    sys.exit(out["exit"])


def cmd_uninstall(a) -> None:
    print(f"agent {a.id}: " + ("seal removed; it stays on the dock" if remove_seal(checked_id(a.id)) else "was not installed"))


def cmd_agent(a) -> None:
    {"list": cmd_list, "check": cmd_check, "install": cmd_install, "show": cmd_show,
     "uninstall": cmd_uninstall}[a.action](a)


def register(sub) -> None:
    """`hypercube agent ...` in the CLI's parser."""
    ag = sub.add_parser("agent", help="harnesses as agent files: install one (a ladder of gates, then a seal), then pick it "
                                      "by id",
                        description="Stock agent files are in agents/; yours go in local/agents/<id>.agent.yaml (or "
                                    "HC_AGENTS_DIR). Install builds the agent's kit, tries it in the antechamber and seals "
                                    "it; a preset then names it as \"agent\": {\"ref\": \"<id>\"}.")
    s = ag.add_subparsers(dest="action", required=True)
    ls = s.add_parser("list", help="every agent file: origin and state (on the dock, installed, changed, broken)")
    ls.add_argument("--json", action="store_true")
    c = s.add_parser("check", help="the gates on paper only (no Docker, no model); prints exactly one NEXT line")
    c.add_argument("id")
    c.add_argument("--json", action="store_true")
    i = s.add_parser("install", help="the whole ladder: on paper, on the host (the kit is built), in the cube (one "
                                     "attempt in the antechamber); a seal when every gate passes")
    i.add_argument("id")
    i.add_argument("--model-server", metavar="URL", help="the model server to try it on (it is never loaded for you); "
                                                         "an agent with model.protocol none needs none")
    i.add_argument("--build", action="store_true", help="run the file's source.build command when its kit is missing")
    i.add_argument("--json", action="store_true", help="the outcome as one JSON object")
    i.add_argument("--jsonl", action="store_true", help="one JSON line per gate as it is decided, then the outcome")
    sh = s.add_parser("show", help="the console launch an agent stands for, and its hc-launch")
    sh.add_argument("id")
    sh.add_argument("--arg", action="append", metavar="NAME=VALUE", help="an argument over the file's default")
    sh.add_argument("--json", action="store_true")
    u = s.add_parser("uninstall", help="remove the seal; the file stays")
    u.add_argument("id")
    ag.set_defaults(fn=cmd_agent)


def main(argv=None) -> int:
    """`python -m hypercube.agents install <id> --jsonl`, as the control room's installer runs it."""
    import argparse
    p = argparse.ArgumentParser(prog="python -m hypercube.agents")
    sub = p.add_subparsers(dest="action", required=True)
    i = sub.add_parser("install")
    i.add_argument("id")
    i.add_argument("--model-server")
    i.add_argument("--build", action="store_true")
    i.add_argument("--json", action="store_true")
    i.add_argument("--jsonl", action="store_true")
    i.set_defaults(fn=cmd_install)
    a = p.parse_args(argv)
    a.fn(a)
    return 0


if __name__ == "__main__":
    sys.exit(main())
