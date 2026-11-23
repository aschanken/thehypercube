"""Gemma 4 chat template: render and validate training rows.

Format (https://ai.google.dev/gemma/docs/core/prompt-formatting-gemma4):
    <|turn>system\n{system}<turn|>\n
    <|turn>user\n{user}<turn|>\n
    <|turn>model\n{assistant}<turn|>\n
Roles in JSON rows are system/user/assistant; the template writes assistant as `model`.
Reasoning uses <|channel>thought ... <channel|>; the 26B and 31B models tune better on non-thinking
data with an empty thought channel at the start of each model turn (empty_thought=True).
"""

CONTROL_TOKENS = ["<|turn>", "<turn|>", "<|channel>", "<channel|>", "<|think|>", "<|tool>", "<tool|>",
                  "<|tool_call>", "<tool_call|>", "<|tool_response>", "<tool_response|>", '<|"|>',
                  "<|image>", "<image|>", "<|image|>", "<|audio>", "<audio|>", "<|audio|>",
                  "<bos>", "<eos>", "<start_of_turn>", "<end_of_turn>"]
ROLE_MAP = {"system": "system", "user": "user", "assistant": "model"}


def render(messages, empty_thought=False):
    out = []
    for m in messages:
        role = ROLE_MAP[m["role"]]
        body = m["content"]
        if role == "model" and empty_thought:
            body = "<|channel>thought\n<channel|>" + body
        out.append(f"<|turn>{role}\n{body}<turn|>\n")
    return "".join(out)


def validate(row, system_prompt=None):
    """Return a list of problems with one dataset row ({"messages": [...]})."""
    problems = []
    if not isinstance(row, dict) or not isinstance(row.get("messages"), list):
        return ["row is not an object with a messages list"]
    extra = set(row) - {"messages", "metadata"}
    if extra:
        problems.append(f"unexpected keys {sorted(extra)}")
    msgs = row["messages"]
    if not msgs:
        return ["empty messages"]
    for i, m in enumerate(msgs):
        if not isinstance(m, dict) or set(m) - {"role", "content"} or m.get("role") not in ROLE_MAP:
            problems.append(f"message {i}: needs exactly role (system|user|assistant) and content")
            continue
        if not isinstance(m.get("content"), str) or not m["content"].strip():
            problems.append(f"message {i}: empty content")
        for tok in CONTROL_TOKENS:
            if tok in (m.get("content") or ""):
                problems.append(f"message {i}: raw control token {tok}")
    if problems:
        return problems
    roles = [m["role"] for m in msgs]
    if "system" in roles[1:]:
        problems.append("system message not first")
    body = roles[1:] if roles[0] == "system" else roles
    if system_prompt is not None and (roles[0] != "system" or msgs[0]["content"] != system_prompt):
        problems.append("first message is not the required system prompt")
    if not body or body[0] != "user":
        problems.append("conversation does not start with user")
    if body and body[-1] != "assistant":
        problems.append("conversation does not end with assistant")
    for a, b in zip(body, body[1:]):
        if a == b:
            problems.append(f"two {a} turns in a row")
            break
    text = render(msgs)
    if text.count("<|turn>") != text.count("<turn|>") or text.count("<|turn>") != len(msgs):
        problems.append("turn tokens unbalanced after rendering")
    return problems
