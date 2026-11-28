"""hypercube: command-line entry point."""

from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path

from . import adapters, report, runner
from . import docker as dk
from . import task as taskmod
from .config import settings


def _tasks(names: list[str]) -> list[taskmod.Task]:
    if not names or names == ["all"]:
        return taskmod.discover()
    return [taskmod.load(n) for n in names]


def cmd_list(a):
    for t in taskmod.discover():
        print(f"{t.id:22} {t.status:6} {t.spec['category']:12} {t.spec['difficulty']:7} {t.spec['title']}")


def cmd_build(a):
    for t in _tasks(a.tasks):
        if t.status != "ready":
            print(f"skip {t.id} ({t.status})")
            continue
        print(t.id, runner.build_task(t, Path(settings.runs_dir) / "_builds"))


def _adapter(a):
    return adapters.make(a.agent, agent_cmd=a.agent_cmd, raw_prompt=a.raw_prompt, endpoint=a.endpoint,
                         model=a.model, api_key=a.api_key, max_steps=a.max_steps, agent_kit=a.agent_kit,
                         agent_allow=a.agent_allow, agent_relay=a.agent_relay, agent_env=a.agent_env,
                         console_size=a.console_size)


def _diagnostics(a) -> runner.Diagnostics:
    phases = a.phases or ("busy,status" if a.diagnose else None)
    return runner.Diagnostics(
        checkpoints=a.checkpoints or a.diagnose,
        phase_types=[x.strip() for x in phases.split(",") if x.strip()] if phases else None,
        grader_detail=a.grader_detail or a.diagnose,
        budget_exempt_tags=list(a.budget_exempt_tag or []),
        model_log=a.model_log,
    )


def cmd_kit(a):
    """Build an agent kit: an image whose /opt/agent volume console mode mounts into the room."""
    import re
    from . import docker as dk
    from .config import PACKAGE_DIR
    name = a.name or re.sub(r"[^a-z0-9]+", "-", Path(a.source).name.lower().split("@")[0] or a.source.lower()).strip("-")
    tag = f"hypercube/kit-{name}:latest"
    if a.kind == "dir":
        src = Path(a.source)
        if not (src / "bin").is_dir():
            sys.exit(f"{src}: a kit folder needs a bin/ folder holding the agent's launcher")
        with dk.staged_context(PACKAGE_DIR / "images" / "kit-dir") as ctx:
            import shutil
            shutil.copytree(src, Path(ctx) / "kit", symlinks=True)
            dk.build(Path(ctx), tag)
    else:
        ca = dk.build_ca_bytes()
        with dk.staged_context(PACKAGE_DIR / "images" / "kit-npm", {"ca/bundle.crt": ca} if ca else None) as ctx:
            dk.build(Path(ctx), tag, {"PACKAGE": a.source, "NODE_IMAGE": a.node_image})
    print(f"{tag}\nuse it with: hypercube run <task> --agent console --agent-kit {name} --agent-cmd '...'")


def cmd_console(a):
    """Write a console for a run that had no terminal, from its trace (a reconstruction, labelled as one)."""
    from . import console
    from .trace import read_events
    for d in a.run_dirs:
        d = Path(d)
        meta = json.loads((d / console.META).read_text()) if (d / console.META).exists() else {}
        if (d / console.CAST).exists() and (not a.force or meta.get("mode") != "reenacted"):  # never a recording
            print(f"{d.name}: has a {meta.get('mode', 'recorded')} console already")
            continue
        man = json.loads((d / "manifest.json").read_text()) if (d / "manifest.json").exists() else {}
        actor = "reference" if (man.get("agent") or {}).get("adapter") == "reference" else "agent"
        meta = console.reenact(read_events(d / "trace.jsonl"), d / console.CAST, actor=actor,
                               title=(man.get("task") or {}).get("id"))
        print(f"{d.name}: " + (f"reenacted, {meta['events']} events" if meta else "no agent in its trace"))


def cmd_peek(a):
    from . import peek
    for d in a.run_dirs:
        print(peek.render(Path(d), show_output=a.output))
        print()


def cmd_regrade(a):
    from . import regrade
    if a.at is None and a.checkpoint is None:
        sys.exit("give --at <seq> (a trace.jsonl seq) or --checkpoint <n>")
    r = regrade.regrade(Path(a.run_dir), seq=a.at, n=a.checkpoint, keep=a.keep)
    i = r["info"]
    print(f"at seq {i['at_seq']} (checkpoint {i['checkpoint']}" + (f", phase \"{i['phase']}\"" if i["phase"] else "")
          + f"): {'PASS' if i['passed'] else 'FAIL'} score {i['score']} in {i['seconds']}s")
    for cid, c in i["checks"].items():
        print(f"  {'skip' if c['skipped'] else ('pass' if c['passed'] else 'FAIL'):<4}  {cid}  {c['score']}")
    print("image:", i["image"])
    for n in i["notes"]:
        print("note:", n)
    print("->", r["dir"])


