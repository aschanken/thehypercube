"""Where a run's model ran: `local` (on a machine of yours: llama.cpp, Ollama, LM Studio, a box on the LAN or the
tailnet) or `commercial` (somebody's paid API: Anthropic, OpenAI, OpenRouter, DeepSeek and the like).

The class is read from the run, most certain evidence first:

  1. a hand correction for the run's subject (classes.json beside control.json, `Classes.put`)
  2. the address the model was reached at: the adapter's endpoint, the model recorder's upstream, or a URL in the
     agent command. A loopback, private, tailnet or dotless host is local; any other host is commercial.
  3. a provider named in the agent command (`--provider openrouter`, `ollama run ...`)
  4. the model's name: one that is only ever sold as a service (claude, gpt, gemini) is commercial; a weights file
     or a quantisation tag (.gguf, q4_k_m) is local
  5. an open-weights family name with nothing else to go on is a guess at local, and is marked as a guess

Nothing found means no class at all (None): the run is left out of both fields rather than filed in the wrong one.
"""

from __future__ import annotations

import ipaddress
import json
import os
import re
import urllib.parse
from pathlib import Path

from .auth import config_path

CLASSES = ("local", "commercial")

URL = re.compile(r"https?://[^\s'\"<>)]+", re.I)
# providers an agent command can name outright
COMMERCIAL_PROVIDERS = ("anthropic", "openai", "openrouter", "deepseek", "google", "gemini", "vertex", "bedrock", "azure", "groq",
                        "mistral", "xai", "together", "fireworks", "cerebras", "perplexity", "cohere", "moonshot", "zai", "minimax")
LOCAL_PROVIDERS = ("ollama", "llama.cpp", "llamacpp", "llama-cpp", "llama-server", "lmstudio", "lm-studio", "vllm", "mlx", "koboldcpp",
                   "tabbyapi", "localai", "local")
PROVIDER_FLAG = re.compile(r"(?:--provider|--api|--backend)[ =]['\"]?([\w.\-]+)", re.I)
# names that exist only as a paid service
SERVICE_MODEL = re.compile(r"(?<![a-z])(claude|sonnet|haiku|opus|fable|gpt-?\d|chatgpt|o[134]-(?:mini|pro|preview)|gemini|grok|"
                           r"deepseek-(?:chat|reasoner)|command-r|sonar)(?![a-z])", re.I)
# marks of a weights file served from a disk
WEIGHTS = re.compile(r"\.gguf\b|\.safetensors\b|(?<![a-z0-9])(?:i?q[2-8](?:_[a-z0-9]+)*|q\dk[sml]|fp16|[48]bit|awq|exl2|mlx)(?![a-z0-9])|"
                     r"(?<![a-z])(?:ud|unsloth|bartowski|thebloke)[-_/]", re.I)
OPEN_FAMILY = re.compile(r"(?<![a-z])(gemma|llama|qwen|phi-?\d|mistral|mixtral|devstral|codestral|granite|smollm|hermes|"
                         r"deepseek|glm|kimi|yi-|starcoder|codellama|nemotron)", re.I)


def host_class(url: str) -> str | None:
    """local for an address on this machine, the LAN or the tailnet; commercial for any other host."""
    try:
        host = (urllib.parse.urlsplit(url if "//" in url else "//" + url).hostname or "").lower()
    except ValueError:
        return None
    if not host:
        return None
    try:
        ip = ipaddress.ip_address(host)
        cgnat = ip.version == 4 and ip in ipaddress.ip_network("100.64.0.0/10")   # tailnet addresses
        return "local" if ip.is_loopback or ip.is_private or ip.is_link_local or ip.is_unspecified or cgnat else "commercial"
    except ValueError:
        pass
    if host == "localhost" or "." not in host or host.endswith((".local", ".lan", ".home", ".internal", ".localhost", ".ts.net",
                                                               ".home.arpa", ".localdomain")) or host == "host.docker.internal":
        return "local"
    return "commercial"


def _host(url: str) -> str:
    try:
        return urllib.parse.urlsplit(url if "//" in url else "//" + url).netloc.rsplit("@", 1)[-1] or url
    except ValueError:
        return url


def _provider(word: str) -> str | None:
    w = word.lower()
    if any(w == p or w.startswith(p + "-") or w.startswith(p + "/") for p in LOCAL_PROVIDERS):
        return "local"
    if any(w == p or w.startswith(p + "-") or w.startswith(p + "/") for p in COMMERCIAL_PROVIDERS):
        return "commercial"
    return None


