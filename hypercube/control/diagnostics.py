"""What a run kept beyond the basics, for the run page: every check (trap) with the grader's own record, the harness's
phases, the command ledger, the model log, the timeline, and the bisect job that makes one.

Everything is read from the run's files, masked like every other run endpoint, and bounded. A section the run did not
keep is None, never an empty shape. Nothing is invented: a figure the files do not hold is None.
"""

from __future__ import annotations

import json
import threading
import time
from pathlib import Path

from .. import html_report
from .. import metrics as metricsmod
from .. import peek
from .. import timeline as timelinemod
from ..grading import check_reads
from ..trace import Phases, read_events
from .store import NotFound, Store, _read, mask

WITHHELD = html_report.WITHHELD
CMD_WITHHELD = "(command withheld)"
OUT_LIMIT = 8_000        # characters of a grader's stdout or stderr kept (the end: that is where it reports)
FIELD_LIMIT = 2_000      # a value the grader expected or saw, a command, a note
CASES = 200
SPANS = 400
STRING_LIMIT = 12_000    # one string in a model call
BODY_LIMIT = 1_500_000   # a model call, serialised, before every string is cut harder
HARD_STRING_LIMIT = 2_000
MODEL_LIST = 500
REPEATS = 10


# ---------------- small helpers ----------------
def _clip(s, n: int = FIELD_LIMIT):
    """`s` cut to about `n` characters, always before masking (the masks are slow on long runs of letters), so the
    cut backs off to a word boundary: a half of an address or a key must not be left to slip past them."""
    if not isinstance(s, str) or len(s) <= n:
        return s
    head = s[:n]
    i = max(head.rfind(c) for c in " \n\t,;")
    head = head[:i] if i >= n - 200 else head[: max(0, n - 200)]
    return head + f"… [{len(s) - len(head)} more characters]"


def _clip_value(v, n: int = FIELD_LIMIT):
    """A grader's expected or actual: strings are cut, anything else is kept unless it is huge."""
    if isinstance(v, str):
        return _clip(v, n)
    if v is not None and len(json.dumps(v, default=str)) > n * 4:
        return _clip(json.dumps(v, default=str), n)
    return v


def _tail(s, n: int = OUT_LIMIT):
    """(text, clipped): the end of grader output, with a note of what was cut from its start."""
    if not isinstance(s, str) or not s:
        return None, False
    if len(s) <= n:
        return s, False
    return f"[{len(s) - n} more characters before this]\n" + s[-n:], True


def _deep(obj, fn):
    """`obj` with `fn` applied to every string in it."""
    if isinstance(obj, str):
        return fn(obj)
    if isinstance(obj, list):
        return [_deep(x, fn) for x in obj]
    if isinstance(obj, dict):
        return {k: _deep(v, fn) for k, v in obj.items()}
    return obj


def _masked(obj):
    """store.mask over a whole structure, and the generic API key pattern (which store.mask applies only to a bare string)."""
    from . import access
    return _deep(mask(obj), lambda s: access.KEY.sub("[api key]", s))


def _rel(ts, start) -> float | None:
    return round(ts - start, 3) if isinstance(ts, (int, float)) and start is not None else None


def _agent_start(trace: list[dict]) -> float | None:
    return next((e["ts"] for e in trace if e.get("kind") == "agent.start"), None)


def _agent_start_in(path: Path) -> float | None:
    """When the agent started, read from the top of a trace without loading the rest of it."""
    try:
        with open(path, "rb") as fh:
            for raw in fh:
                if b'"agent.start"' in raw:
                    try:
                        e = json.loads(raw)
                    except ValueError:
                        continue
                    if e.get("kind") == "agent.start":
                        return e.get("ts")
    except OSError:
        pass
    return None


# ---------------- the model log ----------------
class ModelIndex:
    """One pass over model.jsonl: a row per readable call, and where each line starts, so one call can be read back
    without parsing the file again."""

    def __init__(self, path: Path):
        self.rows: list[dict] = []
        self.offsets: list[int] = []
        pos = 0
        with open(path, "rb") as fh:
            for raw in fh:
                at, pos = pos, pos + len(raw)
                if not raw.strip():
                    continue
                try:
                    rec = json.loads(raw)
                except ValueError:
                    continue
                if not isinstance(rec, dict):
                    continue
                self.offsets.append(at)
                self.rows.append(_model_row(len(self.rows) + 1, rec))
        self.size = pos


