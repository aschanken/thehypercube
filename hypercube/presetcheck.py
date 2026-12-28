"""`hypercube preset ...`: a preset is the launch command you already know, saved under a name; `preset check` says
whether it will work, gate by gate, with exactly one NEXT line saying what to change.

    hypercube preset save <name> <the flags of `campaign start`>    writes local/presets/<name>.json
    hypercube preset list | show <name> | delete <name> | guide
    hypercube preset check <name> [--smoke] [--json] [--url ...]
    hypercube campaign start --preset <name> [rooms...] [any campaign flag, to override the preset's]

The ladder, in order (the same grammar as `hypercube room check`, hypercube/rooms.py):

  on paper          shape, agent, no-secrets, named, kit, environment, model, rooms
  in the antechamber (--smoke, through the control room) acts

`save`, `list`, `show`, `delete` and `check` without `--smoke` work on the files alone, with the control room down.
Presets as files, the merged listing and the stamps: hypercube/presetfiles.py.
"""

from __future__ import annotations

import argparse
import copy
import json
import re
import subprocess
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

from . import presetfiles as pf
from .config import PACKAGE_DIR, REPO_ROOT, settings
from .presetfiles import Broken, Library, Preset
from .rooms import KEYS, Gate, _fail, gate_line

GUIDE = PACKAGE_DIR / "templates" / "presets" / "GUIDE.md"
PAPER = ("shape", "agent", "no-secrets", "named", "kit", "environment", "model", "rooms")
SMOKE = ("acts",)
SMOKE_ROOM = pf.SMOKE_ROOM
NO_AGENTS = "agents are not available in this version"
# key=, token=, secret=, password= followed by something long that is not a variable: a value pasted in
INLINE_SECRET = re.compile(r"(?i)\b(api[_-]?key|key|token|secret|password|passwd)\s*[=:]\s*['\"]?(?!\$)([A-Za-z0-9+/_.=-]{16,})")
DATE = re.compile(r"(?<!\d)(19|20)\d{2}[-_./]?(0[1-9]|1[0-2])([-_./]?(0[1-9]|[12]\d|3[01]))?(?!\d)")
ROUND = re.compile(r"^(r\d+|v\d+|\d+|run\d*|try\d*|round\d*|attempt\d*)$")
CONTROL_ENV = "~/.config/hypercube/control.env"


# ---------------- agents by reference (hypercube.agents, added by another change) ----------------
def agents_module():
    """hypercube.agents when this version has it, else None. Imported here, late, so tests can put a fake one in."""
    import importlib
    try:
        return importlib.import_module("hypercube.agents")
    except ModuleNotFoundError as e:
        if e.name in ("hypercube.agents", "hypercube"):
            return None
        raise


def is_ref(agent) -> bool:
    return isinstance(agent, dict) and "ref" in agent and "adapter" not in agent   # a resolved one keeps its ref


def resolve_agent(raw: dict) -> tuple[dict, Gate, bool]:
    """(the config with its agent resolved, the `agent` gate, whether the agent is usable). An inline agent passes
    with no detail. `{"ref": id, ...}` is resolved by hypercube.agents when there is such a module."""
    g = Gate("agent", "paper")
    agent = raw.get("agent")
    if not is_ref(agent):
        return raw, g, True
    ref = str(agent.get("ref") or "")
    mod = agents_module()
    if mod is None:
        return raw, _fail(g, NO_AGENTS, 'write the agent\'s adapter, command and kit into the preset instead of "ref"'), False
    try:
        st = mod.state(ref) or {}
    except Exception as e:   # a broken agent must not take the ladder down
        return raw, _fail(g, f"agent {ref}: {e}", f"see what is wrong with agent {ref}"), False
    if not st.get("installed"):
        return raw, _fail(g, st.get("detail") or f"agent {ref} is not installed",
                          st.get("next") or f"install the agent {ref}"), False
    try:
        resolved = mod.resolve(dict(agent))
    except Exception as e:
        return raw, _fail(g, f"agent {ref} cannot be resolved: {e}", st.get("next") or f"see what is wrong with agent {ref}"), False
    g.detail = st.get("detail") or f"agent {ref}"
    return {**raw, "agent": resolved}, g, True


# ---------------- where to change things, in words a small model can follow ----------------
def where(p: Preset) -> str:
    if p.source == "file":
        return f"in {p.path}"
    if p.source == "saved":
        return "in the launch bay's preset of this name (or save it as a file: hypercube preset save)"
    return "in your live presets file (~/.config/hypercube/live-presets.json)"


def field_words(path: str) -> str:
    parts = path.split(".")
    return f'"{parts[-1]}" inside "{parts[0]}"' if len(parts) > 1 else f'"{parts[0]}"'


