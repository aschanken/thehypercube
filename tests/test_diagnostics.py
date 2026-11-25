"""Harness diagnostics: command tags and budget, phase labels, grader detail, blame and peek. No Docker needed."""
import json

import pytest

from hypercube import metrics, peek
from hypercube.blame import last_touch, matches
from hypercube.grading import CheckResult, check_reads
from hypercube.sandbox import BUDGET_SPENT, Sandbox, SandboxClosed
from hypercube.tags import command_tag
from hypercube.trace import EventLog, Phases, read_events


def test_command_tags():
    assert command_tag(": sync; git status") == "sync"
    assert command_tag("  :listing;ls -la") == "listing"
    assert command_tag(": chunk-3.review ; ls") == "chunk-3.review"
    assert command_tag(": hc-lad sync; cat a") == "hc-lad sync"
    assert command_tag(":  hc-lad   sync; cat a") == "hc-lad sync"
    assert command_tag("ls; : sync;") == "agent"
    assert command_tag(": just a comment") == "agent"
    assert command_tag("") == "agent" and command_tag(None) == "agent"


def test_phases_follow_status_events(tmp_path):
    ph = Phases()
    trace = EventLog(tmp_path / "trace.jsonl", "r", phase=ph)
    transcript = EventLog(tmp_path / "transcript.jsonl", "r", phase=ph)
    transcript.listeners.append(ph.listen)
    trace.emit("agent", "exec.end", cmd="ls")
    transcript.emit("agent", "stdout.json", event={"type": "busy", "text": "chunk 3/4: review"})
    trace.emit("agent", "exec.end", cmd="pytest")
    transcript.emit("agent", "stdout.json", event={"type": "token", "text": "ignored"})
    transcript.emit("agent", "stdout", line='{"type": "status"}')
    trace.emit("agent", "exec.end", cmd="git commit")
    trace.close(), transcript.close()
    assert [e["phase"] for e in read_events(tmp_path / "trace.jsonl")] == [None, "chunk 3/4: review", "chunk 3/4: review"]


def test_no_phase_key_when_off(tmp_path):
    log = EventLog(tmp_path / "t.jsonl", "r")
    log.emit("agent", "exec.end", cmd="ls")
    log.close()
    assert "phase" not in read_events(tmp_path / "t.jsonl")[0]


def test_custom_phase_types():
    ph = Phases(["progress"])
    ph.listen({"kind": "stdout.json", "data": {"event": {"type": "busy", "text": "no"}}})
    ph.listen({"kind": "stdout.json", "data": {"event": {"type": "progress", "message": "builder"}}})
    assert ph() == "builder"


def _sandbox(tmp_path, limit, exempt=()):
    sb = Sandbox("r", "img", EventLog(tmp_path / "trace.jsonl", "r"), resources={})
    sb.open_for_agent(None, limit)
    sb.budget_exempt_tags = set(exempt)
    return sb


def test_budget_spent_is_recorded_once_and_named(tmp_path):
    sb = _sandbox(tmp_path, 2)
    sb._check_agent_budget("ls")
    sb._last_agent_seq = 7
    sb._check_agent_budget("ls")
    for _ in range(3):
        with pytest.raises(SandboxClosed, match=BUDGET_SPENT):
            sb._check_agent_budget("ls")
    sb.trace.close()
    ev = [e for e in read_events(tmp_path / "trace.jsonl") if e["kind"] == "budget.exhausted"]
    assert len(ev) == 1 and ev[0]["data"]["seq"] == 7 and ev[0]["data"]["limit"] == 2
    assert sb.budget_exhausted["refused"] == 3 and sb.command_count == 2


def test_exempt_tags_skip_the_budget(tmp_path):
    sb = _sandbox(tmp_path, 1, exempt=["sync"])
    for _ in range(5):
        sb._check_agent_budget(": sync; git status")
    sb._check_agent_budget("ls")
    with pytest.raises(SandboxClosed):
        sb._check_agent_budget("ls")
    assert sb.exempt_count == 5 and sb.command_count == 1