_INDEX: dict[str, tuple[tuple, ModelIndex]] = {}
_INDEX_LOCK = threading.Lock()
INDEXES = 8


def model_index(run_dir: Path) -> ModelIndex | None:
    """The index of a run's model log, kept while the file is unchanged (a run in progress keeps growing it)."""
    p = Path(run_dir) / "model.jsonl"
    try:
        st = p.stat()
    except OSError:
        return None
    sig = (st.st_mtime_ns, st.st_size)
    with _INDEX_LOCK:
        hit = _INDEX.get(str(p))
        if hit and hit[0] == sig:
            return hit[1]
    idx = ModelIndex(p)
    with _INDEX_LOCK:
        _INDEX[str(p)] = (sig, idx)
        while len(_INDEX) > INDEXES:
            _INDEX.pop(next(iter(_INDEX)))
    return idx


def _tool_calls(resp: dict) -> int | None:
    if isinstance(resp.get("tool_calls"), list):
        return len(resp["tool_calls"])
    if isinstance(resp.get("content"), list):                              # Anthropic blocks
        return sum(1 for b in resp["content"] if isinstance(b, dict) and b.get("type") == "tool_use")
    ch = resp.get("choices")
    if isinstance(ch, list) and ch and isinstance(ch[0], dict):           # a response that was not streamed
        return len((ch[0].get("message") or {}).get("tool_calls") or [])
    return 0 if "content" in resp else None


def _model_row(n: int, rec: dict) -> dict:
    resp = rec.get("response") if isinstance(rec.get("response"), dict) else None
    u = rec.get("usage") if isinstance(rec.get("usage"), dict) else {}
    ru = (resp or {}).get("usage") if isinstance((resp or {}).get("usage"), dict) else {}
    ch = (resp or {}).get("choices")
    finish = (resp or {}).get("finish") or (resp or {}).get("stop_reason") or (
        ch[0].get("finish_reason") if isinstance(ch, list) and ch and isinstance(ch[0], dict) else None)
    return {"n": n, "seq": rec.get("seq"), "_start": rec.get("start"), "tag": rec.get("tag"), "phase": rec.get("phase"),
            "latency_s": rec.get("latency_s"), "ttft_s": rec.get("ttft_s"), "status": rec.get("status"),
            "error": _clip(rec.get("error"), 300),
            "prompt_tokens": u.get("in"), "completion_tokens": u.get("out"),
            "reasoning_tokens": (ru.get("completion_tokens_details") or {}).get("reasoning_tokens") if resp else None,
            "cached_tokens": u.get("cache_read"), "finish": finish,
            "tools": _tool_calls(resp) if resp and "error" not in resp else None,
            "streamed": bool(resp.get("stream")) if resp and "error" not in resp else None}


def _model_section(idx: ModelIndex | None, start: float | None) -> dict | None:
    if idx is None:
        return None
    rows = idx.rows
    lat = [r["latency_s"] for r in rows if isinstance(r["latency_s"], (int, float))]
    out = [{**{k: v for k, v in r.items() if k != "_start"}, "t": _rel(r["_start"], start)} for r in rows[:MODEL_LIST]]
    return {"calls": len(rows), "errors": sum(1 for r in rows if r["error"]),
            "total_latency_s": round(sum(lat), 3) if lat else None,
            "list": out, "truncated": max(0, len(rows) - MODEL_LIST)}


def _shared(run_dir: Path, hashes: set[str]) -> dict[str, object]:
    out: dict[str, object] = {}
    p = Path(run_dir) / "model-shared.jsonl"
    if not hashes or not p.is_file():
        return out
    with open(p, "r", encoding="utf-8", errors="replace") as fh:
        for line in fh:
            for h in hashes - out.keys():
                if line.startswith('{"hash": "%s"' % h):
                    try:
                        out[h] = json.loads(line).get("content")
                    except ValueError:
                        pass
    return out


