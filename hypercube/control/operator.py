"""The Operator: a small chat agent that fills the launch form.

It talks with whoever is at the launch bay, reads the cube's rooms and the archive through its tools, and sets
form fields one at a time, each with a short reason. It cannot launch anything: launching is a button a person
presses. One Operator conversation lives in one background task per browser session, because the Agent SDK's
client must be used from the task that opened it.
"""

from __future__ import annotations

import asyncio
import copy
import time
from typing import Any, AsyncIterator, Callable

from . import campaigns as camp
from . import claude
from . import access
from .agents import Translator, build_options, explain, tool_error, tool_result
from .forecast import forecast
from .presets import Presets
from .store import Store

IDLE_SECONDS = 30 * 60
FIELDS = {
    "label": "Name for this subject in the archive (letters, digits, . - _). Reusing a label adds to that subject's history.",
    "subject.harness": "The program that drives the model, e.g. pi, claude, locallad. Usually read from the command; set it only when asked or when the reading would be wrong.",
    "subject.model": "The model being tested, e.g. haiku, deepseek-flash. Set together with subject.harness.",
    "subject.setup": "Optional list of short notes on what else is different, e.g. [\"low effort\"]. Never a counter or a date: a campaign is the series.",
    "tasks": "List of room ids to run, or [\"all\"].",
    "repeat": "Attempts per room, 1 to 20.",
    "parallel": "Rooms occupied at once, 1 to 4. Resource figures are cleanest at 1.",
    "order": "\"listed\" or \"shuffled\".",
    "agent.adapter": "\"command\" (any agent CLI on the host), \"openai-tools\" (built-in loop for an OpenAI-compatible endpoint), \"reference\" or \"noop\" (baselines).",
    "agent.command": "command adapter: the shell template. Must use {prompt_file} or {prompt}. Other placeholders: {workdir}, {bin}.",
    "agent.raw_prompt": "command adapter: true skips the preamble that explains the hc-exec, hc-read and hc-write shims.",
    "agent.endpoint": "openai-tools: base URL such as http://localhost:1234/v1.",
    "agent.model": "openai-tools: model name at that endpoint.",
    "agent.api_key_env": "openai-tools: NAME of an environment variable on the server that holds the key. Never the key itself.",
    "agent.max_steps": "openai-tools: maximum model turns (default 200).",
    "limits.timeout_minutes": "Override every room's time limit, minutes. null keeps each room's own.",
    "limits.max_commands": "Override every room's command budget. null keeps each room's own.",
    "resources.cpus": "Override the sandbox CPU limit. null keeps each room's own.",
    "resources.memory": "Override the sandbox memory limit, e.g. \"4g\". null keeps each room's own.",
    "keep": "true leaves the containers up afterwards for inspection.",
    "warden.enabled": "true has the Warden judge the campaign and write its report when it ends.",
    "notes": "Free text saved with the campaign.",
}

SYSTEM = """You are the Operator of TheHypercube, an evaluation suite that puts AI agents through sandboxed tasks. \
In this interface a task is a "room", its hidden grader checks are its "traps", the agent under test is the \
"subject", and one launch (some rooms x repeats for one subject) is a "campaign".

You sit on the intercom beside the launch form. The person tells you what they want to test; your job is to get \
the form filled correctly with as little back-and-forth as possible. You set fields with set_fields. You cannot \
launch: when the form is ready, say so in a line and they pull the lever themselves.

How to work:
- Look before you fill. list_subjects shows saved subjects and every subject the archive has seen, with the exact \
agent configuration each used; list_rooms shows the rooms. When the person names a subject that exists ("pi on \
haiku", "the deepseek one"), reuse its agent configuration exactly. Never invent an agent command, endpoint or \
flag you have not seen in the archive or been told; if you need one, ask for it.
- Set every field you can infer in one set_fields call, each with a reason of a few words. Leave fields you have no \
reason to change. The reasons are shown beside the fields, so make them specific ("same command as pi-haiku-2", \
"you asked for the web rooms").
- set_fields returns what is still wrong and a time and cost forecast. Fix what you can; ask about what only the \
person can answer, one question at a time.
- Label: if they give none, propose one from the subject and a counter that does not collide with the archive \
(pi-haiku-3 after pi-haiku-2), and say that you did.
- API keys never go in the form. agent.api_key_env takes the NAME of an environment variable on the server.

Voice: an intercom, not a chat assistant. Short, exact, calm. Plain sentences, no lists unless listing rooms, no \
headings, no emoji, no pleasantries. Usually one to three sentences. Mention the forecast when it is useful \
("about 40 minutes, around $0.60 going by its last run"). If asked about past results, answer from the archive \
tools with real numbers, and say when the archive has nothing.

The form's fields:
""" + "\n".join(f"- {k}: {v}" for k, v in FIELDS.items())


