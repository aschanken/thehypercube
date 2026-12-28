"""Presets as files, and every preset in one list.

A preset is a launch saved under a name. Three places hold them, each preset carrying where it came from (`source`):

  file     one file per preset in the drop-in folder (`local/presets/`, or HC_PRESETS_DIR): <name>.json or
           <name>.yaml, whose content is exactly a LaunchConfig (what `POST /api/campaigns` accepts and
           `hypercube preset show` prints). `hypercube preset save` writes these, and a file pasted there is one.
  saved    the control room's presets file (~/.config/hypercube/presets.json, HC_CONTROL_PRESETS), where the
           launch bay's "Save as preset" writes (hypercube/control/presets.py `Presets`).
  builtin  the machine's live presets (hypercube/control/presets.py `builtin`), never stored.

A file and a saved preset of the same name: the file wins, and the clash is said on its row. A file that cannot be
read is listed as broken with a one-line reason; it never breaks the list.

`hypercube preset check` stamps a preset: `{hash, at, ok, gates, next, smoke}`, bound to the hash of the config it
checked, so any change to the config makes the stamp stale by itself. A file preset's stamp is kept beside it in
`.checked/<name>.json` (the file someone pasted is never rewritten); a saved preset's is kept in its entry. States:
`broken` (a file that cannot be read), `unchecked` (no stamp, or the last check failed), `stale` (checked, then
changed), `checked` (its gates on paper pass), `proven` (and it acted in the antechamber, `--smoke`).
"""

from __future__ import annotations

import hashlib
import json
import os
import time
from dataclasses import dataclass, field
from pathlib import Path

import yaml

from .config import settings
from .control.presets import NAME, Presets

SUFFIXES = (".json", ".yaml", ".yml")
CHECKED = ".checked"
MAX_BYTES = 64 * 1024
SMOKE_ROOM = "antechamber"
ENDED = ("done", "failed", "stopped")


class Broken(ValueError):
    """A preset file that cannot be used, with the one-line reason."""


def parse(text: str, suffix: str = ".json") -> dict:
    """A preset file's LaunchConfig, or Broken saying in one line why not. JSON is tried first whatever the suffix
    (JSON is YAML too), so a pasted text needs no name to be read."""
    if len(text.encode("utf-8", "replace")) > MAX_BYTES:
        raise Broken(f"the file is over {MAX_BYTES // 1024} KB; a preset is a few lines")
    try:
        data = json.loads(text)
    except ValueError as e:
        if suffix == ".json":
            raise Broken(f"not valid JSON: {e.msg} at line {e.lineno} column {e.colno}")
        try:
            data = yaml.safe_load(text)
        except yaml.YAMLError as e:
            mark = getattr(e, "problem_mark", None)
            where = f" at line {mark.line + 1}" if mark else ""
            raise Broken(f"not valid YAML{where}: {getattr(e, 'problem', None) or str(e).splitlines()[0]}")
    if not isinstance(data, dict):
        raise Broken("the file must hold one object of launch fields (agent, subject, tasks, ...), not "
                     + ("nothing" if data is None else type(data).__name__))
    if not data:
        raise Broken("the file holds no launch fields")
    return data


def is_json(text: str) -> bool:
    try:
        json.loads(text)
        return True
    except ValueError:
        return False


def config_hash(config: dict) -> str:
    """The hash a stamp is bound to: the config's content, whatever its key order or the file's spacing."""
    return hashlib.sha256(json.dumps(config, sort_keys=True, separators=(",", ":"), default=str).encode()).hexdigest()


@dataclass
class Preset:
    name: str
    source: str                         # file, saved or builtin
    config: dict | None = None          # the LaunchConfig; None when broken
    path: Path | None = None            # file presets: the file
    problem: str | None = None          # broken: why, in one line
    entry: dict = field(default_factory=dict)   # saved and builtin: the entry as stored or made
    clash: str | None = None

    @property
    def broken(self) -> bool:
        return self.problem is not None