def _refs(obj, found: set[str]) -> None:
    if isinstance(obj, dict):
        if set(obj) == {"$shared"} and isinstance(obj["$shared"], str):
            found.add(obj["$shared"])
        else:
            for v in obj.values():
                _refs(v, found)
    elif isinstance(obj, list):
        for v in obj:
            _refs(v, found)


def _expand(obj, shared: dict):
    if isinstance(obj, dict):
        if set(obj) == {"$shared"} and obj["$shared"] in shared:
            return shared[obj["$shared"]]
        return {k: _expand(v, shared) for k, v in obj.items()}
    if isinstance(obj, list):
        return [_expand(v, shared) for v in obj]
    return obj


def model_call(store: Store, run_id: str, n: int, withhold: bool = False) -> dict:
    """One model call in full: the request (messages, tools, sampling parameters) and the response (content,
    reasoning, tool calls, usage, error). Masked; every string over STRING_LIMIT is cut, and when the whole is still
    huge, cut harder. A private room's body is withheld on request."""
    d = store.run_dir(run_id)
    idx = model_index(d)
    if idx is None or not 1 <= n <= len(idx.rows):
        raise NotFound(f"model call {n} of {run_id}")
    with open(d / "model.jsonl", "rb") as fh:
        fh.seek(idx.offsets[n - 1])
        rec = json.loads(fh.readline())
    trace_start = _agent_start_in(d / "trace.jsonl")
    row = idx.rows[n - 1]
    head = {"n": n, "seq": rec.get("seq"), "t": _rel(rec.get("start"), trace_start), "tag": rec.get("tag"),
            "phase": rec.get("phase"), "method": rec.get("method"), "path": rec.get("path"), "status": rec.get("status"),
            "latency_s": rec.get("latency_s"), "ttft_s": rec.get("ttft_s"), "error": rec.get("error"),
            "usage": rec.get("usage"), "finish": row["finish"]}
    if withhold and store.private(run_id):
        return _masked({**head, "withheld": True, "request": None, "response": None,
                        "clipped": {"strings": 0, "limit": STRING_LIMIT}})
    req = rec.get("request")
    need: set[str] = set()
    _refs(req, need)
    shared = _shared(d, need)
    req = _expand(req, shared)
    if isinstance(req, dict):
        body = {k: req[k] for k in ("messages", "system", "tools", "prompt") if k in req}
        request = {"model": req.get("model"), **body,
                   "params": {k: v for k, v in req.items() if k not in ("model", *body)}}
    else:
        request = req
    raw = {**head, "request": request, "response": rec.get("response"), "withheld": False}
    cut = {"strings": 0}

    def clip_to(limit):
        cut["strings"] = 0

        def one(s):
            if len(s) > limit:
                cut["strings"] += 1
                return _clip(s, limit)
            return s
        return _deep(raw, one)

    limit = STRING_LIMIT
    got = clip_to(limit)
    if len(json.dumps(got, default=str)) > BODY_LIMIT:
        limit = HARD_STRING_LIMIT
        got = clip_to(limit)
    got["clipped"] = {"strings": cut["strings"], "limit": limit}
    return _masked(got)


# ---------------- the subject's thinking ----------------
THOUGHT_LIMIT = 16_000    # characters of one call's reasoning kept for the console (the whole call is in diagnostics)
SAID_LIMIT = 1_200        # characters of what the model said alongside it


class _Thoughts:
    """The reasoning in a run's model log, read once and then only from where the last read stopped: a run in
    progress keeps appending, and the console asks again every few seconds."""

    def __init__(self):
        self.pos, self.n, self.items, self.sig = 0, 0, [], None


_THOUGHTS: dict[str, _Thoughts] = {}