def cmd_timeline(a):
    from . import timeline
    data = timeline.build(Path(a.run_dir), every=a.every, refine=not a.no_refine, parallel=a.parallel)
    print(timeline.render(data))


def cmd_run(a):
    import random
    import signal
    import time
    from concurrent.futures import ThreadPoolExecutor

    from . import pausing

    jobs = []
    for t in _tasks(a.tasks):
        if t.status != "ready":
            print(f"skip {t.id} ({t.status})")
            continue
        jobs += [(t, (i + 1, a.repeat)) for i in range(a.repeat)]
    if a.resume:
        if not a.campaign:
            sys.exit("--resume picks a campaign up where it left off: give its --campaign id")
        done = pausing.graded(settings.runs_dir, a.campaign)
        todo = set(pausing.remaining([t.id for t, _ in jobs], a.repeat, done))
        print(f"resuming {a.campaign}: {len(jobs) - len(todo)} of {len(jobs)} attempts already graded", flush=True)
        jobs = [j for j in jobs if (j[0].id, j[1]) in todo]
    if a.shuffle:
        random.shuffle(jobs)
    if len(jobs) > 1 and a.label and not a.campaign and a.agent not in ("noop", "reference"):
        print("note: a series meant to be compared belongs in a campaign (progress page, report, series comparison):\n"
              "      hypercube campaign start --label ... --agent-cmd ... all    (see `hypercube campaign start -h`)",
              file=sys.stderr)
    # SIGTERM (the control room's stop) winds every run down cleanly: sandboxes destroyed, runs recorded as stopped.
    # With the campaign's pause file there, it is a pause "now": the interrupted runs are re-run on resume.
    def wind_down(*_):
        if pausing.pause_asked(settings.runs_dir, a.campaign):
            runner.STOP_REASON = "paused"
        runner.STOP.set()
    signal.signal(signal.SIGTERM, wind_down)

    diag = _diagnostics(a)
    watch = None
    if a.agent in ("command", "console", "openai-tools"):
        from . import inference
        url = inference.server_for(explicit=a.model_server, model_log=a.model_log, endpoint=a.endpoint,
                                   command=a.agent_cmd, relays=a.agent_relay)
        if url:
            def lost(info):   # the model server stopped answering: cut every attempt off, start no new one
                print(f"inference lost: the model server at {info['url']} does not answer ({info['detail']}); "
                      "the attempts under way are cut off and run again when it answers", flush=True)
                if runner.STOP_REASON == "stopped":
                    runner.STOP_REASON = "inference"
                runner.STOP.set()
            watch = inference.Watch(url, on_lost=lost).start()
            runner.WATCH = watch
            print(f"watching the model server at {url}", flush=True)

    def one(job):
        t, rep = job
        if runner.STOP.is_set():
            return None
        if pausing.pause_asked(settings.runs_dir, a.campaign):   # paused: the runs under way finish, no new one starts
            return None
        return runner.run(t, _adapter(a), keep=a.keep, timeout_minutes=a.timeout, label=a.label, campaign=a.campaign,
                          max_commands=a.max_commands, cpus=a.cpus, memory=a.memory, diagnostics=diag,
                          repeat=rep)

    if a.parallel > 1:
        with ThreadPoolExecutor(max_workers=a.parallel) as pool:
            done = list(pool.map(one, jobs))
    else:
        done = [one(t) for t in jobs]
    done = [r for r in done if r is not None]
    cut = [r["manifest"]["inference_lost"] for r in done if r["manifest"].get("inference_lost")]
    if watch is not None:
        watch.stop()
    if watch is not None and watch.lost and not cut:   # it went away between attempts: none was cut, none started
        cut_n, last = 0, watch.lost
    else:
        cut_n, last = len(cut), (cut[-1] if cut else None)
    if last:
        # not verdicts: a campaign is held until the model answers again, then runs these attempts again
        print(f"{cut_n} attempt(s) lost their model and were not graded"
              + ("; the campaign waits for the model server, then runs them again" if a.campaign
                 else "; run them again once the model server answers"), flush=True)
        if a.campaign:
            pausing.note_inference(settings.runs_dir, a.campaign, {**last, "cut": cut_n, "at": time.time(),
                                                                    "lost": bool(watch and watch.lost)})
        sys.exit(pausing.INFERENCE_EXIT)
    results = [r["result"] for r in done]
    sys.exit(0 if results and all(r.get("passed") for r in results) else 1)