# ---------------- the gates on paper ----------------
def gate_shape(p: Preset, raw: dict, usable: bool, catalog) -> tuple[Gate, dict | None]:
    """campaigns.validate, with the rooms and the environment left to their own gates (and the agent too while it is
    a reference that cannot be resolved, so one cause is named once)."""
    from .control.campaigns import ConfigError, validate
    g = Gate("shape", "paper")
    if p.broken:
        return _fail(g, p.problem, f"fix {p.path}: {p.problem}"), None
    probe = copy.deepcopy(raw)
    probe["tasks"] = [SMOKE_ROOM]
    if not usable:
        probe["agent"] = {"adapter": "noop"}
    elif isinstance(probe.get("agent"), dict):
        probe["agent"] = {**probe["agent"], "env": [], "api_key_env": None}   # `environment` asks for those
    try:
        cfg = validate(probe, catalog)
    except ConfigError as e:
        errs = {k: v for k, v in e.errors.items() if usable or not k.startswith("agent.")}
        unnamed = errs.get("label", "").startswith("give a nickname")   # no name at all: the gate `named` says so
        if unnamed:
            errs.pop("label")
        if errs:
            k, v = next(iter(errs.items()))
            g.detail = "; ".join(f"{a}: {b}" for a, b in errs.items())
            g.state, g.next = "fail", f"{where(p)}, fix the field {field_words(k)}: {v}"
            return g, None
        cfg = None
        if unnamed and usable:
            try:
                cfg = {**validate({**probe, "label": "unnamed"}, catalog), "subject": None, "subject_read": None}
            except ConfigError:
                cfg = None
    if usable and cfg is not None:
        cfg["agent"] = {**cfg["agent"], **{k: v for k, v in (raw.get("agent") or {}).items() if k in ("env", "api_key_env")}}
        cfg["tasks"] = raw.get("tasks") or []
    g.detail = "" if cfg else "the rest is not checked until the agent is resolved"
    return g, cfg


def _strings(obj, path=""):
    if isinstance(obj, dict):
        for k, v in obj.items():
            yield from _strings(v, f"{path}.{k}" if path else str(k))
    elif isinstance(obj, list):
        for i, v in enumerate(obj):
            yield from _strings(v, f"{path}[{i}]")
    elif isinstance(obj, str):
        yield path, obj


def _keys(obj, path=""):
    if isinstance(obj, dict):
        for k, v in obj.items():
            here = f"{path}.{k}" if path else str(k)
            yield here, k, v
            yield from _keys(v, here)
    elif isinstance(obj, list):
        for i, v in enumerate(obj):
            yield from _keys(v, f"{path}[{i}]")


def gate_no_secrets(p: Preset) -> Gate:
    g = Gate("no-secrets", "paper")
    if p.broken:
        g.state, g.detail = "skip", "not checked: the preset does not load"
        return g
    cfg = p.config or {}
    for path, key, value in _keys(cfg):
        if str(key).lower() in ("api_key", "apikey", "key", "token", "password", "secret") and value not in (None, "", []):
            return _fail(g, f"{path} holds a value", f"{where(p)}, delete {field_words(path)}: put the key in "
                         f"{CONTROL_ENV} as NAME=value and name only NAME in the preset (agent.env, or api_key_env)")
    env = (cfg.get("agent") or {}).get("env") if isinstance(cfg.get("agent"), dict) else None
    for i, e in enumerate(env if isinstance(env, list) else [env] if isinstance(env, str) else []):
        if "=" in str(e):
            name = str(e).split("=", 1)[0].strip()
            return _fail(g, f"agent.env[{i}] holds a value ({name}=...)",
                         f'{where(p)}, change "{name}=..." in "env" inside "agent" to just "{name}", and put {name}=value '
                         f"in {CONTROL_ENV}")
    for path, text in _strings(cfg):
        m = KEYS.search(text) or INLINE_SECRET.search(text)
        if m:
            return _fail(g, f"{path} holds something that looks like a key ({m.group(0)[:10]}...)",
                         f"{where(p)}, take the key out of {field_words(path)}: put it in {CONTROL_ENV} as NAME=value "
                         "and write $NAME in its place")
    g.detail = "no key or token in it"
    return g


def _counter_words(text: str) -> list[str]:
    out = [m.group(0) for m in DATE.finditer(text)]
    from .control.subjects import COUNTER
    out += [w for w in re.split(r"[-_/ ]+", text.lower()) if w and "." not in w and (COUNTER.match(w) or ROUND.match(w))]
    return list(dict.fromkeys(out))


def gate_named(p: Preset, raw: dict, cfg: dict | None, usable: bool) -> Gate:
    from .control import subjects
    g = Gate("named", "paper")
    if cfg is None and (p.broken or usable):
        g.state, g.detail = "skip", "not checked: the preset's shape is wrong"
        return g
    given = raw.get("subject") if isinstance(raw.get("subject"), dict) else {}
    agent = raw.get("agent") if isinstance(raw.get("agent"), dict) else {}
    if usable and agent.get("adapter") in subjects.BASELINE:
        g.detail = f"a baseline ({agent['adapter']}): it has no subject to name"
        return g
    sub = (cfg or {}).get("subject") or (cfg or {}).get("subject_read") or \
        ({"harness": given.get("harness"), "model": given.get("model")} if given.get("harness") and given.get("model") else None)
    if not sub and not usable:
        g.state, g.detail = "skip", "not checked: the agent is not resolved, and the subject is not given"
        return g
    if not sub or "unknown" in (sub.get("harness"), sub.get("model")) or not sub.get("harness") or not sub.get("model"):
        return _fail(g, "the subject has no harness and model: they are not given and cannot be read from the command",
                     f'{where(p)}, add "subject": {{"harness": "<the program, such as pi>", "model": "<the model>"}} '
                     "(on the command line: --harness <program> --model <model>)")
    label = str(raw.get("label") or "").strip()
    for what, text in [("label", label), *[("setup", s) for s in (sub.get("setup") or given.get("setup") or [])
                                           if isinstance(s, str)]]:
        bad = _counter_words(text) if text else []
        if bad:
            return _fail(g, f'the {what} "{text}" holds a counter, round or date ({bad[0]})',
                         f'{where(p)}, take "{bad[0]}" out of the {what}: the campaign is the series, so a name never '
                         "counts rounds or holds a date" + (' (or drop "label" and give "subject" instead)' if what == "label" else ""))
    g.detail = f"{sub['harness']} / {sub['model']}" + (" (read from the command)" if not (given.get("harness") and given.get("model")) else "")
    return g