def _run(tmp_path, trace, grades=None, manifest=None):
    (tmp_path / "trace.jsonl").write_text("".join(json.dumps(e) + "\n" for e in trace))
    (tmp_path / "manifest.json").write_text(json.dumps({"run_id": "r", "task": {"id": "git-merge-conflict"},
                                                         "agent": {"adapter": "command"},
                                                         "limits": {"timeout_minutes": 10, "max_commands": 4},
                                                         **(manifest or {})}))
    (tmp_path / "grades.json").write_text(json.dumps(grades or {"passed": False, "score": 0, "checks": []}))
    return tmp_path


def _ex(seq, cmd, t, phase=None, code=0):
    e = {"ts": 1000 + t, "seq": seq, "source": "agent", "kind": "exec.end",
         "data": {"cmd": cmd, "exit_code": code, "duration": 0.5}}
    if phase is not None:
        e["phase"] = phase
    return e


def test_metrics_by_tag_repeats_and_exhaustion(tmp_path):
    trace = [{"ts": 1000, "seq": 1, "source": "harness", "kind": "agent.start", "data": {}},
             _ex(2, ": sync; git status", 1, "chunk 1"), _ex(3, ": sync; git status", 2, "chunk 1"),
             _ex(4, "python3 -m pytest", 3, "chunk 2", code=1), _ex(5, "git commit -m x", 4, "chunk 2"),
             {"ts": 1005, "seq": 6, "source": "harness", "kind": "budget.exhausted", "data": {"seq": 5, "limit": 4}},
             {"ts": 1010, "seq": 7, "source": "harness", "kind": "agent.end", "data": {}}]
    m = metrics.compute(_run(tmp_path, trace, manifest={"budget_exhausted": {"refused": 2}}))
    a = m["actions"]
    assert a["by_tag"]["sync"]["commands"] == 2 and a["by_tag"]["agent"] == {"commands": 2, "failed": 1, "seconds": 1.0}
    assert a["top_repeats"] == [{"cmd": ": sync; git status", "count": 2, "tag": "sync"}]
    assert a["budget_exhausted"] == {"seq": 5, "limit": 4, "at_s": 5.0, "refused": 2}
    assert a["by_phase"]["chunk 2"]["commands"] == 2
    assert m["outcome"]["failure_class"] == "command_budget" and m["outcome"]["comparable"] is True


def test_exempt_run_is_not_comparable(tmp_path):
    trace = [_ex(1, ": sync; ls", 1), _ex(2, "ls", 2)]
    m = metrics.compute(_run(tmp_path, trace, manifest={"comparable": False, "commands_exempt": 1}))
    assert m["outcome"]["comparable"] is False and m["actions"]["exempt"] == 1 and m["actions"]["budget_used"] == 0.25


def test_grades_unchanged_without_detail():
    assert "failure" not in CheckResult(id="a", type="command").as_dict()
    assert CheckResult(id="a", type="command", failure={"x": 1}).as_dict()["failure"] == {"x": 1}


def test_check_reads():
    assert check_reads({"type": "command", "reads": ["/w/.git"]}) == ["/w/.git"]
    assert check_reads({"type": "file", "path": "/w/a"}) == ["/w/a"]
    assert check_reads({"type": "integrity", "paths": ["/w/tests/*"]}) == ["/w/tests/*"]
    assert check_reads({"type": "command", "script": "x.py"}) == []


def test_blame_guess_and_checkpoints(tmp_path):
    assert matches("/w/inv/.git/HEAD", "/w/inv/.git") and matches("/w/a.py", "/w/*.py") and not matches("/w/b", "/w/a")
    trace = [_ex(1, "cat > /w/inv/app.py <<EOF", 1), _ex(2, "ls /w/inv", 2),
             {"ts": 1003, "seq": 3, "source": "agent", "kind": "file.write", "data": {"path": "/w/inv/app.py"}},
             _ex(4, "git -C /w/inv reset --hard HEAD~1", 4)]
    _run(tmp_path, trace)
    assert last_touch(tmp_path, ["/w/inv/app.py"])["seq"] == 3
    assert last_touch(tmp_path, ["/w/inv/app.py"], before_seq=2)["seq"] == 1
    assert last_touch(tmp_path, ["/w/elsewhere"]) is None
    (tmp_path / "checkpoints").mkdir()
    (tmp_path / "checkpoints" / "index.jsonl").write_text(
        json.dumps({"n": 1, "seq": 1, "changed": ["/w/inv/app.py"], "deleted": []}) + "\n"
        + json.dumps({"n": 2, "seq": 4, "changed": ["/w/inv/.git/HEAD", "/w/inv/app.py"], "deleted": []}) + "\n")
    hit = last_touch(tmp_path, ["/w/inv/.git"])
    assert hit["seq"] == 4 and hit["how"] == "checkpoints" and hit["cmd"].startswith("git -C")