def cmd_validate(a):
    """A task is valid when the untouched start state fails and the reference solution passes."""
    bad = 0
    for t in _tasks(a.tasks):
        if t.status != "ready":
            print(f"SKIP  {t.id}: {t.status}")
            continue
        noop = runner.run(t, adapters.NoopAdapter(), label="validate", quiet=True)["result"]
        ref = runner.run(t, adapters.ReferenceAdapter(), keep=a.keep, label="validate", quiet=True)["result"]
        ok = (not noop.get("passed")) and ref.get("passed") and ref.get("score", 0) >= 0.999 \
            and not noop.get("infra_errors") and not ref.get("infra_errors")
        bad += not ok
        print(f"{'OK   ' if ok else 'FAIL '} {t.id}: noop score={noop.get('score')} passed={noop.get('passed')} | "
              f"reference score={ref.get('score')} passed={ref.get('passed')}")
        if not ok:
            for c in ref.get("checks", []):
                if not c["passed"] and not c["skipped"]:
                    print(f"        reference failed {c['id']}: {c['detail'][:300]}")
            for c in noop.get("checks", []):
                if c.get("infra_error"):
                    print(f"        noop infra error {c['id']}: {c['detail'][:300]}")
    sys.exit(1 if bad else 0)


def cmd_report(a):
    if a.html:
        from . import html_report
        mets = report.all_metrics(Path(a.runs or settings.runs_dir), a.recompute, include_baselines=a.baselines)
        if a.versus is not None:
            keep = {a.label, *[v for v in a.versus.split(",") if v]}
            mets = [m for m in mets if report.who(m) in keep or (a.baselines and (m.get("agent") or {}).get("adapter") in ("noop", "reference"))]
        spec = html_report.write(mets, Path(a.html), subject=a.label, title=a.title, redacted=not a.no_redact)
        if spec.get("_redactions"):
            print(f"masked {spec['_redactions']} email address(es) or HC_REDACT strings")
        print(f"{a.html}: {spec['verdict']['headline']} ({len(spec['details'])} runs with drill-downs)")
        return
    if a.spread:
        print(report.spread_report(Path(a.runs or settings.runs_dir), a.label, "json" if a.format == "json" else "text",
                                   a.baselines))
        return
    print(report.table(Path(a.runs or settings.runs_dir), a.format, by=a.by, label=a.label,
                       recompute=a.recompute, baselines=a.baselines))


def cmd_metrics(a):
    for d in a.run_dirs:
        print(report.show(Path(d), recompute=a.recompute))
        print()


def cmd_compare(a):
    print(report.compare(Path(a.runs or settings.runs_dir), a.a, a.b, a.format, a.include_not_comparable))


def cmd_export(a):
    n = report.export(Path(a.runs or settings.runs_dir), Path(a.out), recompute=a.recompute)
    print(f"{n} runs -> {a.out}")


def cmd_replay(a):
    print(report.replay(Path(a.run_dir), show_output=not a.no_output))


def _control(path: str, body: dict | None = None, url: str | None = None):
    """Talk to the control room on this machine (`hypercube serve`). Signs in with the local access key when
    the room asks for one."""
    import os
    import urllib.error
    import urllib.request
    from http.cookiejar import CookieJar
    base = (url or os.environ.get("HC_CONTROL_URL") or "http://127.0.0.1:7480").rstrip("/")
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}), urllib.request.HTTPCookieProcessor(CookieJar()))

    def call(p, b):
        req = urllib.request.Request(base + p, data=None if b is None else json.dumps(b).encode(),
                                     headers={"content-type": "application/json"}, method="GET" if b is None else "POST")
        with opener.open(req, timeout=30) as r:
            return json.loads(r.read() or b"null")
    try:
        try:
            return call(path, body)
        except urllib.error.HTTPError as e:
            if e.code != 401:
                raise
            from .control.auth import Auth
            call("/api/login", {"key": Auth().key})
            return call(path, body)
    except urllib.error.HTTPError as e:
        detail = e.read().decode("utf-8", "replace")[:800]
        sys.exit(f"the control room refused ({e.code}): {detail}")
    except (urllib.error.URLError, OSError) as e:
        sys.exit(f"no control room answered at {base} ({e}). Start it with `hypercube serve`, or set HC_CONTROL_URL.")