def kit_tag(kit: str) -> str:
    return kit if "/" in kit or ":" in kit else f"hypercube/kit-{kit}:latest"


def image_exists(tag: str) -> bool | None:
    """Whether Docker has the image; None when Docker does not answer."""
    try:
        r = subprocess.run(["docker", "image", "inspect", tag], capture_output=True, timeout=20)
    except (OSError, subprocess.TimeoutExpired):
        return None
    if r.returncode == 0:
        return True
    err = (r.stderr or b"").decode("utf-8", "replace").lower()
    return False if ("no such image" in err or "not found" in err) else None


def kit_next(kit: str) -> str:
    folder = REPO_ROOT / "kits" / kit
    if (folder / "build.sh").is_file():
        return (f"build the kit: run kits/{kit}/build.sh from the repository's folder (kits/{kit}/README.md says what it "
                "needs first), then check again")
    if (folder / "bin").is_dir():
        return f"build the kit: hypercube kit dir kits/{kit}"
    return f"build the kit from its folder (one with a bin/ folder): hypercube kit dir <folder> --name {kit}"


def gate_kit(raw: dict, usable: bool, image_exists=image_exists) -> Gate:
    g = Gate("kit", "paper")
    a = raw.get("agent") if isinstance(raw.get("agent"), dict) else {}
    if not usable:
        g.state, g.detail = "skip", "not checked: the agent is not resolved"
        return g
    kit = str(a.get("kit") or "").strip()
    if a.get("adapter") != "console" or not kit:
        g.state, g.detail = "skip", "not a console preset with a kit"
        return g
    tag = kit_tag(kit)
    there = image_exists(tag)
    if there is None:
        return _fail(g, f"Docker does not answer, so the kit image {tag} cannot be looked for",
                     "start Docker (`docker version` must answer), then check again")
    if not there:
        return _fail(g, f"the kit image {tag} is not on this machine", kit_next(kit))
    g.detail = tag
    return g


def gate_environment(raw: dict, usable: bool, env_has=pf.env_has) -> Gate:
    g = Gate("environment", "paper")
    a = raw.get("agent") if isinstance(raw.get("agent"), dict) else {}
    if not usable:
        g.state, g.detail = "skip", "not checked: the agent is not resolved"
        return g
    env = a.get("env") or []
    names = [str(x).split("=", 1)[0].strip() for x in (env.split(",") if isinstance(env, str) else env) if str(x).strip()]
    if a.get("api_key_env"):
        names.append(str(a["api_key_env"]).strip())
    if not names:
        g.state, g.detail = "skip", "it names no variable"
        return g
    found = {n: env_has(n) for n in names}
    missing = [n for n, w in found.items() if not w]
    if missing:
        return _fail(g, f"{', '.join(missing)} {'is' if len(missing) == 1 else 'are'} not set here or in {CONTROL_ENV}",
                     f"add the line {missing[0]}=<its value> to {CONTROL_ENV} (mode 600), then restart the control room")
    g.detail = ", ".join(f"{n} ({w})" for n, w in found.items())
    return g


def list_models(url: str, timeout: float = 4.0) -> tuple[list[str] | None, str]:
    """(model ids the server lists at /v1/models, what was seen); None when it does not answer. Never via a proxy."""
    import http.client
    import urllib.error
    import urllib.parse
    import urllib.request
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    parts = urllib.parse.urlsplit(url)
    base = url.rstrip("/")
    models = base + "/models" if re.search(r"/v\d+$", base) else f"{parts.scheme}://{parts.netloc}/v1/models"
    try:
        with opener.open(urllib.request.Request(models, headers={"User-Agent": "hypercube-preset-check"}), timeout=timeout) as r:
            data = json.loads(r.read(1_000_000).decode("utf-8", "replace"))
        rows = (data.get("data") or data.get("models") or []) if isinstance(data, dict) else []
        return [str(m.get("id") or m.get("name")) for m in rows if isinstance(m, dict) and (m.get("id") or m.get("name"))], models
    except urllib.error.HTTPError as e:
        return None, f"{models} answered HTTP {e.code}"
    except (urllib.error.URLError, OSError, ValueError, http.client.HTTPException) as e:
        return None, f"{models} does not answer ({getattr(e, 'reason', e)})"