def test_peek_renders_a_failed_check(tmp_path):
    trace = [{"ts": 1000, "seq": 1, "source": "harness", "kind": "agent.start", "data": {}},
             _ex(2, ": sync; git status", 1), _ex(3, ": sync; git status", 2), _ex(4, "git reset --hard HEAD~1", 3),
             {"ts": 1010, "seq": 5, "source": "harness", "kind": "agent.end", "data": {}}]
    grades = {"passed": False, "score": 0, "checks": [
        {"id": "history", "title": "HEAD is a merge commit", "required": True, "passed": False, "score": 0, "skipped": False,
         "failure": {"assertion": "HEAD is a merge commit", "expected": "parents [a, b]", "actual": "parents [a]",
                     "rule": "Don't rebase, squash, reset or recreate the history.", "reads": ["/workspace/inv"],
                     "last_touch": {"seq": 4, "how": "guess", "cmd": "git reset --hard HEAD~1"}}}]}
    text = peek.render(_run(tmp_path, trace, grades))
    for want in ("sync", "2×", "✗ history", "parents [a]", "Don't rebase", "seq 4"):
        assert want in text, want


def _fake(tmp_path, name, who, task, passed, checks, minutes=1.0, comparable=True):
    d = tmp_path / name
    d.mkdir()
    (d / "manifest.json").write_text(json.dumps({"run_id": name, "label": who}))
    (d / "metrics.json").write_text(json.dumps({
        "metrics_version": metrics.VERSION, "run_id": name, "label": who, "task": task, "agent": {"adapter": "command"},
        "outcome": {"passed": passed, "score": 1.0 if passed else 0.0, "failure_class": "pass" if passed else "partial",
                    "checks": checks, "comparable": comparable},
        "time": {"agent_s": minutes * 60, "between_commands_s": 1}, "model": {"requests": 3, "calls": 3, "total_tokens": 10,
                                                                             "fresh_tokens": 10, "output": 1, "cost_usd": None,
                                                                             "cache_hit_rate": None},
        "actions": {"total": 10, "fail_rate": 0, "test_runs": 0, "longest_repeat_run": 1}}))


def test_spread_and_compare_flag_noise(tmp_path):
    from hypercube import report
    for i, ok in enumerate([True, False, True, False]):  # A: 50%, noisy
        _fake(tmp_path, f"a{i}", "A", "t", ok, {"x": 1.0 if ok else 0.0, "y": 1.0}, minutes=1 + i)
    for i, ok in enumerate([True, True, True, False]):  # B: 75%: within A's spread
        _fake(tmp_path, f"b{i}", "B", "t", ok, {"x": 1.0 if ok else 0.0, "y": 0.0})
    _fake(tmp_path, "c0", "A", "u", True, {"x": 1.0})
    _fake(tmp_path, "c1", "B", "u", False, {"x": 0.0})
    _fake(tmp_path, "z", "B", "t", True, {"x": 1.0, "y": 1.0}, comparable=False)
    data = report.compare_data(tmp_path, "A", "B")
    t, u = data["tasks"]
    assert (t["n_a"], t["n_b"], t["pass_a"], t["pass_b"]) == (4, 4, 0.5, 0.75)
    assert t["pass_flag"].startswith("within noise") and u["pass_flag"] == "one run: can't tell"
    y = next(c for c in t["checks"] if c["check"] == "y")
    assert y["delta"] == -1.0 and y["flag"].startswith("beyond")  # 100% vs 0%, no spread on either side
    assert data["left_out_not_comparable"] == ["z"]
    text = report.compare(tmp_path, "A", "B")
    assert "within noise" in text and "left out 1 runs" in text
    rows = {r["task"]: r for r in report.aggregate(report.all_metrics(tmp_path, label="A"))}
    assert rows["t"]["checks"]["x"] == {"n": 4, "passed": 2, "rate": 0.5}
    assert rows["t"]["spread"]["minutes"] == {"median": 2.5, "min": 1.0, "max": 4.0, "sd": 1.291, "n": 4}
    assert "x " in report.spread_report(tmp_path, label="A")