def _campaign_line(c: dict) -> str:
    p = c.get("progress") or {}
    return (f"{c['id']}  {c.get('status', '?'):8} {c.get('label', ''):24} {p.get('passed', 0)}/{p.get('total', 0)} cleared"
            f"  {p.get('done', 0)} done" + (f"  score {c['score']:.2f}" if isinstance(c.get("score"), (int, float)) else ""))


def cmd_campaign(a):
    if a.action == "list":
        for c in _control("/api/campaigns", url=a.url):
            print(_campaign_line(c))
        return
    if a.action == "status":
        c = _control(f"/api/campaigns/{a.id}", url=a.url)
        print(_campaign_line(c))
        for rid in c.get("run_ids") or []:
            print("  ", rid)
        return
    agent = {"adapter": a.agent}
    if a.agent == "command":
        if not a.agent_cmd:
            sys.exit("--agent-cmd is required with --agent command")
        agent.update(command=a.agent_cmd, raw_prompt=a.raw_prompt)
    elif a.agent == "console":
        if not a.agent_cmd:
            sys.exit("--agent-cmd is required with --agent console")
        if any("=" in e for e in a.agent_env or []):
            sys.exit("--agent-env takes a NAME here, not NAME=VALUE: a campaign's settings are saved, so the value stays in "
                     "the control room's environment (~/.config/hypercube/control.env)")
        agent.update(command=a.agent_cmd, kit=a.agent_kit, size=a.console_size, env=a.agent_env or [], relay=a.agent_relay or [],
                     allow=[h for part in a.agent_allow or [] for h in part.split(",") if h.strip()])
    elif a.agent == "openai-tools":
        agent.update(endpoint=a.endpoint, model=a.model, **({"max_steps": a.max_steps} if a.max_steps else {}))
    if not a.label and not (a.harness and a.model):
        sys.exit("give --label, or --harness and --model")
    cfg = {"label": a.label or "", "subject": {"harness": a.harness, "model": a.model, "setup": a.setup or []}, "tasks": a.tasks or ["all"], "repeat": a.repeat, "parallel": a.parallel,
           "order": "shuffled" if a.shuffle else "listed", "agent": agent, "notes": a.notes or "",
           "limits": {"timeout_minutes": a.timeout, "max_commands": a.max_commands},
           "diagnostics": {"checkpoints": a.checkpoints or a.diagnose, "phases": a.phases or a.diagnose,
                           "grader_detail": a.grader_detail or a.diagnose, "model_log": a.model_log},
           "warden": {"enabled": not a.no_report}, "model_server": a.model_server,
           "model_restart": a.model_restart}
    c = _control("/api/campaigns", cfg, url=a.url)
    import os
    base = (a.url or os.environ.get("HC_CONTROL_URL") or "http://127.0.0.1:7480").rstrip("/")
    base += (_control("/api/session", url=a.url) or {}).get("base") or ""    # the room may be served under a path
    print(f"campaign {c['id']} is {c.get('status')}: {(c.get('progress') or {}).get('total', '?')} attempts")
    print(f"watch it: {base}/#/campaign/{c['id']}")
    if a.wait:
        import time
        while c.get("status") in ("queued", "running", "paused"):   # paused is not ended: it resumes
            time.sleep(5)
            c = _control(f"/api/campaigns/{c['id']}", url=a.url)
        print(_campaign_line(c))
        sys.exit(0 if c.get("status") == "done" else 1)


def _hold_lines(h: dict) -> list[str]:
    out = [f"the cube is {'held since ' + _when(h['since']) if h.get('held') else 'running freely'}"
           + (" (paused now: attempts under way were cut off and run again on resume)" if h.get("now") else "")]
    if h.get("running"):
        out.append(f"still finishing: {', '.join(h['running'])}" + (" (it starts no new attempt)" if h.get("held") else ""))
    if h.get("paused"):
        out.append(f"paused, resumes first: {', '.join(h['paused'])}")
    if h.get("queued"):
        out.append(f"queued behind it: {h['queued']}")
    if h.get("held"):
        out.append("nothing is under way: safe to shut the control room or the machine down" if h.get("quiet")
                   else "work is still under way: wait for it (`hypercube pause --wait`) before shutting the machine down")
    return out


def _when(ts) -> str:
    from datetime import datetime
    return datetime.fromtimestamp(ts).astimezone().strftime("%Y-%m-%d %H:%M %Z") if ts else "?"