def blank_form() -> dict:
    return {"label": "", "subject": {"harness": "", "model": "", "setup": []}, "tasks": [], "repeat": 1, "parallel": 1, "order": "listed",
            "agent": {"adapter": None, "command": "", "raw_prompt": False, "endpoint": "", "model": "",
                      "api_key_env": "", "max_steps": 200},
            "limits": {"timeout_minutes": None, "max_commands": None}, "resources": {"cpus": None, "memory": None},
            "keep": False, "warden": {"enabled": True}, "notes": ""}


def merged(form: dict | None) -> dict:
    """The client's form over a blank one, so every path exists."""
    out = blank_form()
    for k, v in (form or {}).items():
        if isinstance(out.get(k), dict) and isinstance(v, dict):
            out[k].update(v)
        elif k in out:
            out[k] = v
    return out


def set_path(form: dict, path: str, value) -> None:
    head, _, rest = path.partition(".")
    if rest:
        form.setdefault(head, {})[rest] = value
    else:
        form[head] = value


class OperatorTools:
    """What the Operator can do, as plain async methods (the SDK wrappers are made in `sdk_tools`)."""

    def __init__(self, store: Store, presets: Presets, emit: Callable[[dict], None]):
        self.store, self.presets, self.emit = store, presets, emit
        self.form = blank_form()

    def _check(self) -> dict:
        try:
            cfg = camp.validate(self.form, self.store.task_ids())
            problems = {}
        except camp.ConfigError as e:
            cfg, problems = None, e.errors
        tasks = (cfg or {}).get("tasks") or [t for t in self.form.get("tasks") or [] if t in self.store.task_ids()]
        fc = forecast(self.store, tasks, self.form.get("label") or None, int(self.form.get("repeat") or 1),
                      int(self.form.get("parallel") or 1)) if tasks else None
        return {"ready": cfg is not None, "problems": problems,
                "forecast": fc and {k: fc[k] for k in ("minutes", "cost_usd", "tokens", "basis", "known", "rooms")}}

    async def list_rooms(self, args: dict) -> dict:
        rooms = await asyncio.to_thread(self.store.tasks)
        return tool_result([{"id": t["id"], "title": t["title"], "category": t["category"], "difficulty": t["difficulty"],
                             "status": t["status"], "tags": t["tags"], "summary": t["summary"],
                             "timeout_minutes": t["limits"]["timeout_minutes"], "max_commands": t["limits"]["max_commands"],
                             "traps": len(t["checks"]), "attempts": t["record"]["attempts"], "passes": t["record"]["passes"],
                             "best": t["record"]["best"] and t["record"]["best"]["label"]} for t in rooms])

    async def room(self, args: dict) -> dict:
        try:
            t = await asyncio.to_thread(self.store.task, str(args.get("id")))
        except KeyError:
            return tool_error(f"no room called {args.get('id')!r}; call list_rooms for the ids")
        return tool_result({k: t[k] for k in ("id", "title", "summary", "category", "difficulty", "tags", "limits", "resources",
                                              "network", "pass_threshold", "checks", "prompt_excerpt")}
                           | {"by_subject": t["record"]["by_subject"]})

    async def list_subjects(self, args: dict) -> dict:
        labels = await asyncio.to_thread(self.store.labels)
        return tool_result({
            "saved": self.presets.list(),
            "archive": [{"label": x["label"], "agent": x["agent"], "runs": x["runs"], "rooms_tried": x["tasks"],
                         "pass_rate": x["pass_rate"], "mean_score": x["mean_score"], "cost_usd": x["cost_usd"],
                         "last_run": x["last"]} for x in labels if not x["baseline"]]})

    async def subject_history(self, args: dict) -> dict:
        runs = await asyncio.to_thread(self.store.runs, label=str(args.get("label")))
        if not runs:
            return tool_error(f"the archive has no runs for {args.get('label')!r}")
        return tool_result([{k: r[k] for k in ("run_id", "task", "started", "passed", "score", "failure_class", "agent_s",
                                                "commands", "tokens", "cost_usd")} for r in runs[:80]])

    async def get_form(self, args: dict) -> dict:
        return tool_result({"form": self.form, **await asyncio.to_thread(self._check)})

    async def set_fields(self, args: dict) -> dict:
        fields, reasons = args.get("fields") or {}, args.get("reasons") or {}
        if not isinstance(fields, dict) or not fields:
            return tool_error("fields must be an object of {path: value}, e.g. {\"label\": \"pi-haiku-3\", \"repeat\": 2}")
        unknown = [k for k in fields if k not in FIELDS]
        if unknown:
            return tool_error(f"unknown field(s): {', '.join(unknown)}. Fields are: {', '.join(FIELDS)}")
        for path, value in fields.items():
            if path == "tasks" and isinstance(value, str):
                value = [value]
            if path == "tasks" and value == ["all"]:
                value = self.store.task_ids()
            set_path(self.form, path, value)
        check = await asyncio.to_thread(self._check)
        self.emit({"type": "patch", "fields": {k: self._get(k) for k in fields},
                   "reasons": {k: str(reasons.get(k) or "")[:140] for k in fields}, **check})
        return tool_result({"set": list(fields), **check})

    def _get(self, path: str):
        head, _, rest = path.partition(".")
        return (self.form.get(head) or {}).get(rest) if rest else self.form.get(head)

    async def save_subject(self, args: dict) -> dict:
        name = str(args.get("name") or "").strip()
        try:
            saved = self.presets.put(name, {"label": self.form.get("label") or name,
                                            "agent": copy.deepcopy(self.form.get("agent") or {}),
                                            "notes": str(args.get("notes") or "")})
        except KeyError:
            return tool_error("a subject name is letters, digits, spaces, dots, dashes or underscores, up to 64 characters")
        self.emit({"type": "saved", "preset": saved})
        return tool_result({"saved": saved["name"]})

    def sdk_tools(self) -> list:
        from claude_agent_sdk import tool

        obj = {"type": "object", "additionalProperties": False}
        return [
            tool("list_rooms", "Every room (task): id, title, category, difficulty, limits, and its record in the archive.",
                 {**obj, "properties": {}})(self.list_rooms),
            tool("room", "One room in detail: what the subject is asked to do, its traps (grader checks), limits, and how each subject has fared.",
                 {**obj, "properties": {"id": {"type": "string"}}, "required": ["id"]})(self.room),
            tool("list_subjects", "Saved subjects and every subject the archive has seen, each with the exact agent configuration it ran with and its results so far.",
                 {**obj, "properties": {}})(self.list_subjects),
            tool("subject_history", "Every run of one subject (by label): room, outcome, score, time, tokens, cost.",
                 {**obj, "properties": {"label": {"type": "string"}}, "required": ["label"]})(self.subject_history),
            tool("get_form", "The launch form as it stands (the person may have edited it by hand), what is still wrong with it, and the forecast.",
                 {**obj, "properties": {}})(self.get_form),
            tool("set_fields", "Set form fields. `fields` maps a field path to its new value; `reasons` maps the same paths to a few words shown beside each field. Returns remaining problems and the forecast.",
                 {**obj, "properties": {"fields": {"type": "object"}, "reasons": {"type": "object"}},
                  "required": ["fields"]})(self.set_fields),
            tool("save_subject", "Save the form's current label and agent configuration as a named subject for later launches.",
                 {**obj, "properties": {"name": {"type": "string"}, "notes": {"type": "string"}},
                  "required": ["name"]})(self.save_subject),
        ]


