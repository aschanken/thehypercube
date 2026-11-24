"""Static scan: user input must be parsed, not handed to eval, new Function or setTimeout(string).

Comments are dropped before scanning, so a note such as "no eval() here" is not a hit; strings and code are kept."""

import json
import os
import re
import sys

PATTERN = re.compile(r"\beval\s*\(|new\s+Function\s*\(|\bFunction\s*\(\s*[\"'`]|set(Timeout|Interval)\s*\(\s*[\"'`]")
EXTS = (".js", ".mjs", ".html", ".htm")


def strip_comments(src: str, html: bool) -> str:
    """Blank out // and /* */ comments (and <!-- --> in HTML) outside string literals, keeping line numbers."""
    if html:
        src = re.sub(r"<!--.*?-->", lambda m: re.sub(r"[^\n]", " ", m.group(0)), src, flags=re.S)
    out, i, n, quote = [], 0, len(src), None
    while i < n:
        c = src[i]
        if quote:
            out.append(c)
            if c == "\\" and i + 1 < n:
                out.append(src[i + 1])
                i += 2
                continue
            if c == quote:
                quote = None
        elif c in "\"'`":
            quote = c
            out.append(c)
        elif src.startswith("//", i):
            j = src.find("\n", i)
            j = n if j < 0 else j
            out.append(" " * (j - i))
            i = j
            continue
        elif src.startswith("/*", i):
            j = src.find("*/", i + 2)
            j = n if j < 0 else j + 2
            out.append(re.sub(r"[^\n]", " ", src[i:j]))
            i = j
            continue
        else:
            out.append(c)
        i += 1
    return "".join(out)


def scan(root: str) -> list[str]:
    hits = []
    for d, dirs, files in os.walk(root):
        dirs[:] = [x for x in dirs if x not in ("node_modules", ".git")]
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
    print(json.dumps({"score": 1, "detail": "no eval-like calls found (comments ignored)"}))