def _types(blocks):
    return [b["type"] for b in blocks] + [t for b in blocks for t in _types(b.get("blocks") or [])]


def test_html_report_shows_diagnostics_only_where_recorded(tmp_path):
    from hypercube import html_report, report, reportkit
    start = {"ts": 1000, "seq": 1, "source": "harness", "kind": "agent.start", "data": {}}
    end = {"ts": 1010, "seq": 9, "source": "harness", "kind": "agent.end", "data": {}}
    failure = {"expected": "parents [a, b]", "actual": "parents [a]", "rule": "Don't rebase, squash, reset or recreate the history.",
               "last_touch": {"seq": 4, "how": "checkpoints", "cmd": "git reset --hard HEAD~1", "phase": "chunk 2: tidy"}}
    check = {"id": "history", "title": "HEAD is a merge commit", "required": True, "passed": False, "score": 0, "skipped": False,
             "detail": "parents [a]"}
    (tmp_path / "rich").mkdir()
    rich = _run(tmp_path / "rich", [start, _ex(2, ": sync; git status", 1, "chunk 1: survey"), _ex(3, ": sync; git status", 2, "chunk 1: survey"),
                                    _ex(4, "git reset --hard HEAD~1", 3, "chunk 2: tidy"), _ex(5, "ls", 4, "chunk 2: tidy"),
                                    {"ts": 1005, "seq": 6, "source": "harness", "kind": "budget.exhausted", "data": {"seq": 5, "limit": 4}}, end],
                {"passed": False, "score": 0, "checks": [{**check, "failure": failure}]},
                {"run_id": "rich", "label": "lad", "budget_exhausted": {"refused": 2}})
    (rich / "timeline.json").write_text(json.dumps({
        "graded": 2, "checkpoints": 2, "every": 1, "refined": True,
        "points": [{"n": 1, "seq": 3, "phase": "chunk 1: survey", "score": 1.0, "passed": True, "checks": {"history": "pass"}},
                   {"n": 2, "seq": 4, "phase": "chunk 2: tidy", "score": 0.0, "passed": False, "checks": {"history": "fail"}}],
        "checks": {"history": {"final": "fail", "first_pass": None, "last_change": None, "series": [[1, "pass"], [2, "fail"]],
                               "broke": [{"seq": 4, "cmd": "git reset --hard HEAD~1", "phase": "chunk 2: tidy", "n": 2, "exact": True}]}}}))
    (tmp_path / "plain").mkdir()
    _run(tmp_path / "plain", [start, _ex(2, "git status", 1), _ex(3, "ls", 2), end],
                 {"passed": False, "score": 0, "checks": [check]}, {"run_id": "plain", "label": "old"})
    spec = html_report.eval_spec(report.all_metrics(tmp_path, recompute=True), subject="lad")
    reportkit.build(spec)   # every block type is one the page knows

    d = spec["details"]["rich"]["blocks"]
    assert {"ledger", "strip"} <= set(_types(d))
    ledger = next(b for b in d if b["type"] == "ledger")
    assert (ledger["used"], ledger["limit"], ledger["refused"]) == (4, 4, 2) and ledger["cells"] == ["sync", "sync", "agent", "agent"]
    assert [(p["name"], p["hatch"], p["value"]) for p in ledger["parts"]] == [("sync", True, 2), ("agent", False, 2)]
    assert ledger["stamps"][0]["label"] == "Budget spent"
    item = next(b for b in d if b["type"] == "checks")["items"][0]
    assert item["rule"].startswith("Don't rebase") and (item["expected"], item["actual"]) == ("parents [a, b]", "parents [a]")
    assert item["touch"]["seq"] == 4 and item["touch"]["phase"] == "chunk 2: tidy"
    strip = next(b for b in d if b["type"] == "strip")
    assert strip["rows"][0]["cells"] == ["pass", "fail"] and strip["rows"][0]["broke"] == [1]
    assert "seq 4" in strip["events"][0]["text"] and "chunk 2: tidy" in strip["events"][0]["text"]
    tape = next(b for b in d if b["type"] == "tape")
    assert [x["label"] for x in tape["lanes"][0]["bands"]] == ["chunk 1: survey", "chunk 2: tidy"]
    log = next(b for b in d if b["type"] == "log")["steps"]
    assert log[0]["tag"] == "sync" and log[0]["phase"] == "chunk 1: survey" and "tag" not in log[2]
    # in_model_s was never recorded: the page says so and shows no figure for it
    model = next(b for b in d if b.get("title") == "Model time against command time")
    assert model["items"][0]["value"] is None and model["items"][0]["note"] == "not measured" and "not measured" in model["note"]
    assert not any(b.get("title") == "Model calls by tag" for b in d)

    old = spec["details"]["plain"]["blocks"]
    assert _types(old) == ["callout", "kv", "checks", "tape", "log", "kv", "code"]
    assert set(next(b for b in old if b["type"] == "checks")["items"][0]) == {"label", "state", "required", "right", "text"}
    assert all(set(st) == {"t", "kind", "cmd", "exit", "dur", "out"} for st in next(b for b in old if b["type"] == "log")["steps"])
    assert len(next(b for b in old if b["type"] == "tape")["lanes"]) == 1
    assert "spread" not in [s["id"] for s in spec["sections"]]   # nothing was run twice