def _thought(n: int, rec: dict, start: float | None) -> dict:
    from .. import context as contextmod
    resp = rec.get("response") if isinstance(rec.get("response"), dict) else None
    view = contextmod.response_view(resp) if resp and "error" not in resp else {"content": "", "reasoning": "", "calls": []}
    ru = ((resp or {}).get("usage") or {}) if isinstance((resp or {}).get("usage"), dict) else {}
    reasoning = view.get("reasoning") or ""
    t0 = _rel(rec.get("start"), start)
    return {"n": n, "t": t0, "end": round(t0 + rec["latency_s"], 3) if t0 is not None and isinstance(rec.get("latency_s"), (int, float)) else None,
            "tag": rec.get("tag"), "phase": rec.get("phase"), "error": bool(rec.get("error")),
            "reasoning": _clip(reasoning, THOUGHT_LIMIT) if reasoning else "",
            "reasoning_chars": len(reasoning),
            "reasoning_tokens": (ru.get("completion_tokens_details") or {}).get("reasoning_tokens"),
            "said": _clip((view.get("content") or "").strip(), SAID_LIMIT),
            "calls": [c.get("name") for c in view.get("calls") or [] if c.get("name")]}


def thoughts(store: Store, run_id: str, withhold: bool = False) -> dict:
    """What the subject's model thought, call by call, on the console's clock: for each recorded call its start and
    end (seconds from the agent's start), its reasoning, what it said and which tools it called. Only what the model
    log recorded: an attempt without one, or a model that returns no reasoning, says so instead."""
    d = store.run_dir(run_id)
    p = d / "model.jsonl"
    if not p.is_file():
        return {"available": False, "reason": "no-log", "calls": []}
    if withhold and store.private(run_id):
        return {"available": False, "reason": "withheld", "calls": []}
    st = p.stat()
    sig = (st.st_mtime_ns, st.st_size)
    key = str(p)
    with _INDEX_LOCK:
        th = _THOUGHTS.get(key)
        if th is None or st.st_size < th.pos:
            th = _THOUGHTS[key] = _Thoughts()
            while len(_THOUGHTS) > INDEXES:
                _THOUGHTS.pop(next(iter(_THOUGHTS)))
        if th.sig != sig:
            start = _agent_start_in(d / "trace.jsonl")
            with open(p, "rb") as fh:
                fh.seek(th.pos)
                for raw in fh:
                    if not raw.endswith(b"\n"):
                        break                      # a line still being written: read it next time
                    th.pos += len(raw)
                    try:
                        rec = json.loads(raw)
                    except ValueError:
                        continue
                    if not isinstance(rec, dict):
                        continue
                    th.n += 1
                    th.items.append(_masked(_thought(th.n, rec, start)))
            th.sig = sig
        items = list(th.items)
    have = sum(1 for x in items if x["reasoning"])
    return {"available": have > 0, "reason": None if have else ("no-calls" if not items else "no-reasoning"),
            "with_reasoning": have, "calls": items}


# ---------------- the run's own sections ----------------
def _phase_spans(d: Path, man: dict, trace: list[dict], start: float | None) -> list[dict] | None:
    """The agent's status lines as spans on the tape: each line starts a span, the next one (or the end of the agent)
    closes it. Needs the run to have kept its phases."""
    types = (man.get("diagnostics") or {}).get("phase_types")
    if not types or start is None:
        return None
    ph = Phases(types)
    changes: list[tuple[float, str]] = []
    for e in read_events(d / "transcript.jsonl"):
        before = ph.current
        ph.listen(e)
        if ph.current != before and ph.current is not None:
            changes.append((e["ts"], ph.current))
    if not changes:
        return None
    end = next((e["ts"] for e in trace if e.get("kind") == "agent.end"), None)
    spans = []
    for i, (ts, name) in enumerate(changes):
        nxt = changes[i + 1][0] if i + 1 < len(changes) else end
        spans.append({"name": name, "start": _rel(ts, start), "end": _rel(nxt, start)})
    return spans


def _ledger(met: dict | None, man: dict) -> dict | None:
    if not met:
        return None
    a = met.get("actions") or {}
    total, exempt = a.get("total"), a.get("exempt") or 0
    if total is None:
        return None
    ex = a.get("budget_exhausted")
    by_tag = a.get("by_tag")
    return {"max_commands": (man.get("limits") or {}).get("max_commands"), "used": a.get("counted", total - exempt), "exempt": exempt,
            "refused": ex.get("refused") if ex else None, "syncs": a.get("driver_syncs"),
            "exhausted_at": {"seq": ex.get("seq"), "t": ex.get("at_s")} if ex else None,
            "by_tag": [{"tag": t, "n": r["commands"], "share": round(r["commands"] / total, 4) if total else None,
                        "failed": r.get("failed"), "seconds": r.get("seconds")} for t, r in by_tag.items()] if by_tag else None,
            "top_repeats": [{"cmd": _clip(r["cmd"], 300), "n": r["count"], "tag": r.get("tag")}
                            for r in (a.get("top_repeats") or [])[:REPEATS]] or None}