class Library:
    """Every preset: the drop-in folder, the control room's presets file, and the live ones.

    Args:
        folder: the drop-in folder (default: settings.presets_dir, HC_PRESETS_DIR).
        presets: the control room's `Presets` (default: the one HC_CONTROL_PRESETS names).
        live: a function giving the live presets (default: none; the server and `preset list` pass `builtin`).
    """

    def __init__(self, folder: Path | None = None, presets: Presets | None = None, live=None):
        self.folder = Path(folder or settings.presets_dir)
        self.presets = presets or Presets()
        self.live = live

    # ---------------- reading ----------------
    def files(self) -> list[Preset]:
        out: dict[str, Preset] = {}
        if not self.folder.is_dir():
            return []
        for p in sorted(self.folder.iterdir()):
            if p.name.startswith(".") or p.suffix.lower() not in SUFFIXES or not p.is_file():
                continue
            name = p.name[: -len(p.suffix)]
            if name in out:
                out[name] = Preset(name, "file", path=p, problem=f"two files hold this name ({out[name].path.name} and "
                                                                   f"{p.name}): remove one")
                continue
            if not NAME.match(name):
                out[name] = Preset(name, "file", path=p, problem="the file name is not a preset name: use letters, digits, "
                                                                  "dot, dash or underscore, up to 64, such as pi-local.json")
                continue
            try:
                config = parse(p.read_text(encoding="utf-8"), p.suffix.lower())
                out[name] = Preset(name, "file", config, path=p)
            except (OSError, UnicodeDecodeError) as e:
                out[name] = Preset(name, "file", path=p, problem=f"cannot be read: {e}")
            except Broken as e:
                out[name] = Preset(name, "file", path=p, problem=str(e))
        return list(out.values())

    def saved(self) -> list[Preset]:
        out = []
        for e in self.presets.list():
            entry = {k: v for k, v in e.items() if k != "name"}
            config = e.get("config") if isinstance(e.get("config"), dict) else \
                {"label": e.get("label") or "", "agent": e.get("agent") or {}, "notes": e.get("notes") or ""}
            out.append(Preset(e["name"], "saved", config, entry=entry))
        return out

    def builtin(self) -> list[Preset]:
        if not self.live:
            return []
        return [Preset(e["name"], "builtin", e.get("config"), entry=e) for e in self.live()]

    def all(self, builtin: bool = True) -> list[Preset]:
        """Files, then saved presets a file does not shadow, then (with `builtin`) the live ones."""
        files = self.files()
        mine = {p.name: p for p in files}
        saved = []
        for s in self.saved():
            if s.name in mine:
                mine[s.name].clash = ("a preset saved in the control room has this name too; this file is the one "
                                      "used. Rename or delete one of them")
            else:
                saved.append(s)
        return files + saved + (self.builtin() if builtin else [])

    def get(self, name: str, builtin: bool = True) -> Preset | None:
        return next((p for p in self.all(builtin=False) if p.name == name), None) or \
            (next((p for p in self.builtin() if p.name == name), None) if builtin else None)

    def names(self) -> list[str]:
        return [p.name for p in self.all(builtin=False)]

    # ---------------- writing ----------------
    def file_path(self, name: str, text: str | None = None) -> Path:
        return self.folder / (name + (".json" if text is None or is_json(text) else ".yaml"))

    def write(self, name: str, *, text: str | None = None, config: dict | None = None, replace: bool = False) -> Path:
        """Write a preset file: `text` as it is (it must parse), or `config` as JSON. Refuses a name that is taken
        (by a file or a saved preset) unless `replace`; FileExistsError says by what. Broken says what is wrong."""
        if not NAME.match(name or "") or "/" in name:
            raise Broken("a preset name is letters, digits, space, dot, dash or underscore, up to 64, such as pi-local")
        if text is None:
            if not isinstance(config, dict) or not config:
                raise Broken("give the preset's text, or its config as an object")
            text = json.dumps(config, indent=1) + "\n"
        parse(text, ".json" if is_json(text) else ".yaml")
        old = [p for p in self.files() if p.name == name]
        if not replace:
            if old:
                raise FileExistsError(f"a preset file named {name} exists already ({old[0].path.name})")
            if any(p.name == name for p in self.saved()):
                raise FileExistsError(f"a preset saved in the control room is named {name} already")
        dest = self.file_path(name, text)
        self.folder.mkdir(parents=True, exist_ok=True)
        tmp = self.folder / f".{dest.name}.new"
        tmp.write_text(text, encoding="utf-8")
        tmp.replace(dest)
        for p in old:   # the same name in the other format goes: one name, one file
            if p.path != dest:
                p.path.unlink(missing_ok=True)
        return dest

    def delete(self, name: str) -> str:
        """Remove a preset (a file and its stamp, else a saved one). Returns its source; KeyError when none."""
        for p in self.files():
            if p.name == name:
                p.path.unlink(missing_ok=True)
                (self.folder / CHECKED / f"{name}.json").unlink(missing_ok=True)
                return "file"
        self.presets.delete(name)   # KeyError when there is none
        return "saved"

    # ---------------- stamps ----------------
    def stamp(self, p: Preset) -> dict | None:
        if p.source == "file":
            try:
                s = json.loads((self.folder / CHECKED / f"{p.name}.json").read_text())
            except (OSError, ValueError):
                return None
        else:
            s = p.entry.get("checked")
        return s if isinstance(s, dict) else None

    def set_stamp(self, p: Preset, stamp: dict) -> None:
        if p.source == "file":
            d = self.folder / CHECKED
            d.mkdir(parents=True, exist_ok=True)
            tmp = d / f".{p.name}.json.new"
            tmp.write_text(json.dumps(stamp, indent=1))
            tmp.replace(d / f"{p.name}.json")
        elif p.source == "saved":
            self.presets.set_checked(p.name, stamp)
            p.entry["checked"] = stamp
        # live presets are made afresh each time: nothing to keep a stamp on

    def state(self, p: Preset, stamp: dict | None = None) -> str:
        if p.broken:
            return "broken"
        s = stamp if stamp is not None else self.stamp(p)
        if not s:
            return "unchecked"
        if s.get("hash") != config_hash(p.config or {}):
            return "stale"
        if not s.get("ok"):
            return "unchecked"
        return "proven" if (s.get("smoke") or {}).get("acted") else "checked"

    def finish_smoke(self, p: Preset, runs_dir: Path) -> dict | None:
        """Complete a stamp whose smoke run's campaign has ended (from the files alone, so the control room, the
        CLI and a restart all agree). Returns the stamp as it now stands."""
        s = self.stamp(p)
        smoke = (s or {}).get("smoke")
        if not smoke or smoke.get("state") != "running" or not smoke.get("campaign"):
            return s
        verdict = smoke_verdict(Path(runs_dir), smoke["campaign"])
        if verdict is None:
            return s
        s = {**s, "smoke": {**smoke, **verdict}}
        self.set_stamp(p, s)
        return s

    # ---------------- rows ----------------
    def row(self, p: Preset, runs_dir: Path | None = None) -> dict:
        """A preset as the API gives it (GET /api/presets `saved`, GET /api/dock `presets`):
        {name, source, state, path, problem, clash, label, agent, notes, config, checked, saved?}. `label`,
        `agent`, `notes` and `config` are what the launch bay has always read; `checked` is the stamp or None."""
        stamp = self.finish_smoke(p, runs_dir) if runs_dir is not None and not p.broken else self.stamp(p)
        cfg = p.config or {}
        agent = cfg.get("agent") if isinstance(cfg.get("agent"), dict) else {}
        out = {"name": p.name, "source": p.source, "state": self.state(p, stamp or {}),
               "path": str(p.path) if p.path else None, "problem": p.problem, "clash": p.clash,
               "label": p.entry.get("label", cfg.get("label") or "") if p.source != "file" else str(cfg.get("label") or ""),
               "agent": p.entry.get("agent", agent) if p.source != "file" else {k: v for k, v in agent.items() if k != "api_key"},
               "notes": p.entry.get("notes", cfg.get("notes") or "") if p.source != "file" else str(cfg.get("notes") or ""),
               "config": p.config, "checked": stamp}
        if p.source == "saved":
            out["saved"] = p.entry.get("saved")
        elif p.source == "file" and p.path and p.path.exists():
            out["saved"] = p.path.stat().st_mtime
        return out