def cmd_pause(a):
    h = _control("/api/pause", {"now": a.now}, url=a.url)
    if a.wait:
        import time
        while not h.get("quiet"):
            time.sleep(3)
            h = _control("/api/hold", url=a.url)
    print("\n".join(_hold_lines(h)))


def cmd_resume(a):
    h = _control("/api/resume", {}, url=a.url)
    print("\n".join(_hold_lines(h)))


def cmd_shots(a):
    from . import reshoot
    problem = None if a.dry_run else dk.available()
    if problem:
        sys.exit(f"docker: {problem}")
    notes = reshoot.run(Path(a.runs or settings.runs_dir), a.run_ids or None, a.task, a.force, a.retry, a.dry_run)
    if not a.dry_run:
        print(f"{sum(1 for n in notes if n['ok'])} of {len(notes)} runs photographed")


def cmd_doctor(a):
    problem = dk.available()
    print("docker:", "ok" if not problem else problem)
    if not problem:
        print("buildx:", "ok (BuildKit)" if dk.has_buildx() else
              "missing; using the legacy builder (works, slower; install docker-buildx for BuildKit)")
    print("base image:", settings.base_image)
    print("build proxy:", settings.build_proxy or "-", "| build CA:", settings.build_ca or "-")
    try:
        import playwright  # noqa: F401
        print("playwright (browser graders): ok")
    except ImportError:
        print("playwright (browser graders): missing -> pip install 'thehypercube[browser]' && playwright install chromium")
    for t in taskmod.discover():
        print(f"task {t.id}: {t.status}")
    sys.exit(1 if problem else 0)


def cmd_serve(a):
    try:
        from .control import server
    except ImportError as e:
        sys.exit(f"the control room needs its extras: pip install -e '.[control]'  ({e})")
    if a.install_service:
        from .control import service
        from .control.auth import Auth
        runs = Path(a.runs) if a.runs else server.default_runs_dir()
        base = server.clean_base(a.base_path)
        print("\n".join(service.install(a.port, runs, no_auth=a.no_auth, base_path=base)))
        if a.no_auth:
            print(f"open:     http://127.0.0.1:{a.port}{base}/   (no sign-in)")
        else:
            print(f"sign in:  http://127.0.0.1:{a.port}{base}/login?key={Auth(new_key=a.new_key).key}")
        return
    server.serve(host=a.host, port=a.port, runs_dir=Path(a.runs) if a.runs else None, new_key=a.new_key,
                 no_auth=a.no_auth, base_path=a.base_path)