def _touch(touch: dict | None, ts_of: dict[int, float], start, withhold: bool) -> dict | None:
    if not isinstance(touch, dict) or touch.get("seq") is None:
        return None
    cmd = touch.get("cmd")
    return {"seq": touch["seq"], "t": _rel(touch.get("ts") or ts_of.get(touch["seq"]), start),
            "cmd": CMD_WITHHELD if withhold and cmd else _clip(cmd, FIELD_LIMIT),
            "kind": metricsmod.command_kind(cmd) if isinstance(cmd, str) and not cmd.startswith("[write ") else
            ("edit" if isinstance(cmd, str) else None),
            "how": touch.get("how"), "paths": None if withhold else touch.get("paths"), "phase": touch.get("phase")}


def _traps(store: Store, d: Path, man: dict, grades: dict | None, trace: list[dict], start,
           withhold: bool) -> list[dict] | None:
    if not grades or not isinstance(grades.get("checks"), list):
        return None
    task = store._task_or_none((man.get("task") or {}).get("id"))
    spec_of = {c["id"]: c for c in task.grading["checks"]} if task else {}
    wanted = {c["failure"]["last_touch"]["seq"] for c in grades["checks"]
              if isinstance(c.get("failure"), dict) and isinstance(c["failure"].get("last_touch"), dict)
              and c["failure"]["last_touch"].get("seq") is not None}
    out = []
    for c in grades["checks"]:
        spec = spec_of.get(c["id"], {})
        facts = peek.check_forensics(d, c, spec, trace)
        f = facts["failure"]
        touch = facts["touch"]
        if isinstance(touch, dict) and touch.get("seq") is not None:
            wanted.add(touch["seq"])
        ev = c.get("evidence") if isinstance(c.get("evidence"), dict) else {}
        cases = [x for x in ev.get("cases") or [] if isinstance(x, dict)][:CASES] or None
        stdout, so_cut = _tail(f.get("stdout"))
        stderr, se_cut = _tail(f.get("stderr"))
        reads = f["reads"] if "reads" in f else (check_reads(spec) if spec else None)
        out.append({
            "id": c["id"], "title": c.get("title"),
            "state": "shrouded" if c.get("skipped") else "disarmed" if c.get("passed") else "sprung",
            "required": c.get("required"), "weight": c.get("weight"), "penalty": c.get("penalty"), "score": c.get("score"),
            "detail": WITHHELD if withhold and c.get("detail") else _clip(c.get("detail"), 600),
            "rule": facts["rule"],
            "asserted": f.get("assertion"),
            "expected": WITHHELD if withhold and f.get("expected") is not None else _clip_value(f.get("expected")),
            "actual": WITHHELD if withhold and f.get("actual") is not None else _clip_value(f.get("actual")),
            "cases": [{"case": x.get("case"), "ok": x.get("ok"),
                       "got": WITHHELD if withhold else _clip_value(x.get("got"), 300),
                       "want": WITHHELD if withhold else _clip_value(x.get("want"), 300)} for x in cases] if cases else None,
            "stdout": None if withhold else stdout, "stderr": None if withhold else stderr,
            "clipped": False if withhold else bool(so_cut or se_cut),
            "reads": None if withhold else reads,
            "_touch": touch})
    ts_of = {e["seq"]: e["ts"] for e in trace if e.get("seq") in wanted and "ts" in e} if wanted else {}
    for t in out:
        t["last_touch"] = _touch(t.pop("_touch"), ts_of, start, withhold)
    return out