def gate_model(raw: dict, cfg: dict | None, usable: bool, list_models=list_models) -> Gate:
    from . import inference
    g = Gate("model", "paper")
    if not usable:
        g.state, g.detail = "skip", "not checked: the agent is not resolved"
        return g
    a = raw.get("agent") if isinstance(raw.get("agent"), dict) else {}
    dg = raw.get("diagnostics") if isinstance(raw.get("diagnostics"), dict) else {}
    relays = a.get("relay") or []
    url = inference.server_for(explicit=raw.get("model_server") or None, model_log=dg.get("model_log"),
                               endpoint=a.get("endpoint"), command=a.get("command"),
                               relays=relays if isinstance(relays, list) else [relays])
    if not url:
        g.state, g.detail = "skip", "it names no model server of its own to ask (a paid API, or none)"
        return g
    ids, seen = list_models(url)
    if ids is None:
        return _fail(g, f"the model server at {url} does not answer: {seen}",
                     f"start the model server at {url} (it must answer {seen.split(' ')[0]}), then check again")
    want = str(a.get("model") or ((cfg or {}).get("subject") or {}).get("model") or "").strip()
    g.detail = f"{url} serves {', '.join(ids[:3]) or 'no listed model'}" + (" ..." if len(ids) > 3 else "")
    if want and ids and not any(want.lower() in i.lower() or i.lower() in want.lower() for i in ids):
        g.detail += f" (note: the preset names {want}, which it does not list)"
    return g


def gate_rooms(p: Preset, raw: dict, catalog) -> Gate:
    from . import rooms
    g = Gate("rooms", "paper")
    if p.broken:
        g.state, g.detail = "skip", "not checked: the preset does not load"
        return g
    tasks = raw.get("tasks") or []
    tasks = [tasks] if isinstance(tasks, str) else tasks
    if not tasks:
        g.detail = "names no room: they are chosen at launch"
        return g
    sel = rooms.select([str(t) for t in tasks], catalog)
    if sel.unproven:
        return _fail(g, f"room {sel.unproven[0]} is an added room that is not proven{_more(sel.unproven)}",
                     f"prove it: hypercube room check {sel.unproven[0]}")
    if sel.unknown:
        return _fail(g, f"no ready room is named {sel.unknown[0]}{_more(sel.unknown)}",
                     f'{where(p)}, change "tasks" to rooms that `hypercube room list` shows (or "all")')
    if sel.empty_added and not sel.ids:
        return _fail(g, "`added` names no proven room yet", 'prove an added room (hypercube room check <id>), or name other rooms')
    g.detail = f"{len(sel.ids)} room{'' if len(sel.ids) == 1 else 's'}"
    return g


def _more(items: list) -> str:
    return f" (and {len(items) - 1} more)" if len(items) > 1 else ""


# ---------------- the ladder ----------------
def local_catalog():
    from . import rooms
    from . import task as taskmod
    return rooms.Catalog.from_tasks(taskmod.discover())


def paper(p: Preset, catalog=None, *, image_exists=image_exists, list_models=list_models, env_has=pf.env_has
          ) -> tuple[list[Gate], dict, bool]:
    """(the gates on paper in ladder order, the config with its agent resolved, whether that agent is usable)."""
    catalog = catalog if catalog is not None else local_catalog()
    raw = copy.deepcopy(p.config or {})
    if p.broken:
        g = Gate("agent", "paper", "skip", "not checked: the preset does not load")
        resolved, usable = raw, False
    else:
        resolved, g, usable = resolve_agent(raw)
    shape, cfg = gate_shape(p, resolved, usable, catalog)
    if p.broken:
        rest = [Gate(i, "paper", "skip", "not checked: the preset does not load") for i in PAPER[2:]]
        return [shape, g, *rest], resolved, False
    gates = [shape, g, gate_no_secrets(p), gate_named(p, resolved, cfg, usable),
             gate_kit(resolved, usable, image_exists), gate_environment(resolved, usable, env_has),
             gate_model(resolved, cfg, usable, list_models), gate_rooms(p, resolved, catalog)]
    return gates, resolved, usable and cfg is not None


def stamp_for(p: Preset, gates: list[Gate], nxt: str, previous: dict | None) -> dict:
    h = pf.config_hash(p.config or {})
    ok = not any(g.state == "fail" for g in gates)
    keep = (previous or {}).get("smoke") if ok and (previous or {}).get("hash") == h else None
    return {"hash": h, "at": datetime.now(timezone.utc).isoformat(timespec="seconds"), "ok": ok,
            "gates": [g.as_dict() for g in gates], "next": nxt, "smoke": keep}


def check(p: Preset, library: Library, catalog=None, *, stamp: bool = True, **probes) -> dict:
    """The gates on paper for one preset, its stamp written (unless `stamp` is false or the preset is broken).
    Returns the ladder as `preset check --json` prints it (see `render`)."""
    gates, _, _ = paper(p, catalog, **probes)
    failed = [g for g in gates if g.state == "fail"]
    nxt = failed[0].next if failed else f"prove it in the antechamber: hypercube preset check {p.name} --smoke"
    st = library.stamp(p) if not p.broken else None
    if stamp and not p.broken and p.source != "builtin":
        st = stamp_for(p, gates, nxt, st)
        library.set_stamp(p, st)
    return ladder(p, gates, nxt, library.state(p, st or {}) if not p.broken else "broken", st)


