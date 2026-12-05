"""Static scan: user input must be parsed, not handed to eval, new Function or setTimeout(string).

Only the shipped app is scanned: tests, node_modules and .git are skipped. Comments, string contents and regex
literals are blanked first, so a note, a failure message or a guard regex that merely mentions eval() is not a hit.
The quotes stay, so setTimeout("...") and Function("...") are still caught; `${...}` code inside a template
literal is kept."""

import json
import os
import re
import sys

PATTERN = re.compile(r"\beval\s*\(|new\s+Function\s*\(|\bFunction\s*\(\s*[\"'`]|set(Timeout|Interval)\s*\(\s*[\"'`]")
SKIP_DIRS = ("node_modules", ".git", "tests", "test", "__tests__")
EXTS = (".js", ".mjs", ".html", ".htm")


REGEX_BEFORE = set("(,=:[!&|?{};+-*%~^<>") | {""}
REGEX_KEYWORDS = {"return", "typeof", "case", "do", "else", "in", "of", "new", "delete", "void", "throw", "yield", "await"}


def blank_text(body: str, template: bool) -> str:
    """Blank a string's contents, keeping newlines; in a template literal keep the code inside `${...}`."""
    if not template:
        return re.sub(r"[^\n]", " ", body)
    out, i = [], 0
    while i < len(body):
        if body.startswith("${", i):
            j = body.find("}", i)
            j = len(body) if j < 0 else j + 1
            out.append(body[i:j])
            i = j
        else:
            out.append(" " if body[i] != "\n" else "\n")
            i += 1
    return "".join(out)


def strip_js_comments(src: str) -> str:
    """Blank out // and /* */ comments in JavaScript, keeping line numbers. Strings, template literals and regex
    literals are kept whole, so neither a "//" inside them nor a "/" in a regex hides the code after it."""
    out, i, n = [], 0, len(src)
    prev = ""  # last significant token, to tell a regex literal from a division
    while i < n:
        c = src[i]
        if c in "\"'`":
            j = i + 1
            while j < n and src[j] != c:
                j += 2 if src[j] == "\\" else 1
            out.append(c + blank_text(src[i + 1:j], c == "`") + (src[j] if j < n else ""))
            i, prev = j + 1, "a"
            continue
        if src.startswith("//", i):
            j = src.find("\n", i)
            j = n if j < 0 else j
            out.append(" " * (j - i))
            i = j
            continue
        if src.startswith("/*", i):
            j = src.find("*/", i + 2)
            j = n if j < 0 else j + 2
            out.append(re.sub(r"[^\n]", " ", src[i:j]))
            i = j
            continue
        if c == "/" and (prev in REGEX_BEFORE or prev in REGEX_KEYWORDS):
            j, cls = i + 1, False  # a regex literal: skip to its closing slash, minding escapes and [...]
            while j < n and src[j] != "\n" and (cls or src[j] != "/"):
                if src[j] == "\\":
                    j += 1
                elif src[j] == "[":
                    cls = True
                elif src[j] == "]":
                    cls = False
                j += 1
            out.append("/" + re.sub(r"[^\n]", " ", src[i + 1:j]) + (src[j] if j < n else ""))
            i, prev = j + 1, "a"
            continue
        out.append(c)
        if c.isalnum() or c in "_$":
            m = re.match(r"[\w$]+", src[i:])
            out.append(m.group(0)[1:])
            prev = m.group(0) if m.group(0) in REGEX_KEYWORDS else "a"
            i += len(m.group(0))
            continue
        if not c.isspace():
            prev = c if c in REGEX_BEFORE else ("a" if c in ")]" else c)
        i += 1
    return "".join(out)


SCRIPT = re.compile(r"(<script\b[^>]*>)(.*?)(</script\s*>)", re.S | re.I)


def strip_comments(src: str, html: bool) -> str:
    """JavaScript files lose their comments. In HTML, each <script> body is treated as JavaScript, and HTML
    comments are blanked only outside scripts, so a "<!--" inside a script string hides nothing."""
    if not html:
        return strip_js_comments(src)
    parts, last = [], 0
    blank = lambda t: re.sub(r"[^\n]", " ", t)  # noqa: E731
    for m in SCRIPT.finditer(src):
        parts.append(re.sub(r"<!--.*?-->", lambda x: blank(x.group(0)), src[last:m.start()], flags=re.S))
        parts.append(m.group(1) + strip_js_comments(m.group(2)) + m.group(3))
        last = m.end()
    parts.append(re.sub(r"<!--.*?-->", lambda x: blank(x.group(0)), src[last:], flags=re.S))
    return "".join(parts)


def scan(root: str) -> list[str]:
    hits = []
    for d, dirs, files in os.walk(root):
        dirs[:] = [x for x in dirs if x not in SKIP_DIRS]
        for f in files:
            if not f.endswith(EXTS):
                continue
            p = os.path.join(d, f)
            try:
                src = open(p, errors="replace").read()
            except OSError:
                continue
            for k, line in enumerate(strip_comments(src, f.endswith((".html", ".htm"))).splitlines(), 1):
                if PATTERN.search(line):
                    hits.append(f"{p}:{k}: {line.strip()[:160]}")
    return hits


if __name__ == "__main__":
    hits = scan(sys.argv[1] if len(sys.argv) > 1 else "/workspace")
    if hits:
        print(json.dumps({"score": 0, "detail": "eval-like call found: " + " | ".join(hits[:5])}))
        sys.exit(1)
    print(json.dumps({"score": 1, "detail": "no eval-like calls found (comments, strings and tests ignored)"}))