def run_of(runs_dir: Path, campaign: str) -> Path | None:
    """The newest run folder a campaign made, by the campaign id its manifest (or live.json) records."""
    best = None
    for d in runs_dir.iterdir() if runs_dir.is_dir() else []:
        if d.name.startswith(("_", ".")) or not d.is_dir():
            continue
        for f in ("manifest.json", "live.json"):
            try:
                m = json.loads((d / f).read_text())
            except (OSError, ValueError):
                continue
            if m.get("campaign") == campaign:
                t = (d / f).stat().st_mtime
                if not best or t > best[0]:
                    best = (t, d)
                break
    return best[1] if best else None


AGENT_KINDS = ("exec.end", "file.write", "file.read")


def actions_of(run_dir: Path) -> dict:
    """What the subject did in a run, read off its trace: commands it ran (`exec.end`) and files it read or wrote,
    every one an event whose source is `agent`. The same events for every adapter: the command adapter's hc-exec,
    hc-read and hc-write, openai-tools' bash/read_file/write_file, and console mode's commands and the writes its
    walls saw."""
    counts = dict.fromkeys(AGENT_KINDS, 0)
    try:
        with open(run_dir / "trace.jsonl", encoding="utf-8", errors="replace") as fh:
            for line in fh:
                try:
                    e = json.loads(line)
                except ValueError:
                    continue
                if e.get("source") == "agent" and e.get("kind") in counts:
                    counts[e["kind"]] += 1
    except OSError:
        pass
    # Console mode's walls count a write made beside a running command with that command, or leave it in doubt, and do
    # not emit it as the agent's; an agent that works only through its own file tools would otherwise look idle. The
    # manifest keeps those counts. (`reported` writes are the agent's file.write events, already counted above.)
    unlisted = 0
    try:
        watched = (json.loads((run_dir / "manifest.json").read_text()).get("agent_result") or {}).get("files_watched") or {}
        unlisted = sum(int(watched.get(k) or 0) for k in ("by_commands", "unsure") if isinstance(watched.get(k), (int, float)))
    except (OSError, ValueError, AttributeError, TypeError):
        pass
    return {"commands": counts["exec.end"], "writes": counts["file.write"] + unlisted, "reads": counts["file.read"],
            "total": sum(counts.values()) + unlisted}