def ladder(p: Preset, gates: list[Gate], nxt: str, state: str, st: dict | None, smoke: dict | None = None,
           campaign: str | None = None) -> dict:
    """The one shape of a check's result, for --json and the API:
    {preset, source, path, state, gates: [{id, stage, ok, state, detail, next}], next, verdict, checked, proven,
    smoke: null | {state, campaign, run_id, acted, passed, detail, ...}, campaign, exit}."""
    on_paper = [g for g in gates if g.stage == "paper"]
    failed = [g for g in on_paper if g.state == "fail"]
    acts = next((g for g in gates if g.id == "acts"), None)
    checked = not failed
    proven = checked and acts is not None and acts.state == "ok"
    if failed:
        verdict = f"NOT CHECKED: {len(failed)} of {len(on_paper)} gates on paper failed." + \
            (" The antechamber was not tried." if acts else "")
    elif acts is not None and acts.state == "fail":
        verdict = f"NOT PROVEN: {p.name} did not act in the antechamber" + \
            (f" (run {(smoke or {}).get('run_id')})." if (smoke or {}).get("run_id") else ".")
    elif proven:
        verdict = f"PROVEN  {p.name}  (acted in the antechamber, run {(smoke or {}).get('run_id')})"
    else:
        verdict = f"CHECKED  {p.name}"
    return {"preset": p.name, "source": p.source, "path": str(p.path) if p.path else None, "state": state,
            "gates": [g.as_dict() for g in gates], "next": nxt, "verdict": verdict, "checked": checked,
            "proven": proven, "smoke": smoke, "campaign": campaign, "stamp": st,
            "exit": 0 if (proven or (checked and acts is None)) else 1}


def judge_acts(p: Preset, smoke: dict | None, runs_dir: Path | None = None, url_base: str = "") -> Gate:
    """The gate `acts` from a finished smoke verdict (presetfiles.smoke_verdict)."""
    g = Gate("acts", "smoke")
    if not smoke:
        g.state, g.detail = "skip", "not tried"
        return g
    if smoke.get("acted"):
        g.detail = f"run {smoke.get('run_id')}: {smoke.get('detail')}"
        return g
    run = smoke.get("run_id")
    look = f"hypercube peek {Path(runs_dir or settings.runs_dir) / run}" if run else \
        f"read the campaign's console: {url_base}#/campaign/{smoke.get('campaign')}"
    again = f"hypercube preset check {p.name} --smoke"
    agent = ((p.config or {}).get("agent") or {}) if isinstance((p.config or {}).get("agent"), dict) else {}
    adapter = agent.get("adapter")
    detail = (f"run {run}: " if run else "") + str(smoke.get("detail") or "it did not act")
    if smoke.get("actions") is None or "infra" in detail or "harness" in detail or "stopped" in detail or "model server" in detail:
        nxt = f"see what stopped it ({look}), fix that, then check again: {again}"
    elif adapter == "command":
        nxt = (f"make the agent run its commands through the tools on its PATH (hc-exec '<command>', hc-read, hc-write; the "
               f"prompt file says how): try the command by hand, see what it printed ({look}), then: {again}")
    elif adapter == "console":
        nxt = f"make the command start the agent inside the room and let it work; see what its terminal printed ({look}), then: {again}"
    elif adapter == "openai-tools":
        nxt = f"the model answered without calling a tool: use a model that calls tools (bash, read_file, write_file), then: {again}"
    else:
        nxt = f"see what the agent did ({look}), then: {again}"
    return _fail(g, detail, nxt)


def smoke_config(resolved: dict, name: str) -> dict:
    """The one-room campaign a smoke check runs: the preset's agent, one attempt in the antechamber with the room's own
    limits, filed under the label `preset-check` as a baseline (never a subject or a series), no report."""
    from .control.subjects import SMOKE_LABEL
    c = copy.deepcopy(resolved)
    for k in ("subject", "limits", "resources", "model_restart", "keep"):
        c.pop(k, None)
    c.update(label=SMOKE_LABEL, tasks=[SMOKE_ROOM], repeat=1, parallel=1, order="listed", warden={"enabled": False},
             notes=f"preset check: {name}, one attempt in the antechamber")
    return c


# ---------------- printing ----------------
def render(out: dict) -> str:
    lines = [header(out)]
    stage = None
    for g in out["gates"]:
        if g["stage"] != stage:
            stage = g["stage"]
            lines.append("on paper" if stage == "paper" else "in the antechamber")
        lines.append(gate_line(Gate(g["id"], g["stage"], g["state"], g["detail"], g["next"])))
    lines.append(f"NEXT: {out['next']}")
    lines.append(out["verdict"])
    return "\n".join(lines)


def header(out: dict) -> str:
    where_ = {"file": f"file: {out.get('path')}", "saved": "saved in the control room", "builtin": "live"}.get(out["source"], out["source"])
    return f"preset check: {out['preset']}  ({where_})"


# ---------------- the control room, for --smoke ----------------
class Unreachable(Exception):
    pass


class Refused(Exception):
    pass


def control(method: str, path: str, body: dict | None = None, url: str | None = None):
    """One call to the control room (`hypercube serve`), signing in with the local access key when it asks."""
    import os
    import urllib.error
    import urllib.request
    from http.cookiejar import CookieJar
    base = (url or os.environ.get("HC_CONTROL_URL") or "http://127.0.0.1:7480").rstrip("/")
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}), urllib.request.HTTPCookieProcessor(CookieJar()))

    def call(m, p, b):
        req = urllib.request.Request(base + p, data=None if b is None else json.dumps(b).encode(),
                                     headers={"content-type": "application/json"}, method=m)
        with opener.open(req, timeout=60) as r:
            return json.loads(r.read() or b"null")
    try:
        try:
            return call(method, path, body)
        except urllib.error.HTTPError as e:
            if e.code != 401:
                raise
            from .control.auth import Auth
            call("POST", "/api/login", {"key": Auth().key})
            return call(method, path, body)
    except urllib.error.HTTPError as e:
        raise Refused(f"the control room at {base} refused ({e.code}): {e.read().decode('utf-8', 'replace')[:400]}")
    except (urllib.error.URLError, OSError) as e:
        raise Unreachable(f"no control room answered at {base} ({getattr(e, 'reason', e)})")


