"""Turn a report spec (a plain dict or JSON file) into one self-contained HTML page.

The page is written for publishing as a Claude artifact: no <html>/<head>/<body> of its own, both themes,
phone width, fonts from Google Fonts and nothing else from the network. It also opens fine from disk.

    from hypercube.reportkit import build
    Path("report.html").write_text(build(spec))

    python -m hypercube.reportkit spec.json -o report.html

The spec format is documented in docs/report-template.md. This module has no dependencies and does not
import the rest of hypercube, so the folder can be copied anywhere and used on its own.
"""

from __future__ import annotations

import argparse
import html
import json
import sys
from pathlib import Path

TEMPLATE = Path(__file__).with_name("template.html")
IMAGE_TYPES = {".png": "image/png", ".jpg": "image/jpeg", ".jpeg": "image/jpeg", ".webp": "image/webp", ".gif": "image/gif", ".svg": "image/svg+xml"}


def image_uri(path: str | Path) -> str:
    """An image file as a data: URI for a gallery item's "src". The page can load nothing else: artifacts block other hosts."""
    import base64
    path = Path(path)
    return f"data:{IMAGE_TYPES[path.suffix.lower()]};base64," + base64.b64encode(path.read_bytes()).decode()
BLOCK_TYPES = {"text", "callout", "code", "grid", "stats", "kv", "checks", "log", "table", "matrix", "bars", "stack",
               "compare", "tape", "scatter", "line", "gallery", "ledger", "strip", "range"}


def check(spec: dict) -> list[str]:
    """Problems that would leave a hole in the page: unknown block types and drill-downs that point nowhere."""
    problems = []
    details = spec.get("details") or {}
    if not spec.get("title"):
        problems.append("spec has no title")

    def walk(blocks, where):
        for i, b in enumerate(blocks or []):
            at = f"{where} block {i + 1}"
            if b.get("type") not in BLOCK_TYPES:
                problems.append(f"{at}: unknown type {b.get('type')!r}")
            walk(b.get("blocks"), at)
            items = list(b.get("rows") or []) + list(b.get("items") or []) + list(b.get("lanes") or []) + list(b.get("points") or [])
            items += [c for r in b.get("rows") or [] for c in (r.get("cells") or []) if c]
            for it in items:
                if isinstance(it, dict) and it.get("detail") and it["detail"] not in details:
                    problems.append(f"{at}: detail {it['detail']!r} is not in spec.details")

    for sec in spec.get("sections") or []:
        walk(sec.get("blocks"), f"section {sec.get('title')!r}")
    for key, d in details.items():
        if not all(c.isalnum() or c == "-" for c in key):
            problems.append(f"detail key {key!r}: use only letters, digits and hyphens (it becomes the link #d-{key})")
        walk(d.get("blocks"), f"detail {key!r}")
    return problems


def build(spec: dict, strict: bool = True) -> str:
    problems = check(spec)
    if problems and strict:
        raise ValueError("report spec: " + "; ".join(problems))
    # Inside <script>, only "</" and "<!--" can end or confuse the element; JSON lets us escape both.
    data = json.dumps(spec, ensure_ascii=False, separators=(",", ":"), default=str).replace("</", "<\\/").replace("<!--", "\\u003c!--").replace("\ufffd", "\\ufffd")
    page = TEMPLATE.read_text(encoding="utf-8")
    return page.replace("__REPORT_TITLE__", html.escape(str(spec.get("page_title") or spec.get("title") or "Report"))) \
               .replace("/*__REPORT_DATA__*/null", data)


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="reportkit", description="Build an HTML report from a spec JSON file.")
    ap.add_argument("spec", help="path to the spec JSON, or - for stdin")
    ap.add_argument("-o", "--out", default="report.html")
    ap.add_argument("--lenient", action="store_true", help="build even if the spec has problems")
    a = ap.parse_args(argv)
    spec = json.load(sys.stdin if a.spec == "-" else open(a.spec, encoding="utf-8"))
    for p in check(spec):
        print("warning:", p, file=sys.stderr)
    Path(a.out).write_text(build(spec, strict=not a.lenient), encoding="utf-8")
    print(f"wrote {a.out} ({Path(a.out).stat().st_size // 1024} KB)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