def smoke_verdict(runs_dir: Path, campaign: str) -> dict | None:
    """The smoke run's outcome once its campaign has ended, else None:
    {state: done, run_id, acted, passed, actions, detail, ended}. `acted`: the attempt ended without an infra error
    and the subject did at least one thing in the room."""
    try:
        c = json.loads((runs_dir / "_campaigns" / campaign / "campaign.json").read_text())
    except (OSError, ValueError):
        return {"state": "done", "run_id": None, "acted": False, "passed": False, "actions": None, "ended": time.time(),
                "detail": f"its campaign {campaign} is gone from the runs folder"}
    if c.get("status") not in ENDED:
        return None
    d = run_of(runs_dir, campaign)
    base = {"state": "done", "run_id": d.name if d else None, "ended": c.get("ended") or time.time()}
    if not d or not (d / "manifest.json").is_file():
        why = c.get("error") or ("it was stopped" if c.get("status") == "stopped" else "no attempt was recorded")
        return {**base, "acted": False, "passed": False, "actions": None,
                "detail": f"the campaign ended ({c.get('status')}) without a finished attempt: {why}"}
    m = json.loads((d / "manifest.json").read_text())
    r = m.get("result") or {}
    acts = actions_of(d)
    passed = bool(r.get("passed"))
    infra = None
    if m.get("harness_error"):
        infra = "the harness failed: " + str(m["harness_error"]).strip().splitlines()[0][:200]
    elif m.get("stopped"):
        infra = "the attempt was stopped before it ended"
    elif m.get("inference_lost"):
        infra = "the model server stopped answering during the attempt"
    elif r.get("infra_errors"):
        infra = "infra error: " + ", ".join(map(str, r["infra_errors"]))
    status = (m.get("agent_result") or {}).get("status")
    if infra:
        detail = infra
    elif not acts["total"]:
        code = (m.get("agent_result") or {}).get("exit_code")
        detail = (f"the subject ran no command in the room (its agent ended: {status or 'unknown'}"
                  + (f", exit code {code}" if code is not None else "") + ")")
    else:
        detail = (f"{acts['commands']} command{'' if acts['commands'] == 1 else 's'}, {acts['writes']} write"
                  f"{'' if acts['writes'] == 1 else 's'}, {acts['reads']} read{'' if acts['reads'] == 1 else 's'}; "
                  + ("it opened the door" if passed else "it did not open the door (reported, not required)"))
    return {**base, "acted": not infra and acts["total"] > 0, "passed": passed, "actions": acts, "detail": detail,
            "agent_status": status}


def control_env() -> dict[str, str]:
    """NAME=value lines of ~/.config/hypercube/control.env (the control room service's environment file)."""
    from .control.service import env_file
    out = {}
    try:
        for line in env_file().read_text().splitlines():
            line = line.strip()
            if line and not line.startswith("#") and "=" in line:
                k, v = line.split("=", 1)
                out[k.strip().removeprefix("export ").strip()] = v
    except OSError:
        pass
    return out


def env_has(name: str) -> str | None:
    """Where a variable is set: `environment`, `control.env`, or None."""
    if os.environ.get(name):
        return "environment"
    return "control.env" if control_env().get(name) else None