def control_base(url: str | None) -> str:
    import os
    return (url or os.environ.get("HC_CONTROL_URL") or "http://127.0.0.1:7480").rstrip("/")


# ---------------- commands ----------------
LAUNCH_DEFAULTS: dict[str, object] = {}     # dest -> default of every `campaign start` flag (filled by register)
NOT_LAUNCH = ("help", "url", "wait", "preset")


def fill(a) -> set[str]:
    """Give `a` every launch flag's default where it was not given; returns the flags that were given."""
    given = {d for d in LAUNCH_DEFAULTS if hasattr(a, d)}
    for d, v in LAUNCH_DEFAULTS.items():
        if not hasattr(a, d):
            setattr(a, d, copy.copy(v))
    return given


def library() -> Library:
    return Library()


def find(name: str, lib: Library | None = None, builtin: bool = True) -> Preset:
    lib = lib or library()
    p = lib.get(name, builtin=builtin)
    if not p:
        names = lib.names()
        sys.exit(f"there is no preset {name!r}" + (f": the presets are {', '.join(names)} (hypercube preset list)" if names
                                                    else ': save one with hypercube preset save <name> --agent-cmd ... --harness ... --model ...'))
    return p


def overlay(config: dict, a, given: set[str]) -> dict:
    """The preset's config with every flag given on the command line put over it."""
    c = copy.deepcopy(config)
    agent = c.get("agent") if isinstance(c.get("agent"), dict) else {}
    if "agent_ref" in given and getattr(a, "agent_ref", None):
        agent = {"ref": a.agent_ref, "args": dict(x.split("=", 1) for x in getattr(a, "agent_arg", None) or [] if "=" in x)}
    elif "agent" in given and (agent.get("adapter") != a.agent or is_ref(agent)):
        agent = {"adapter": a.agent}
    put = {"agent_cmd": "command", "agent_kit": "kit", "console_size": "size", "agent_relay": "relay", "agent_env": "env",
           "raw_prompt": "raw_prompt", "endpoint": "endpoint", "max_steps": "max_steps"}
    for dest, key in put.items():
        if dest in given:
            agent[key] = getattr(a, dest) or ([] if dest in ("agent_relay", "agent_env") else None)
    if "agent_allow" in given:
        agent["allow"] = [h for part in a.agent_allow or [] for h in part.split(",") if h.strip()]
    sub = dict(c.get("subject") or {}) if isinstance(c.get("subject"), dict) else {}
    for dest, key in (("harness", "harness"), ("model", "model"), ("setup", "setup")):
        if dest in given:
            sub[key] = getattr(a, dest) or ([] if dest == "setup" else None)
    if "model" in given and agent.get("adapter") == "openai-tools":
        agent["model"] = a.model
    c["agent"], c["subject"] = agent, sub
    if "tasks" in given:
        c["tasks"] = a.tasks or ["all"]
    for dest in ("label", "repeat", "parallel", "notes", "model_server", "model_restart"):
        if dest in given:
            c[dest] = getattr(a, dest) if getattr(a, dest) is not None else ("" if dest in ("label", "notes") else None)
    if "shuffle" in given:
        c["order"] = "shuffled" if a.shuffle else "listed"
    lim = dict(c.get("limits") or {})
    for dest, key in (("timeout", "timeout_minutes"), ("max_commands", "max_commands")):
        if dest in given:
            lim[key] = getattr(a, dest)
    c["limits"] = lim
    dg = dict(c.get("diagnostics") or {})
    if "diagnose" in given and a.diagnose:
        dg.update(checkpoints=True, phases=True, grader_detail=True)
    for dest in ("checkpoints", "phases", "grader_detail"):
        if dest in given:
            dg[dest] = bool(getattr(a, dest)) or bool(getattr(a, "diagnose", False))
    if "audit_scripts" in given:   # not part of --diagnose: it changes how the agent is watched, and so its timing
        dg["audit_scripts"] = bool(a.audit_scripts)
    if "model_log" in given:
        dg["model_log"] = a.model_log
    c["diagnostics"] = dg
    if "no_report" in given:
        c["warden"] = {"enabled": not a.no_report}
    return c


def launch_config(a, build) -> dict:
    """What `campaign start` sends: `build(a)` (cli._launch_config) from the flags, or with --preset the preset's
    config with the flags given put over it. `a` must have been through `fill` (it returns the flags given)."""
    if not getattr(a, "preset", None):
        return build(a)
    p = find(a.preset)
    if p.broken:
        sys.exit(f"preset {p.name} cannot be read: {p.problem} (hypercube preset check {p.name})")
    config = overlay(p.config or {}, a, getattr(a, "_given", set()))
    lib = library()
    state = lib.state(p) if p.source != "builtin" else "live"
    if state in ("unchecked", "stale"):
        print(f"note: preset {p.name} is {'changed since it was checked' if state == 'stale' else 'not checked'}: "
              f"hypercube preset check {p.name}", file=sys.stderr)
    if is_ref(config.get("agent")):
        config, g, ok = resolve_agent(config)
        if not ok:
            sys.exit(f"preset {p.name}: {g.detail}. NEXT: {g.next}")
    config.pop("checked", None)
    return config