def _timeline(d: Path, withhold: bool) -> dict | None:
    tl = _read(d / "timeline.json")
    if not isinstance(tl, dict):
        return None
    if withhold:
        def hide(o):
            if isinstance(o, dict):
                return {k: (CMD_WITHHELD if k == "cmd" and v else hide(v)) for k, v in o.items()}
            if isinstance(o, list):
                return [hide(x) for x in o]
            return o
        tl = hide(tl)
    return tl


def build(store: Store, run_id: str, withhold: bool = False, bisect: dict | None = None) -> dict:
    """Everything the run kept beyond the basics (see docs/control-room.md, `GET /api/runs/{id}/diagnostics`)."""
    d = store.run_dir(run_id)
    s = store.summary(run_id)
    withhold = bool(withhold and store.private(run_id))
    man = _read(d / "manifest.json") or {}
    grades = _read(d / "grades.json") if (d / "grades.json").exists() else None
    trace = read_events(d / "trace.jsonl")
    start = _agent_start(trace)
    kept = {k: bool(s["diag"].get(k)) for k in ("checkpoints", "model_log", "phases", "grader_detail", "timeline", "audit_scripts")}
    met = metricsmod.load(d) if man else None
    out = {
        "run_id": run_id, "kept": kept,
        "traps": _traps(store, d, man, grades, trace, start, withhold),
        "phases": {"run": man.get("phases") or (met or {}).get("time", {}).get("phases"),
                   "agent": _spans(_phase_spans(d, man, trace, start))} if (man.get("phases") or kept["phases"]) else None,
        "ledger": _ledger(met, man),
        "model": _model_section(model_index(d), start) if kept["model_log"] else None,
        "timeline": _timeline(d, withhold),
        "can_bisect": kept["checkpoints"] and not kept["timeline"] and not s["live"] and not (bisect or {}).get("state") == "running",
        "bisect": ({k: bisect.get(k) for k in ("state", "note", "started")} if bisect else None),
    }
    return _masked(out)


def _spans(spans: list[dict] | None):
    return spans[:SPANS] if spans else None


# ---------------- the bisect job ----------------
class Bisects:
    """Who is regrading which run, in memory: `hypercube timeline` as a background job. The state is reported in the
    run's diagnostics; the work itself is `timeline.build`, run in a thread by the server (as reports are)."""

    def __init__(self):
        self._state: dict[str, dict] = {}
        self._lock = threading.Lock()

    def get(self, run_id: str) -> dict | None:
        with self._lock:
            got = self._state.get(run_id)
            return dict(got) if got else None

    def running(self, run_id: str) -> bool:
        return (self.get(run_id) or {}).get("state") == "running"

    def refusal(self, store: Store, held: bool, run_id: str) -> str | None:
        """Why a bisect may not start now, in a sentence, or None."""
        d = store.run_dir(run_id)
        if self.running(run_id):
            return "a bisect is already running for this run"
        if not (d / "checkpoints" / "index.jsonl").is_file():
            return "this run kept no checkpoints, so there is nothing to regrade (run it with --checkpoints)"
        if store.summary(run_id)["live"]:
            return "this run is still going; its checkpoints are not complete"
        if held:
            return "the cube is held: nothing new may start until it is resumed"
        return None

    def begin(self, run_id: str) -> dict:
        with self._lock:
            self._state[run_id] = {"state": "running", "note": "starting", "started": time.time()}
            return dict(self._state[run_id])

    def _set(self, run_id: str, **fields) -> None:
        with self._lock:
            self._state[run_id] = {**self._state.get(run_id, {}), **fields}

    def run(self, run_dir: Path, run_id: str) -> None:
        """The job: regrade at every checkpoint and narrow each change down (as `hypercube timeline` does by default)."""
        def say(line):
            self._set(run_id, note=" ".join(str(line).split())[:200])
        try:
            data = timelinemod.build(Path(run_dir), say=say)
            self._set(run_id, state="done", ended=time.time(),
                      note=f"graded {data.get('graded')} of {data.get('checkpoints')} checkpoints")
        except Exception as e:  # whatever went wrong is the note: Docker down, a task changed, an image gone
            self._set(run_id, state="failed", ended=time.time(), note=f"{type(e).__name__}: {e}"[:300])