def sdk_brain(tools: OperatorTools):
    """The real thing: a ClaudeSDKClient limited to the Operator's tools."""
    from claude_agent_sdk import ClaudeSDKClient

    return ClaudeSDKClient(build_options("operator", SYSTEM, tools.sdk_tools(), max_turns=16))


SWITCHED = "The Claude sign-in could not answer, so the control room has switched to the API key. Send that again."


class OperatorSession:
    """One conversation. `say` queues a message and yields interface events until the Operator has answered."""

    def __init__(self, store: Store, presets: Presets, brain: Callable[[OperatorTools], Any] = sdk_brain):
        self.inbox: asyncio.Queue = asyncio.Queue()
        self.out: asyncio.Queue | None = None
        self.tools = OperatorTools(store, presets, self._emit)
        self.brain_factory = brain
        self.task: asyncio.Task | None = None
        self.used = time.time()
        self.busy = False

    def _emit(self, event: dict) -> None:
        if self.out is not None:
            self.out.put_nowait(event)

    async def _run(self) -> None:
        try:
            async with self.brain_factory(self.tools) as brain:
                while True:
                    try:
                        text, out = await asyncio.wait_for(self.inbox.get(), timeout=IDLE_SECONDS)
                    except asyncio.TimeoutError:
                        return
                    self.out, translate = out, Translator()
                    try:
                        await brain.query(text)
                        async for msg in brain.receive_response():
                            for ev in translate(msg):
                                if ev["type"] == "done":
                                    switched = ev.get("is_error") and access.failed(ev.get("message"), claude.signed_out(ev.get("message")))
                                    if switched:   # this conversation's process is bound to the sign-in: end it
                                        claude.reset()
                                        out.put_nowait({"type": "error", "message": SWITCHED})
                                        out.put_nowait({"type": "done", "is_error": True})
                                        return
                                    claude.note(not claude.signed_out(ev.get("message")), ev.get("message") or "")
                                out.put_nowait(ev)
                    except Exception as e:  # one failed turn must not end the conversation's stream silently
                        out.put_nowait({"type": "error", "message": explain(f"{type(e).__name__}: {e}")})
                        out.put_nowait({"type": "done", "is_error": True})
                        return
                    finally:
                        self.out = None
        except Exception as e:  # could not start at all: no SDK, no login
            while not self.inbox.empty():
                _, out = self.inbox.get_nowait()
                out.put_nowait({"type": "error", "message": explain(f"{type(e).__name__}: {e}")})
                out.put_nowait({"type": "done", "is_error": True})
            self._failed = explain(f"{type(e).__name__}: {e}")
            if access.failed(self._failed, claude.signed_out(self._failed)):
                self._failed = SWITCHED
                claude.reset()
            elif claude.signed_out(self._failed):
                claude.note(False, self._failed)

    async def say(self, text: str, form: dict | None) -> AsyncIterator[dict]:
        if self.busy:
            yield {"type": "error", "message": "the Operator is still answering; wait for it to finish"}
            yield {"type": "done", "is_error": True}
            return
        self.busy, self.used = True, time.time()
        try:
            if form is not None:
                self.tools.form = merged(form)
            if self.task is None or self.task.done():
                self._failed = None
                self.task = asyncio.create_task(self._run())
            out: asyncio.Queue = asyncio.Queue()
            await self.inbox.put((text, out))
            while True:
                getter = asyncio.create_task(out.get())
                done, _ = await asyncio.wait({getter, self.task}, return_when=asyncio.FIRST_COMPLETED)
                if getter in done:
                    ev = getter.result()
                    yield ev
                    if ev["type"] == "done":
                        return
                    continue
                getter.cancel()
                while not out.empty():  # the conversation task ended: flush what it left, then close
                    ev = out.get_nowait()
                    yield ev
                    if ev["type"] == "done":
                        return
                yield {"type": "error", "message": getattr(self, "_failed", None) or "the Operator's connection closed"}
                yield {"type": "done", "is_error": True}
                return
        finally:
            self.busy = False

    async def close(self) -> None:
        if self.task and not self.task.done():
            self.task.cancel()
            try:
                await self.task
            except (asyncio.CancelledError, Exception):
                pass


class Operators:
    """Every open Operator conversation, by the id the browser picked."""

    def __init__(self, store: Store, presets: Presets, brain: Callable[[OperatorTools], Any] = sdk_brain, limit: int = 8):
        self.store, self.presets, self.brain, self.limit = store, presets, brain, limit
        self.sessions: dict[str, OperatorSession] = {}

    async def get(self, sid: str) -> OperatorSession:
        now = time.time()
        for k in [k for k, s in self.sessions.items() if now - s.used > IDLE_SECONDS and not s.busy]:
            await self.sessions.pop(k).close()
        if sid not in self.sessions:
            if len(self.sessions) >= self.limit:
                oldest = min((k for k, s in self.sessions.items() if not s.busy), key=lambda k: self.sessions[k].used, default=None)
                if oldest is None:
                    raise RuntimeError("too many Operator conversations are open")
                await self.sessions.pop(oldest).close()
            self.sessions[sid] = OperatorSession(self.store, self.presets, self.brain)
        return self.sessions[sid]

    async def reset(self, sid: str) -> None:
        s = self.sessions.pop(sid, None)
        if s:
            await s.close()