def prune(obj):
    """A config without its empty values (None, "", [], {}), which mean the same as leaving them out, so a saved
    file says only what was chosen. Booleans stay: `"enabled": false` is a choice."""
    if isinstance(obj, dict):
        out = {k: prune(v) for k, v in obj.items()}
        return {k: v for k, v in out.items() if v not in (None, "", [], {})}
    return obj


def cmd_save(a, build) -> None:
    from .control.campaigns import ConfigError, validate
    given = a._given
    if a.agent_dir:
        sys.exit("--agent-dir is for trying a harness by hand: a preset is a launch to repeat, and a folder on disk changes "
                 "between attempts. Package the harness with `hypercube kit dir <folder>` and use --agent-kit.")
    if a.preset:
        base = find(a.preset)
        if base.broken:
            sys.exit(f"preset {base.name} cannot be read: {base.problem}")
        config = overlay(base.config or {}, a, given)
    else:
        config = build(a)
    lib = library()
    probe, g, usable = resolve_agent(copy.deepcopy(config))
    if usable:
        probe = copy.deepcopy(probe)
        if isinstance(probe.get("agent"), dict):
            probe["agent"] = {**probe["agent"], "env": [], "api_key_env": None}   # where they are set is `check`'s matter
        try:
            validate(probe, local_catalog())
        except ConfigError as e:
            print("preset save: the launch has problems, so it was not saved:", file=sys.stderr)
            for k, v in e.errors.items():
                print(f"  {k}: {v}", file=sys.stderr)
            sys.exit(1)
    existed = any(p.name == a.name for p in lib.files())
    try:
        path = lib.write(a.name, config=prune(config), replace=existed)
    except FileExistsError as e:
        sys.exit(f"preset save: {e}: pick another name, or delete it first (hypercube preset delete {a.name})")
    except Broken as e:
        sys.exit(f"preset save: {e}")
    print(f"{'replaced' if existed else 'saved'} preset {a.name}: {path}")
    if not usable:
        print(f"note: {g.detail}")
    print(f"NEXT: hypercube preset check {a.name}")


def cmd_list(a) -> None:
    from .control.presets import builtin
    lib = Library(live=builtin)
    rows = [lib.row(p, Path(settings.runs_dir)) for p in lib.all()]
    if a.json:
        print(json.dumps({"dir": str(lib.folder), "presets": rows}, indent=1, default=str))
        return
    if not rows:
        print(f"no presets yet (files go in {lib.folder})")
        print("NEXT: hypercube preset save <name> --agent-cmd '<command>' --harness <program> --model <model>")
        return
    width = max(len(r["name"]) for r in rows)
    for r in rows:
        cfg = r["config"] or {}
        agent = cfg.get("agent") if isinstance(cfg.get("agent"), dict) else {}
        sub = cfg.get("subject") if isinstance(cfg.get("subject"), dict) else {}
        who = " / ".join(str(x) for x in (sub.get("harness"), sub.get("model")) if x) or cfg.get("label") or ""
        what = f"ref {agent['ref']}" if is_ref(agent) else agent.get("adapter") or ""
        tasks = cfg.get("tasks")
        extra = r["problem"] if r["state"] == "broken" else "  ".join(
            x for x in (what, who, ("rooms: " + " ".join(map(str, tasks))) if tasks else "") if x)
        print(f"{r['name']:<{width}}  {r['source']:<7} {r['state']:<9} {extra}".rstrip())
        if r.get("clash"):
            print(f"{'':<{width}}  note: {r['clash']}")


def cmd_show(a) -> None:
    p = find(a.name)
    if p.broken:
        print(f"preset {p.name} cannot be read: {p.problem}", file=sys.stderr)
        print(f"NEXT: fix {p.path}", file=sys.stderr)
        sys.exit(1)
    print(json.dumps(p.config, indent=1))


def cmd_delete(a) -> None:
    lib = library()
    p = lib.get(a.name)
    if p and p.source == "builtin":
        sys.exit(f"{a.name} is a live preset: it comes from ~/.config/hypercube/live-presets.json; remove it there")
    try:
        source = lib.delete(a.name)
    except KeyError:
        sys.exit(f"there is no preset {a.name!r} (hypercube preset list)")
    print(f"deleted preset {a.name} ({'its file' if source == 'file' else 'saved in the control room'})")


def cmd_guide(a) -> None:
    print(GUIDE.read_text().rstrip())


