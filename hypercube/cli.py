"""hypercube: command-line entry point."""

from __future__ import annotations

import argparse
import json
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
                         model=a.model, api_key=a.api_key, max_steps=a.max_steps)


def cmd_run(a):
    results = []
    for t in _tasks(a.tasks):
        if t.status != "ready":
            print(f"skip {t.id} ({t.status})")
            continue
        for _ in range(a.repeat):
            out = runner.run(t, _adapter(a), keep=a.keep, timeout_minutes=a.timeout, label=a.label)
            results.append(out["result"])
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
    print(report.table(Path(a.runs or settings.runs_dir), a.format, by=a.by, label=a.label,
                       recompute=a.recompute, baselines=a.baselines))


def cmd_metrics(a):
    for d in a.run_dirs:
        print(report.show(Path(d), recompute=a.recompute))
        print()


def cmd_compare(a):
    print(report.compare(Path(a.runs or settings.runs_dir), a.a, a.b, a.format))


def cmd_export(a):
    n = report.export(Path(a.runs or settings.runs_dir), Path(a.out), recompute=a.recompute)
    print(f"{n} runs -> {a.out}")


def cmd_replay(a):
    print(report.replay(Path(a.run_dir), show_output=not a.no_output))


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


def main(argv=None):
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
            r.add_argument("--agent", default="noop", choices=["noop", "reference", "command", "openai-tools"])
            r.add_argument("--agent-cmd", help="command template for --agent command (see adapters.py)")
            r.add_argument("--raw-prompt", action="store_true", help="don't prepend the sandbox preamble")
            r.add_argument("--endpoint", help="OpenAI-compatible base URL, e.g. http://localhost:8091/v1")
            r.add_argument("--model")
            r.add_argument("--api-key")
            r.add_argument("--max-steps", type=int)
            r.add_argument("--timeout", type=float, help="override the task's time limit, minutes")
            r.add_argument("--repeat", type=int, default=1)
            r.add_argument("--label")
        r.set_defaults(fn=fn)
    rp = sub.add_parser("report", help="results table across runs")
    rp.add_argument("--runs")
    rp.add_argument("--format", choices=["text", "md", "json", "csv"], default="text")
    rp.add_argument("--by", choices=["task", "agent"], default="task", help="one row per task, or per agent/label")
    rp.add_argument("--label", help="only runs with this label")
    rp.add_argument("--baselines", action="store_true", help="include noop and reference runs")
    rp.add_argument("--recompute", action="store_true", help="recompute metrics.json for every run")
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
    cp = sub.add_parser("compare", help="two labels or agents side by side, per task")
    cp.add_argument("a")
    cp.add_argument("b")
    cp.add_argument("--runs")
    cp.add_argument("--format", choices=["text", "json"], default="text")
    cp.set_defaults(fn=cmd_compare)
    ex = sub.add_parser("export", help="all runs' metrics as one CSV or JSONL file")
    ex.add_argument("out", help="path ending in .csv or .jsonl")
    ex.add_argument("--runs")
    ex.add_argument("--recompute", action="store_true")
    ex.set_defaults(fn=cmd_export)
    rl = sub.add_parser("replay", help="step through one run's commands")
    rl.add_argument("run_dir")
    rl.add_argument("--no-output", action="store_true")
    rl.set_defaults(fn=cmd_replay)
    a = p.parse_args(argv)
    try:
        a.fn(a)
    except taskmod.TaskError as e:
        sys.exit(f"task error: {e}")
    except dk.DockerError as e:
        sys.exit(f"docker error: {e}")


if __name__ == "__main__":
    main()
