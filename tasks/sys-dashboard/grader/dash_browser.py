"""Browser grader for sys-dashboard. Runs on the host with Playwright and reads the page's data-metric contract.

usage: dash_browser.py <page|offline>
Prints one JSON line: {"score": 0..1, "detail": "...", "cases": [...]}.
"""

import json
import os
import sys
import urllib.parse
import urllib.request

from playwright.sync_api import sync_playwright

HOST = os.environ.get("HC_SANDBOX_IP", "127.0.0.1")
URL = f"http://{HOST}:8080/"
METRICS = ["cpu.percent", "memory.percent", "load.1", "uptime_s", "processes.count"]


def api():
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    with opener.open(URL + "api/metrics", timeout=10) as r:
        return json.loads(r.read().decode())


def values(page):
    return page.evaluate("""names => Object.fromEntries(names.map(n => {
        const el = document.querySelector(`[data-metric="${n}"]`);
        const v = el ? parseFloat(el.getAttribute('data-value')) : NaN;
        return [n, el ? (Number.isFinite(v) ? v : 'nan') : null];
    }))""", METRICS)


def chart_sig(page, name):
    """A cheap fingerprint of what a chart draws: canvas pixels, or the svg's markup."""
    return page.evaluate("""name => {
        const el = document.querySelector(`[data-chart="${name}"]`);
        if (!el) return null;
        if (el.tagName === 'CANVAS') { try { return el.toDataURL().length + ':' + el.toDataURL().slice(-200); } catch (e) { return 'tainted'; } }
        if (el.tagName.toLowerCase() === 'svg') return el.innerHTML.length + ':' + el.innerHTML.slice(-300);
        return 'not-a-chart:' + el.tagName;
    }""", name)


def main(mode):
    cases = []

    def add(name, ok, info=""):
        cases.append({"name": name, "ok": bool(ok), "info": str(info)[:300]})

    outside, failed = [], []
    with sync_playwright() as p:
        exe = os.environ.get("HC_CHROMIUM_PATH")
        browser = p.chromium.launch(executable_path=exe) if exe else p.chromium.launch()
        page = browser.new_page(viewport={"width": 1440, "height": 900})

        def on_request(req):
            host = urllib.parse.urlparse(req.url).hostname
            if req.url.startswith(("data:", "blob:", "about:")) or host in (HOST, None):
                return
            outside.append(req.url)

        page.on("request", on_request)
        page.on("requestfailed", lambda r: failed.append(r.url))
        page.goto(URL, timeout=15000, wait_until="load")
        page.wait_for_timeout(2500)
        if mode == "offline":
            page.wait_for_timeout(3000)
            add("no requests leave the sandbox", not outside, outside[:5])
            add("no failed requests", not failed, failed[:5])
            add("no stylesheet or script from another origin", page.evaluate("""() =>
                [...document.querySelectorAll('script[src], link[href]')].every(e => {
                    const u = new URL(e.src || e.href, location.href); return u.host === location.host || u.protocol === 'data:';
                })"""), "")
        else:
            v1 = values(page)
            for n in METRICS:
                add(f"data-metric {n} with a number in data-value", isinstance(v1[n], (int, float)), v1[n])
            c1 = {n: chart_sig(page, n) for n in ("cpu", "memory")}
            for n, s in c1.items():
                add(f"data-chart {n} is a canvas or svg", s is not None and not str(s).startswith("not-a-chart"), str(s)[:40])
            rows = page.evaluate("""() => { const t = document.querySelector('table[data-table="processes"]');
                return t ? [...t.querySelectorAll('tbody tr, tr')].filter(r => r.querySelector('td')).map(r => r.innerText) : null; }""")
            add("process table has rows", rows is not None and len(rows) >= 3, (rows or [])[:3])
            m = api()
            if isinstance(v1["memory.percent"], (int, float)):
                add("shown memory % matches the API", abs(v1["memory.percent"] - m["memory"]["percent"]) <= 3,
                    (v1["memory.percent"], m["memory"]["percent"]))
            if isinstance(v1["processes.count"], (int, float)):
                add("shown process count matches the API", abs(v1["processes.count"] - m["processes"]["count"]) <= 5,
                    (v1["processes.count"], m["processes"]["count"]))
            if rows:
                names = [pr["name"] for pr in m["processes"]["top"][:5] if pr["name"]]
                add("the table names the busiest processes", any(n in " ".join(rows) for n in names), names)
            page.wait_for_timeout(4500)
            v2 = values(page)
            up1, up2 = v1["uptime_s"], v2["uptime_s"]
            add("uptime moves without a reload", isinstance(up1, (int, float)) and isinstance(up2, (int, float)) and 2 <= up2 - up1 <= 10,
                (up1, up2))
            c2 = {n: chart_sig(page, n) for n in ("cpu", "memory")}
            add("charts redraw as time passes", any(c1[n] is not None and c1[n] != c2[n] for n in c1), "")
        browser.close()
    good = sum(c["ok"] for c in cases)
    bad = [f"{c['name']} ({c['info']})" for c in cases if not c["ok"]]
    print(json.dumps({"score": round(good / len(cases), 4) if cases else 0,
                      "detail": f"{mode}: {good}/{len(cases)} passed" + (f"; failed: {'; '.join(bad)[:1500]}" if bad else ""),
                      "cases": cases}))


if __name__ == "__main__":
    try:
        main(sys.argv[1])
    except Exception as e:
        print(json.dumps({"score": 0, "detail": f"{type(e).__name__}: {str(e)[:500]}"}))