def cmd_check(a) -> None:
    lib = library()
    p = lib.get(a.name)
    if not p:
        out = {"preset": a.name, "source": "?", "path": None, "state": None, "gates": [], "verdict": f"NOT CHECKED: there is no preset {a.name}.",
               "next": "see the presets: hypercube preset list, or save this one: hypercube preset save "
                       f"{a.name} --agent-cmd '<command>' --harness <program> --model <model>",
               "checked": False, "proven": False, "smoke": None, "campaign": None, "stamp": None, "exit": 1}
        _say(a, out)
    if not a.smoke:
        _say(a, check(p, lib))
    if p.broken:   # the paper gates say why; the antechamber is not tried
        out = check(p, lib)
        _say(a, {**out, "gates": out["gates"] + [Gate("acts", "smoke", "skip", "not tried").as_dict()],
                 "verdict": out["verdict"] + " The antechamber was not tried."})
    base = control_base(a.url)
    try:
        started = control("POST", f"/api/presets/{_q(p.name)}/check", {"smoke": True}, url=a.url)
    except (Unreachable, Refused) as e:
        out = check(p, lib)
        if not out["checked"]:
            _say(a, {**out, "gates": out["gates"] + [Gate("acts", "smoke", "skip", "not tried").as_dict()],
                     "verdict": out["verdict"] + " The antechamber was not tried."})
        g = _fail(Gate("acts", "smoke"), str(e), "start the control room in another terminal: hypercube serve (or point --url "
                  f"at it), then: hypercube preset check {p.name} --smoke" if isinstance(e, Unreachable) else
                  f"see why the control room refused, then: hypercube preset check {p.name} --smoke")
        gates = [Gate(x["id"], x["stage"], x["state"], x["detail"], x["next"]) for x in out["gates"]] + [g]
        _say(a, ladder(p, gates, g.next, out["state"], out["stamp"]))
    gates = [Gate(x["id"], x["stage"], x["state"], x["detail"], x["next"]) for x in started["gates"] if x["stage"] == "paper"]
    cid = started.get("campaign")
    if not cid:   # a gate on paper failed: the server did not start it
        _say(a, {**started, "gates": started["gates"] + [Gate("acts", "smoke", "skip", "not tried").as_dict()]
                 if not any(x["id"] == "acts" for x in started["gates"]) else started["gates"]})
    if not a.json:
        print(header(started))
        print("on paper")
        for g in gates:
            print(gate_line(g), flush=True)
        print(f"  ...   one attempt in the antechamber: campaign {cid}, watch it: {base}/#/campaign/{cid}", file=sys.stderr,
              flush=True)
    said = None
    while True:
        got = control("GET", f"/api/presets/{_q(p.name)}/check?campaign={cid}", url=a.url)
        smoke = got.get("smoke") or {}
        if smoke.get("state") == "done":
            break
        if not a.json and smoke.get("status") != said:
            said = smoke.get("status")
            print(f"  ...   the campaign is {said}", file=sys.stderr, flush=True)
        time.sleep(3)
    g = judge_acts(p, smoke, Path(got.get("runs_dir") or settings.runs_dir), base + "/")
    nxt = g.next if g.state == "fail" else f"launch it: hypercube campaign start --preset {p.name}"
    out = ladder(p, gates + [g], nxt, got.get("state") or "", got.get("checked"), smoke, cid)
    if a.json:
        _say(a, out)
    print("in the antechamber")
    print(gate_line(g))
    print(f"NEXT: {out['next']}")
    print(out["verdict"])
    sys.exit(out["exit"])


def _q(name: str) -> str:
    import urllib.parse
    return urllib.parse.quote(name, safe="")


def _say(a, out: dict):
    print(json.dumps(out, indent=1, default=str) if a.json else render(out))
    sys.exit(out["exit"])


def cmd_preset(a, build) -> None:
    if a.action == "save":
        a._given = fill(a)
        return cmd_save(a, build)
    {"list": cmd_list, "show": cmd_show, "check": cmd_check, "delete": cmd_delete, "guide": cmd_guide}[a.action](a)


def register(sub, start: argparse.ArgumentParser, build) -> None:
    """`hypercube preset ...`, and `--preset` on `campaign start` (`start`). Every launch flag of `campaign start`
    gets the default SUPPRESS, so the flags really given can be told from defaults (`fill`); `preset save` takes
    the very same flags. `build` is cli._launch_config."""
    for act in start._actions:
        if act.dest in NOT_LAUNCH or act.default is argparse.SUPPRESS:
            continue
        LAUNCH_DEFAULTS[act.dest] = act.default
        act.default = argparse.SUPPRESS
    start.add_argument("--preset", metavar="NAME", help="start from a saved preset (hypercube preset list); rooms and any "
                       "flag given here override the preset's")
    ps = sub.add_parser("preset", help="a launch saved under a name, and the check that says whether it will work",
                        description="A preset is a `campaign start` command saved under a name: a file in local/presets/ "
                                    "(or HC_PRESETS_DIR), or one saved in the control room's launch bay. `preset check` "
                                    "says gate by gate whether it will work, with one NEXT line (hypercube preset guide).")
    pss = ps.add_subparsers(dest="action", required=True)
    sv = pss.add_parser("save", help="save the flags of `campaign start` under a name, as local/presets/<name>.json")
    sv.add_argument("name", help="the preset's name: letters, digits, dot, dash or underscore, such as pi-local")
    for act in start._actions:
        if act.dest in LAUNCH_DEFAULTS or act.dest == "preset":
            sv._add_action(act)
    pss.add_parser("list", help="every preset: files, saved in the control room, live; with its state").add_argument(
        "--json", action="store_true", help="the same as JSON")
    pss.add_parser("show", help="a preset's launch, as the JSON a preset file holds").add_argument("name")
    ck = pss.add_parser("check", help="the ladder of gates; prints exactly one NEXT line")
    ck.add_argument("name")
    ck.add_argument("--smoke", action="store_true", help="also one attempt in the antechamber (room 0) through the control "
                    "room, which must be running: the gate `acts` passes when the subject ran at least one command")
    ck.add_argument("--json", action="store_true", help="the same as one JSON object")
    ck.add_argument("--url", help="the control room's address (default http://127.0.0.1:7480, or HC_CONTROL_URL)")
    pss.add_parser("delete", help="remove a preset (a file and its stamp, or one saved in the control room)").add_argument("name")
    pss.add_parser("guide", help="the short guide to presets, with an example file")
    ps.set_defaults(fn=lambda a: cmd_preset(a, build))
