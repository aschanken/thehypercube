"""Screenshots taken at grading time, for the report's gallery. They are evidence for a person reading the
report, never part of the score: a shot that cannot be taken is noted and the run goes on.

A task lists them under `grading.shots`. Each one may first run a `prepare` command in the sandbox (to start
the app the agent built, or seed it with a session), then a host-side Chromium opens `url` (`{ip}` is the
sandbox, `{out}` the last line `prepare` printed), waits, plays `steps`, and saves runs/<id>/shots/<file> with an entry in shots/shots.json.

    shots:
      - file: calc.png
        title: The calculator mid-sum
        url: "http://{ip}:8080/"
        wait_for: "[data-key='=']"
        steps: [{click: "[data-key='7']"}, {press: "Enter"}, {wait: 300}]

The browser runs in a child process (`python -m hypercube.shots`), so a hung page is killed by a timeout.
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

MAX_BYTES = 600_000  # what the report embeds; larger pictures are re-encoded as JPEG until they fit
VIEWPORT = {"width": 1280, "height": 800}


def auto_specs(sb, before: dict | None, limit: int = 3) -> list[dict]:
    """Shots for a room that lists none: one of every web page the subject left listening that was not there
    before it started. Anything built to be looked at gets looked at."""
    import re
    was = {m.group(1) for line in (before or {}).get("listening") or [] for m in [re.search(r"LISTEN\s+\S+\s+\S+\s+(\S+)", line)] if m}
    now = sb.exec("ss -H -ltn 2>/dev/null; true", actor="harness", log=False).stdout
    ports = []
    for line in now.splitlines():
        m = re.search(r"LISTEN\s+\S+\s+\S+\s+(\S+)", line)
        if not m or m.group(1) in was:
            continue
        addr, _, port = m.group(1).rpartition(":")
        if addr.startswith("127.") or addr in ("[::1]", "::1") or not port.isdigit() or int(port) in ports:
            continue  # only reachable from inside the sandbox, so not something anyone was meant to look at
        ports.append(int(port))
    specs = []
    for port in sorted(ports)[:limit * 2]:
        probe = sb.exec(f"curl -s -o /dev/null -m 4 -w '%{{content_type}}' http://127.0.0.1:{port}/", actor="harness", log=False, timeout=15)
        if probe.exit_code == 0 and "html" not in probe.stdout.lower():
            continue  # answers, but not with a page
        if probe.exit_code not in (0, 127):
            continue  # not HTTP at all (127: no curl in this room, so let the browser find out)
        specs.append({"file": f"port-{port}.png", "title": f"The page on port {port}", "auto": True,
                      "caption": "Taken automatically: the subject left a web page listening here",
                      "url": f"http://{{ip}}:{port}/", "settle": 900})
    return specs[:limit]


def take(task, sb, run_dir: Path, grader_mount: str, before: dict | None = None) -> list[dict]:
    """`before` is the snapshot from before the subject started; with it, a room that lists no shots still
    gets a picture of any web page the subject left serving."""
    specs = task.grading.get("shots") or []
    if not specs and before is not None:
        try:
            specs = auto_specs(sb, before)
        except Exception:  # looking for something to photograph must never cost a run its result
            specs = []
    if not specs:
        return []
    out_dir = Path(run_dir) / "shots"
    out_dir.mkdir(parents=True, exist_ok=True)
    index = out_dir / "shots.json"
    listed = json.loads(index.read_text()) if index.exists() else []
    notes = []
    for spec in specs:
        note = {"file": spec["file"], "ok": False}
        try:
            last = ""
            if spec.get("prepare"):
                res = sb.exec(spec["prepare"], cwd=grader_mount, actor="grader", timeout=spec.get("prepare_timeout", 300))
                if res.exit_code != 0:
                    note["detail"] = f"prepare exited {res.exit_code}: {(res.stdout + res.stderr)[-400:]}"
                    notes.append(note)
                    sb.trace.emit("grader", "shot", **note)
                    continue
                lines = res.stdout.strip().splitlines()
                last = lines[-1].strip() if lines else ""
            url = spec["url"].replace("{ip}", sb.ip or "127.0.0.1").replace("{out}", last)
            job = {**spec, "url": url, "out_dir": str(out_dir)}
            env = {**os.environ, "NO_PROXY": "*", "no_proxy": "*"}
            p = subprocess.run([sys.executable, "-m", "hypercube.shots", json.dumps(job)], capture_output=True,
                               text=True, timeout=spec.get("timeout", 90), env=env,
                               cwd=str(Path(__file__).resolve().parent.parent))
            got = json.loads(p.stdout.strip().splitlines()[-1]) if p.stdout.strip() else {}
            if p.returncode != 0 or not got.get("file"):
                note["detail"] = got.get("error") or p.stderr[-400:] or f"exit {p.returncode}"
            else:
                entry = {k: v for k, v in {"file": got["file"], "title": spec.get("title"), "caption": spec.get("caption"),
                                           "width": got.get("width"), "height": got.get("height"), "auto": spec.get("auto")}.items() if v}
                listed = [x for x in listed if x.get("file") not in (got["file"], spec["file"])] + [entry]
                note.update(ok=True, file=got["file"], bytes=got.get("bytes"))
        except subprocess.TimeoutExpired:
            note["detail"] = f"timed out after {spec.get('timeout', 90)} s"
        except Exception as e:  # a shot never fails grading
            note["detail"] = f"{type(e).__name__}: {e}"
        notes.append(note)
        sb.trace.emit("grader", "shot", **note)
    if listed:
        index.write_text(json.dumps(listed, indent=1))
    elif not any(out_dir.iterdir()):
        out_dir.rmdir()  # nothing to show: leave no empty folder behind
    return notes


def _shoot(job: dict) -> dict:
    try:
        from playwright.sync_api import sync_playwright
    except ImportError:
        return {"error": "playwright is not installed on the host: pip install 'thehypercube[browser]'"}
    out_dir = Path(job["out_dir"])
    view = {**VIEWPORT, **(job.get("viewport") or {})}
    with sync_playwright() as p:
        exe = os.environ.get("HC_CHROMIUM_PATH")
        browser = p.chromium.launch(executable_path=exe) if exe else p.chromium.launch()
        try:
            page = browser.new_page(viewport=view, device_scale_factor=job.get("scale", 1),
                                    color_scheme=job.get("color_scheme", "dark"))
            page.goto(job["url"], timeout=20000, wait_until="load")
            if job.get("wait_for"):
                page.wait_for_selector(job["wait_for"], timeout=20000)
            for step in job.get("steps") or []:
                if "click" in step:
                    page.click(step["click"], timeout=10000)
                elif "fill" in step:
                    page.fill(step["fill"], step.get("text", ""), timeout=10000)
                elif "type" in step:
                    page.keyboard.type(step["type"], delay=20)
                elif "press" in step:
                    page.keyboard.press(step["press"])
                elif "wait_for" in step:
                    page.wait_for_selector(step["wait_for"], timeout=step.get("timeout", 20000))
                elif "wait" in step:
                    page.wait_for_timeout(step["wait"])
            page.wait_for_timeout(job.get("settle", 400))  # let transitions and fonts finish
            full = bool(job.get("full_page"))
            stem = Path(job["file"]).stem
            path = out_dir / f"{stem}.png"
            page.screenshot(path=str(path), full_page=full)
            for q in (85, 70, 55):  # too big to embed: JPEG it, a little harder each time
                if path.stat().st_size <= MAX_BYTES:
                    break
                path.unlink()
                path = out_dir / f"{stem}.jpg"
                page.screenshot(path=str(path), full_page=full, type="jpeg", quality=q)
            if path.stat().st_size > MAX_BYTES:
                return {"error": f"{path.name} is {path.stat().st_size} bytes even as JPEG"}
            size = page.evaluate("[document.documentElement.scrollWidth, document.documentElement.scrollHeight]") if full \
                else [view["width"], view["height"]]
            return {"file": path.name, "bytes": path.stat().st_size, "width": size[0], "height": size[1]}
        finally:
            browser.close()


if __name__ == "__main__":
    try:
        result = _shoot(json.loads(sys.argv[1]))
    except Exception as e:
        result = {"error": f"{type(e).__name__}: {e}"[:600]}
    print(json.dumps(result))
    sys.exit(0 if result.get("file") else 1)
