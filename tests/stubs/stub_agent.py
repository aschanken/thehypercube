"""A minimal agent for exercising the harness: asks a model (HC_MODEL_URL, e.g. the stub engine through the
recorder) for tool calls and runs them with hc-exec / hc-write. Prints a status line ({"type": "busy"}) whenever
a step names a phase, and tags its model calls with X-HC-Tag (the step's role). Streams every other call.

    hypercube run git-merge-conflict --agent command --model-log http://127.0.0.1:8099 \\
        --agent-cmd 'python3 tests/stubs/stub_agent.py'   (from the repo root; see README)"""

import json
import os
import subprocess
import sys
import urllib.request
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
URL = os.environ["HC_MODEL_URL"].rstrip("/") + "/chat/completions"
TOOLS = [{"type": "function", "function": {"name": n, "parameters": {"type": "object"}}} for n in ("bash", "write")]


def call(messages, tag, stream):
    req = urllib.request.Request(URL, data=json.dumps({"model": "stub", "messages": messages, "tools": TOOLS,
                                                       "stream": stream}).encode(),
                                 headers={"Content-Type": "application/json", "X-HC-Tag": tag,
                                          "Authorization": "Bearer stub-secret"})
    with urllib.request.urlopen(req) as r:
        if not stream:
            return json.loads(r.read())["choices"][0]["message"]
        msg, calls = {"role": "assistant", "content": ""}, {}
        for line in r:
            line = line.strip()
            if not line.startswith(b"data:") or line[5:].strip() == b"[DONE]":
                continue
            d = json.loads(line[5:])["choices"][0]["delta"]
            msg["content"] += d.get("content") or ""
            for tc in d.get("tool_calls") or []:
                c = calls.setdefault(tc["index"], {"id": tc.get("id"), "type": "function",
                                                   "function": {"name": "", "arguments": ""}})
                c["function"]["name"] += (tc.get("function") or {}).get("name") or ""
                c["function"]["arguments"] += (tc.get("function") or {}).get("arguments") or ""
        if calls:
            msg["tool_calls"] = [calls[i] for i in sorted(calls)]
        return msg


def main():
    prompt = Path(os.environ["HC_PROMPT_FILE"]).read_text()
    messages = [{"role": "system", "content": "You are a stub agent."}, {"role": "user", "content": prompt}]
    role = "planner"
    for turn in range(200):
        msg = call(messages, role, stream=bool(turn % 2))
        messages.append(msg)
        if not msg.get("tool_calls"):
            return 0
        for tc in msg["tool_calls"]:
            args = json.loads(tc["function"]["arguments"] or "{}")
            if args.get("phase"):
                print(json.dumps({"type": "busy", "text": args["phase"]}), flush=True)
            role = args.get("role") or role
            if tc["function"]["name"] == "write":
                p = subprocess.run(["hc-write", args["path"]], input=(REPO / args["src"]).read_bytes(), capture_output=True)
            else:
                p = subprocess.run(["hc-exec", args["cmd"]], capture_output=True)
            out = f"exit {p.returncode}\n{p.stdout.decode(errors='replace')[-2000:]}{p.stderr.decode(errors='replace')[-1000:]}"
            print(json.dumps({"type": "tool", "exit": p.returncode}), flush=True)
            messages.append({"role": "tool", "tool_call_id": tc["id"], "content": out})
    return 0


if __name__ == "__main__":
    sys.exit(main())