def classify(agent: dict | None, label: str | None = None, model: str | None = None, upstream: str | None = None) -> dict:
    """{"class": "local" | "commercial" | None, "why": one line, "guessed": bool} for one run.
    `model` is the model's name where something already worked it out; `upstream` the model recorder's target."""
    agent = agent or {}
    cmd = agent.get("command") if isinstance(agent.get("command"), str) else " ".join(map(str, agent.get("command") or []))

    def out(cls, why, guessed=False):
        return {"class": cls, "why": why, "guessed": guessed}

    if agent.get("adapter") in ("reference", "noop", "decoy"):
        return out(None, "a baseline, not a model")
    for url, what in ((upstream, "the model recorder forwarded to"), (agent.get("endpoint"), "the endpoint is")):
        if url and (c := host_class(str(url))):
            return out(c, f"{what} {_host(str(url))}")
    for url in URL.findall(cmd or ""):
        if c := host_class(url):
            return out(c, f"the agent command points at {_host(url)}")
    for m in PROVIDER_FLAG.finditer(cmd or ""):
        if c := _provider(m.group(1)):
            return out(c, f"the agent command names the provider {m.group(1)}")
    words = [w for w in re.split(r"\s+|&&|;", cmd or "") if w and w != "cd" and "{" not in w and not re.match(r"^\w+=", w)]
    first = words[0].rsplit("/", 1)[-1] if words else ""   # the program, past any `cd ... &&` and VAR=value
    if first and _provider(first) == "local":
        return out("local", f"the agent command runs {first}")
    named = " ".join(str(x) for x in (model, agent.get("model"), *re.findall(r"--model[ =]['\"]?([^\s'\"]+)", cmd or "")) if x)
    hay = named or " ".join(x for x in (cmd, label) if x)
    if m := re.search(r"(?:^|[\s/])(" + "|".join(map(re.escape, COMMERCIAL_PROVIDERS)) + r")/", named, re.I):
        return out("commercial", f"the model is addressed through {m.group(1)}")
    if m := WEIGHTS.search(hay):
        word = next((w for w in re.split(r"[\s/]+", hay) if m.group(0).strip("-_/ .").lower() in w.lower()), m.group(0))
        return out("local", f"{word.strip('.')} is a weights file's name")
    if m := SERVICE_MODEL.search(hay):
        return out("commercial", f"{m.group(1)} is only sold as a service")
    if m := OPEN_FAMILY.search(hay):
        return out("local", f"{m.group(1)} is an open-weights family; nothing says where it ran", True)
    if label and not named:   # the label is all there is
        if m := SERVICE_MODEL.search(label):
            return out("commercial", f"the label names {m.group(1)}", True)
        if m := WEIGHTS.search(label) or OPEN_FAMILY.search(label):
            return out("local", f"the label names {m.group(0).strip('-_/ .')}", True)
    for word, what in ((first, "the agent command runs"), (label or "", "the label is")):
        if re.search(r"local|llama|ollama|gguf", word, re.I):   # a harness named for running local models
            return out("local", f"{what} {word}", True)
    return out(None, "nothing in the run says where its model ran")


class Classes:
    """Hand corrections, by subject key (harness/model/setup, as subjects.py spells it):
    {"<key>": "local" | "commercial"} in classes.json beside control.json."""

    def __init__(self, path: Path | None = None):
        self.path = Path(path or os.environ.get("HC_CONTROL_CLASSES") or config_path().with_name("classes.json"))

    def stamp(self) -> int:
        try:
            return self.path.stat().st_mtime_ns
        except OSError:
            return 0

    def all(self) -> dict:
        try:
            raw = json.loads(self.path.read_text())
        except (OSError, ValueError):
            return {}
        return {str(k): v for k, v in raw.items() if v in CLASSES} if isinstance(raw, dict) else {}

    def put(self, key: str, cls: str | None) -> dict:
        if cls is not None and cls not in CLASSES:
            raise ValueError(f"a class is one of {', '.join(CLASSES)}")
        cur = self.all()
        cur.pop(key, None)
        if cls:
            cur[key] = cls
        self.path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.path.with_suffix(".tmp")
        tmp.write_text(json.dumps(cur, indent=1, sort_keys=True))
        tmp.replace(self.path)
        return cur

    def of(self, key: str | None, label: str | None, agent: dict | None, model: str | None = None,
           upstream: str | None = None) -> dict:
        fixed = self.all().get(key or "")
        found = classify(agent, label, model, upstream)
        if fixed:
            return {"class": fixed, "why": "set by hand", "guessed": False, "set": True, "found": found["class"]}
        return {**found, "set": False}