def build_parser():
    """The whole command line. skills/hypercube/SKILL.md documents every command and flag in it (a test checks)."""
    p = argparse.ArgumentParser(prog="hypercube", description="Sandboxed, fully logged agent evaluation suite")
    sub = p.add_subparsers(dest="cmd", required=True)
    sub.add_parser("list", help="list tasks").set_defaults(fn=cmd_list)
    sub.add_parser("doctor", help="check docker, images and optional tools").set_defaults(fn=cmd_doctor)
    b = sub.add_parser("build", help="build task images")
    b.add_argument("tasks", nargs="*")
    b.set_defaults(fn=cmd_build)
    for name, fn, hlp in (("run", cmd_run, "run tasks with an agent"),
                          ("validate", cmd_validate, "prove each task: noop fails, reference passes")):
        r = sub.add_parser(name, help=hlp)
        r.add_argument("tasks", nargs="*")
        r.add_argument("--keep", action="store_true", help="keep containers for inspection")
        if name == "run":
            r.add_argument("--agent", default="noop", choices=["noop", "reference", "command", "openai-tools", "console"])
            r.add_argument("--agent-cmd", help="command template for --agent command (see adapters.py)")
            r.add_argument("--raw-prompt", action="store_true", help="don't prepend the sandbox preamble")
            r.add_argument("--endpoint", help="OpenAI-compatible base URL, e.g. http://localhost:8091/v1")
            r.add_argument("--model")
            r.add_argument("--api-key")
            r.add_argument("--max-steps", type=int)
            r.add_argument("--timeout", type=float, help="override the task's time limit, minutes")
            r.add_argument("--repeat", type=int, default=1, metavar="N", help="run each task N times, each in a fresh sandbox")
            r.add_argument("--label")
            r.add_argument("--max-commands", type=int, help="override the task's command budget")
            r.add_argument("--cpus", type=float, help="override the sandbox's CPU limit")
            r.add_argument("--memory", help="override the sandbox's memory limit, e.g. 4g")
            r.add_argument("--parallel", type=int, default=1, help="runs at once (resource metrics are cleanest at 1)")
            r.add_argument("--shuffle", action="store_true", help="run the tasks in a random order")
            r.add_argument("--campaign", help="an id tying these runs to one launch (set by the control room)")
            r.add_argument("--model-server", metavar="URL",
                           help="the model server to watch (default: the run's own local model address, if any; "
                                "`off` to not watch): an attempt during which it stops answering is not graded")
            r.add_argument("--resume", action="store_true",
                           help="with --campaign: run only the attempts that campaign has no graded run for yet")
            c = r.add_argument_group("console mode (--agent console: the agent works inside the room; README, \"Console mode\")")
            c.add_argument("--agent-kit", metavar="NAME", help="the agent's kit, built with `hypercube kit` (or any image with an /opt/agent volume)")
            c.add_argument("--agent-allow", action="append", metavar="HOSTS", help="hosts the agent's model calls may reach, comma-separated")
            c.add_argument("--agent-relay", action="append", metavar="PORT", help="forward model-host:PORT in the room to that port on this machine (or PORT=HOST:PORT)")
            c.add_argument("--agent-env", action="append", metavar="NAME[=VALUE]", help="a variable for the agent process only, such as an API key; a bare NAME is taken from this environment")
            c.add_argument("--console-size", metavar="COLSxROWS", help="the recorded terminal's size (default 120x36)")
            d = r.add_argument_group("harness diagnostics (all off by default; README, \"Harness diagnostics\")")
            d.add_argument("--diagnose", action="store_true",
                           help="turn on --checkpoints, --phases and --grader-detail together")
            d.add_argument("--checkpoints", action="store_true",
                           help="after each command that changed files, keep the changed paths (for regrade and timeline)")
            d.add_argument("--phases", nargs="?", const="busy,status", metavar="TYPES",
                           help="label every trace event with the agent's latest status line; TYPES are the stdout "
                                "event types that count as status (default busy,status)")
            d.add_argument("--grader-detail", action="store_true",
                           help="save each failed check's full assertion, expected, actual and output in grades.json")
            d.add_argument("--model-log", metavar="UPSTREAM_URL",
                           help="record every model call through a host-side pass-through proxy to UPSTREAM_URL; the "
                                "agent gets HC_MODEL_URL (and HC_MODEL_BASE) to call instead; writes model.jsonl")
            d.add_argument("--budget-exempt-tag", action="append", metavar="TAG",
                           help="experiments only: commands tagged ': TAG;' don't count toward the budget; the run "
                                "is marked not comparable")
        r.set_defaults(fn=fn)
    cp = sub.add_parser("campaign", help="run a series through the control room, so series can be compared",
                        description="A campaign is one launch: one subject, a list of rooms, attempts per room. It gets a "
                                    "progress page, a report when it ends, and can be compared with other series. "
                                    "Needs `hypercube serve` running on this machine.")
    cps = cp.add_subparsers(dest="action", required=True)
    st = cps.add_parser("start", help="queue a campaign")
    st.add_argument("tasks", nargs="*", help="room ids, or `all` (the default)")
    st.add_argument("--label", help="a nickname for the subject; optional when --harness and --model are given")
    st.add_argument("--harness", help="the program that drives the model (pi, claude, ...); read from the command when left out")
    st.add_argument("--setup", action="append", metavar="NOTE", help="what else is different this time, e.g. 'low effort'; repeatable")
    st.add_argument("--agent", default="command", choices=["noop", "reference", "command", "console", "openai-tools"])
    st.add_argument("--agent-cmd", help="command template for --agent command or console")
    st.add_argument("--agent-kit", metavar="NAME", help="console: the agent's kit, built with `hypercube kit`")
    st.add_argument("--agent-allow", action="append", metavar="HOSTS", help="console: hosts the agent's model calls may reach, comma-separated")
    st.add_argument("--agent-relay", action="append", metavar="PORT", help="console: forward model-host:PORT in the room to that port on this machine")
    st.add_argument("--agent-env", action="append", metavar="NAME", help="console: a variable from the control room's environment for the agent process only")
    st.add_argument("--console-size", metavar="COLSxROWS", help="console: the recorded terminal's size (default 120x36)")
    st.add_argument("--diagnose", action="store_true", help="turn on --checkpoints, --phases and --grader-detail for every run")
    st.add_argument("--checkpoints", action="store_true", help="keep the graded paths after each command (for regrade and timeline)")
    st.add_argument("--phases", action="store_true", help="label events with the agent's latest status line")
    st.add_argument("--grader-detail", action="store_true", help="keep each failed check's expected, actual and output")
    st.add_argument("--model-log", metavar="UPSTREAM_URL", help="record every model call through a pass-through proxy to this server")
    st.add_argument("--model-restart", metavar="CMD", help="a command that restarts the model server (e.g. `llamactl restart "
                    "<profile>`): run by the control room when the server stays silent, at most twice per campaign")
    st.add_argument("--model-server", metavar="URL", help="the model server to watch (default: the campaign's own local model "
                    "address, if any; `off` to not watch): attempts that lose it are not graded and the campaign waits for it")
    st.add_argument("--raw-prompt", action="store_true")
    st.add_argument("--endpoint")
    st.add_argument("--model", help="the model being tested; with --harness it names the subject")
    st.add_argument("--max-steps", type=int)
    st.add_argument("--repeat", type=int, default=1, help="attempts per room")
    st.add_argument("--parallel", type=int, default=1)
    st.add_argument("--shuffle", action="store_true")
    st.add_argument("--timeout", type=float, help="override each room's time limit, minutes")
    st.add_argument("--max-commands", type=int)
    st.add_argument("--notes", help="what this series changes; shown beside it everywhere")
    st.add_argument("--no-report", action="store_true", help="do not have the Warden write a report at the end")
    st.add_argument("--wait", action="store_true", help="block until the campaign ends")
    cps.add_parser("list", help="every campaign, newest first")
    cps.add_parser("status", help="one campaign").add_argument("id")
    for x in cps.choices.values():
        x.add_argument("--url", help="the control room's address (default http://127.0.0.1:7480, or HC_CONTROL_URL)")
    cp.set_defaults(fn=cmd_campaign)
    pz = sub.add_parser("pause", help="hold the cube: the running campaign starts no new attempt, so it can be shut down",
                        description="Holds the cube through the control room. The attempt under way finishes (or, with "
                                    "--now, is cut off and run again on resume), nothing new starts, and the hold "
                                    "survives a restart of the control room or the machine. `hypercube resume` releases it.")
    pz.add_argument("--now", action="store_true", help="cut the attempts under way off now; they run again from the start on resume")
    pz.add_argument("--wait", action="store_true", help="block until nothing is under way (safe to shut down)")
    pz.set_defaults(fn=cmd_pause)
    rs = sub.add_parser("resume", help="release the cube: a paused campaign carries on from its next unfinished attempt")
    rs.set_defaults(fn=cmd_resume)
    for x in (pz, rs):
        x.add_argument("--url", help="the control room's address (default http://127.0.0.1:7480, or HC_CONTROL_URL)")
    sh = sub.add_parser("shots", help="take the screenshots of finished runs that have none, from the files they left")
    sh.add_argument("run_ids", nargs="*", help="runs to photograph (default: every finished run without screenshots)")
    sh.add_argument("--task", help="only runs of this room")
    sh.add_argument("--runs")
    sh.add_argument("--force", action="store_true", help="retake even where screenshots exist")
    sh.add_argument("--retry", action="store_true", help="try again the runs that could not be photographed before")
    sh.add_argument("--dry-run", action="store_true", help="say what would be tried, and what cannot be and why")
    sh.set_defaults(fn=cmd_shots)
    rp = sub.add_parser("report", help="results table across runs")
    rp.add_argument("--runs")
    rp.add_argument("--format", choices=["text", "md", "json", "csv"], default="text")
    rp.add_argument("--by", choices=["task", "agent"], default="task", help="one row per task, or per agent/label")
    rp.add_argument("--label", help="only runs with this label")
    rp.add_argument("--baselines", action="store_true", help="include noop and reference runs")
    rp.add_argument("--recompute", action="store_true", help="recompute metrics.json for every run")
    rp.add_argument("--spread", action="store_true",
                    help="per task: pass rate, per-check pass rate, and the spread of minutes, model calls and commands "
                         "over repeated runs (run --repeat N)")
    rp.add_argument("--html", metavar="FILE", help="write an interactive HTML report about --label (default: the label with the "
                    "most tasks), next to every other label; see docs/report-template.md")
    rp.add_argument("--versus", metavar="LABELS", help="with --html: compare only against these comma-separated labels ('' for none)")
    rp.add_argument("--no-redact", action="store_true", help="with --html: keep email addresses and HC_REDACT strings unmasked")
    rp.add_argument("--title", help="with --html: the report's title")
    rp.set_defaults(fn=cmd_report)
    mt = sub.add_parser("metrics", help="every metric for one or more runs")
    mt.add_argument("run_dirs", nargs="+")
    mt.add_argument("--recompute", action="store_true")
    mt.set_defaults(fn=cmd_metrics)
    cp = sub.add_parser("compare", help="two labels or agents side by side, per task and per check, with run counts; "
                                       "differences within the run-to-run spread are flagged")
    cp.add_argument("a")
    cp.add_argument("b")
    cp.add_argument("--runs")
    cp.add_argument("--format", choices=["text", "json"], default="text")
    cp.add_argument("--include-not-comparable", action="store_true",
                    help="keep runs that used --budget-exempt-tag (left out by default)")
    cp.set_defaults(fn=cmd_compare)
    ex = sub.add_parser("export", help="all runs' metrics as one CSV or JSONL file")
    ex.add_argument("out", help="path ending in .csv or .jsonl")
    ex.add_argument("--runs")
    ex.add_argument("--recompute", action="store_true")
    ex.set_defaults(fn=cmd_export)
    sv = sub.add_parser("serve", help="the control room: browse, launch and watch runs in a browser (docs/control-room.md)")
    sv.add_argument("--host", default="127.0.0.1", help="address to bind (default loopback; publish with `tailscale serve`)")
    sv.add_argument("--port", type=int, default=7480)
    sv.add_argument("--runs")
    sv.add_argument("--new-key", action="store_true", help="replace the access key and print a fresh login link")
    sv.add_argument("--no-auth", action="store_true",
                    help="no sign-in: for a server only you can reach (loopback, your own tailnet). Loopback hosts only")
    sv.add_argument("--base-path", default="", help="serve under a path, e.g. /hypercube, behind `tailscale serve --set-path`")
    sv.add_argument("--install-service", action="store_true",
                    help="install and start it as a systemd user service, with this shell's PATH and HC_* settings")
    sv.set_defaults(fn=cmd_serve)
    rg = sub.add_parser("regrade", help="grade a run as it stood after a given command (needs --checkpoints)")
    rg.add_argument("run_dir")
    rg.add_argument("--at", type=int, metavar="SEQ", help="the trace.jsonl seq to grade the state after")
    rg.add_argument("--checkpoint", type=int, metavar="N", help="or a checkpoint number from checkpoints/index.jsonl")
    rg.add_argument("--keep", action="store_true", help="keep the container for inspection")
    rg.set_defaults(fn=cmd_regrade)
    tl = sub.add_parser("timeline", help="grade a run at every N-th checkpoint: when each check first passed, last "
                                         "changed, and what broke it")
    tl.add_argument("run_dir")
    tl.add_argument("--every", type=int, default=1, metavar="N", help="grade every N-th checkpoint (default 1)")
    tl.add_argument("--no-refine", action="store_true", help="don't narrow changes down between sampled points")
    tl.add_argument("--parallel", type=int, default=1, help="regrades at once")
    tl.set_defaults(fn=cmd_timeline)
    kt = sub.add_parser("kit", help="build an agent kit for console mode, from a folder or an npm package")
    kt.add_argument("kind", choices=["dir", "npm"])
    kt.add_argument("source", help="a folder with bin/<launcher>, or an npm package such as @scope/agent@1.2.3")
    kt.add_argument("--name", help="the kit's name (default: from the source)")
    kt.add_argument("--node-image", default=os.environ.get("HC_NODE_IMAGE", "node:22-bookworm-slim"))
    kt.set_defaults(fn=cmd_kit)
    cn = sub.add_parser("console", help="reenact a console from the trace of a run that had no terminal")
    cn.add_argument("run_dirs", nargs="+")
    cn.add_argument("--force", action="store_true", help="rewrite a console that is already there")
    cn.set_defaults(fn=cmd_console)
    pk = sub.add_parser("peek", help="what a harness developer wants from one run: budget by tag, repeats, model "
                                     "calls, phases, and why each failed check failed")
    pk.add_argument("run_dirs", nargs="+")
    pk.add_argument("--output", action="store_true", help="include failed graders' full output")
    pk.set_defaults(fn=cmd_peek)
    rl = sub.add_parser("replay", help="step through one run's commands")
    rl.add_argument("run_dir")
    rl.add_argument("--no-output", action="store_true")
    rl.set_defaults(fn=cmd_replay)
    return p


def main(argv=None):
    a = build_parser().parse_args(argv)
    try:
        a.fn(a)
    except taskmod.TaskError as e:
        sys.exit(f"task error: {e}")
    except dk.DockerError as e:
        sys.exit(f"docker error: {e}")


if __name__ == "__main__":
    main()
