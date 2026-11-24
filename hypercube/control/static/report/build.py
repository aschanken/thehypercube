#!/usr/bin/env python3
"""Emit report/index.html: the report page as ONE self-contained file.

    python3 hypercube/control/static/report/build.py

Sources: src/shell.html, src/report.css, src/report.js and ../js/lib/tapeprint.js (the tape renderer the app
shares; its `export` keywords are stripped). The four fonts are inlined as base64 woff2 so the page works
offline and as an exported file. Run it after editing anything under src/ and commit both.
"""
import base64, os, re

HERE = os.path.dirname(os.path.abspath(__file__))
read = lambda *p: open(os.path.join(HERE, *p), encoding="utf-8").read()
FONTS = [("Big Shoulders Display", "big-shoulders-display-latin-wght-normal.woff2", "100 900", "normal"),
         ("Instrument Sans", "instrument-sans-latin-wght-normal.woff2", "400 700", "normal"),
         ("JetBrains Mono", "jetbrains-mono-latin-wght-normal.woff2", "100 800", "normal"),
         ("Newsreader", "newsreader-latin-wght-normal.woff2", "200 800", "normal"),
         ("Newsreader", "newsreader-latin-wght-italic.woff2", "200 800", "italic")]


def build() -> str:
    """The page as one string, exactly as it should sit in report/index.html."""
    faces = []
    for family, file, weight, style in FONTS:
        b64 = base64.b64encode(open(os.path.join(HERE, "..", "fonts", file), "rb").read()).decode()
        faces.append(f'@font-face{{font-family:"{family}";font-style:{style};font-weight:{weight};font-display:swap;'
                     f'src:url(data:font/woff2;base64,{b64}) format("woff2")}}')
    tape = re.sub(r"^export\s+", "", read("..", "js", "lib", "tapeprint.js"), flags=re.M)
    js = tape + "\n" + read("src", "report.js")
    assert "</script" not in js.lower()
    html = read("src", "shell.html").replace("/*__FONTS__*/", "\n".join(faces)).replace("/*__CSS__*/", read("src", "report.css")).replace("/*__JS__*/", js)
    assert html.count('<script id="report-data" type="application/json"></script>') == 1
    return html


if __name__ == "__main__":
    html = build()
    open(os.path.join(HERE, "index.html"), "w", encoding="utf-8").write(html)
    print(f"report/index.html: {len(html.encode()) / 1024:.0f} KB")