def test_html_report_spread_and_noise(tmp_path):
    from hypercube import html_report, report, reportkit
    for i, ok in enumerate([True, False, True, False]):
        _fake(tmp_path, f"a{i}", "A", "t", ok, {"x": 1.0 if ok else 0.0, "y": 1.0}, minutes=1 + i)
    for i, ok in enumerate([True, True, True, False]):
        _fake(tmp_path, f"b{i}", "B", "t", ok, {"x": 1.0 if ok else 0.0, "y": 0.0})
    for name in list(p.name for p in tmp_path.iterdir()):
        (tmp_path / name / "trace.jsonl").write_text("")
    mets = report.all_metrics(tmp_path)
    for m in mets:   # the fields the page reads from every run, which _fake leaves out
        m["actions"].update(failed=0), m["time"].update(in_commands_s=1), m.setdefault("changes", {})
    spec = html_report.eval_spec(mets, subject="B")
    reportkit.build(spec)
    sure = next(s for s in spec["sections"] if s["id"] == "spread")["blocks"]
    rows = {r["who"]: r for r in sure[0]["rows"]}
    assert (rows["A"]["runs"], rows["A"]["pass"], rows["B"]["pass"]) == (4, 0.5, 0.75)
    matrix = next(b for b in sure if b["type"] == "matrix")
    assert [c["label"] for c in matrix["cols"]] == ["B", "A"]
    assert {r["label"]: [c["label"] for c in r["cells"]] for r in matrix["rows"]} == {"x": ["3/4", "2/4"], "y": ["0/4", "4/4"]}
    minutes = next(b for b in _blocks(sure) if b.get("title") == "Minutes per run")
    a = next(it for it in minutes["items"] if it["series"] == "A")
    assert (a["min"], a["max"], a["median"], a["sd"], a["n"]) == (1.0, 4.0, 2.5, 1.291, 4) and a["values"] == [1.0, 2.0, 3.0, 4.0]
    noise = next(b for s in spec["sections"] if s["id"] == "agents" for b in s["blocks"] if b.get("title", "").startswith("Signal or noise"))
    by = {r["what"]: r for r in noise["rows"]}
    assert by["t"]["verdict"]["label"].startswith("noise") and by["t"]["verdict"]["tone"] == "muted" and by["t"]["delta"] == "+25 pts"
    assert by["y"]["verdict"]["label"].startswith("beyond spread") and by["y"]["verdict"]["tone"] == "bad"


def _blocks(blocks):
    return [x for b in blocks for x in [b, *_blocks(b.get("blocks") or [])]]
