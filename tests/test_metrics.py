"""Unit tests for the metrics layer; no Docker needed. Run with: python3 -m pytest tests"""
import json

from hypercube import metrics
from hypercube.metrics import command_kind, transcript_usage


def ev(event):
    return {"kind": "stdout.json", "data": {"event": event}}


def test_command_kinds():
    cases = {"ls -la": "explore", "cd /w && python3 -m pytest -q": "test", "cat > a.py <<EOF": "edit",
             "pip install -r r.txt": "install", "git status": "vcs", "nginx -t": "service", "npm test": "test",
             "grep -n x f 2>/dev/null": "explore", "echo hi > /tmp/x": "edit", "python3 build.py": "run"}
    for cmd, kind in cases.items():
        assert command_kind(cmd) == kind, cmd


def test_claude_code_result_event_wins():
    events = [ev({"type": "assistant", "message": {"id": "m1", "content": [{"type": "tool_use", "name": "Bash"}],
                                                   "usage": {"input_tokens": 10, "output_tokens": 5}}}),
              ev({"type": "result", "num_turns": 2, "total_cost_usd": 0.01,
                  "usage": {"input_tokens": 100, "output_tokens": 50, "cache_read_input_tokens": 70}})]
    u = transcript_usage(events)
    assert (u["source"], u["input"], u["output"], u["cache_read"], u["cost_usd"]) == ("result-event", 100, 50, 70, 0.01)
    assert u["tool_calls"] == 1


def test_message_events_count_once_per_id():
    msg = {"id": "a", "content": [{"type": "toolCall", "name": "hc_exec"}],
           "usage": {"input": 7, "output": 3, "cacheRead": 90, "cost": {"total": 0.002}}}
    events = [ev({"type": "message_update", "message": msg}), ev({"type": "message_end", "message": msg}),
              ev({"type": "message_end", "message": {**msg, "id": "b"}})]
    u = transcript_usage(events)
    assert (u["requests"], u["input"], u["cache_read"], u["tool_calls"]) == (2, 14, 180, 2)
    assert abs(u["cost_usd"] - 0.004) < 1e-9


def test_no_json_means_no_usage():
    assert transcript_usage([{"kind": "stdout", "data": {"line": "hello"}}])["source"] is None


def test_compute_on_a_minimal_run(tmp_path):
    t0 = 1000.0
    trace = [{"ts": t0, "source": "harness", "kind": "agent.start", "data": {}},
             {"ts": t0 + 2, "source": "agent", "kind": "exec.end", "data": {"cmd": "ls", "exit_code": 0, "duration": 1}},
             {"ts": t0 + 5, "source": "agent", "kind": "exec.end",
              "data": {"cmd": "pytest | tail -1", "exit_code": 0, "duration": 2, "stdout": "3 failed, 57 passed"}},
             *[{"ts": t0 + 6 + i, "source": "agent", "kind": "exec.end", "data": {"cmd": "cat x", "exit_code": 1, "duration": 0.1}}
               for i in range(6)],
             {"ts": t0 + 20, "source": "harness", "kind": "agent.end", "data": {}}]
    (tmp_path / "trace.jsonl").write_text("".join(json.dumps(e) + "\n" for e in trace))
    (tmp_path / "manifest.json").write_text(json.dumps({"run_id": "r", "task": {"id": "t"}, "agent": {"adapter": "command"},
                                                         "limits": {"timeout_minutes": 10, "max_commands": 100}}))
    (tmp_path / "grades.json").write_text(json.dumps({"passed": False, "score": 0.0, "checks": [
        {"id": "suite", "required": True, "passed": False, "score": 0, "evidence": {"retried": [{"file": "a"}]}}]}))
    m = metrics.compute(tmp_path)
    assert m["actions"]["test_runs"] == 1 and m["actions"]["test_passes"] == 0  # piped exit 0 is not a pass
    assert m["actions"]["longest_repeat_run"] == 6 and m["outcome"]["failure_class"] == "loop"
    assert m["outcome"]["flaky_checks"] == {"suite": ["a"]}
    assert m["time"]["first_action_s"] == 1.0 and (tmp_path / "metrics.json").exists()


def test_test_outcome_uses_the_runner_summary():
    from hypercube.metrics import test_passed
    assert test_passed("....\n13 passed in 0.4s", 1)                       # summary beats a stray exit code
    assert not test_passed("3 failed, 57 passed in 0.1s", 0)                # a pipe hid the failure
    assert test_passed("# tests 13\n# pass 13\n# fail 0\n", 0)              # node --test TAP
    assert not test_passed("not ok 2 - x\n# fail 1\n", 0)
    assert test_passed("Tests:       4 passed, 4 total", 0)
    assert test_passed("", 0) and not test_passed("", 1)                     # no summary: the exit code


def test_edits_inside_mixed_commands():
    from hypercube.metrics import has_edit
    assert has_edit("sed -i 's/a/b/' f.py && python3 -m pytest -q")
    assert has_edit("cd x && cat > a.py <<'EOF'")
    assert not has_edit("cd x && python3 -m pytest -q 2>&1 | tail -3")
    assert not has_edit("grep -n foo bar.py")


def test_discarded_output_is_not_an_edit():
    from hypercube.metrics import command_kind, has_edit
    assert not has_edit("ls /x 2>/dev/null") and not has_edit("cat f >/dev/null 2>&1") and not has_edit("npm test &>/dev/null")
    assert command_kind("grep -rn foo src 2>/dev/null") == "explore"
    assert has_edit("echo x > out.txt 2>/dev/null")


def test_reportkit_builds_and_escapes():
    import json as _json
    from pathlib import Path as _Path

    import pytest as _pytest

    from hypercube import reportkit

    spec = _json.loads((_Path(__file__).parent.parent / "docs" / "examples" / "report-minimal.json").read_text())
    assert reportkit.check(spec) == []
    spec["footer"] = "</script><script>alert(1)</script> <!-- x"
    page = reportkit.build(spec)
    assert "<title>Checkout latency review</title>" in page
    assert "</script><script>alert(1)" not in page and "<!-- x" not in page
    data = page.split('id="report-data">', 1)[1].split("</script>", 1)[0]
    assert _json.loads(data)["footer"] == spec["footer"]
    spec["sections"][0]["blocks"][0]["rows"][0]["detail"] = "nowhere"
    spec["sections"][0]["blocks"].append({"type": "pie"})
    with _pytest.raises(ValueError, match="nowhere.*|pie"):
        reportkit.build(spec)
    assert len(reportkit.check(spec)) == 2


def test_report_redacts_emails_and_extra_strings():
    from hypercube.html_report import redact
    spec = {"a": "git -c user.email=someone.real@gmail.com commit", "b": ["noreply@anthropic.com", "Jo Real"],
            "img": "data:image/png;base64,iVBORw0KGgo="}
    out, n = redact(spec, ["Jo Real"])
    assert out["a"] == "git -c user.email=[email] commit" and out["b"] == ["noreply@anthropic.com", "[redacted]"]
    assert out["img"] == spec["img"] and n == 2


def test_redact_checks_the_domain_text_uris_and_keys():
    from hypercube.html_report import redact
    out, n = redact({"a": "x@notanthropic.com y@mail.anthropic.com", "b": "data:text/plain,z@gmail.com",
                     "c": {"w@gmail.com": 1}}, [])
    assert out["a"] == "[email] y@mail.anthropic.com" and out["b"] == "data:text/plain,[email]"
    assert list(out["c"]) == ["[email]"] and n == 3


def test_an_unfinished_wall_command_has_no_duration(tmp_path):
    """A console room records a command the shell never finished as exec.end with duration null."""
    t0 = 1000.0
    trace = [{"ts": t0, "source": "harness", "kind": "agent.start", "data": {}},
             {"ts": t0 + 2, "source": "agent", "kind": "exec.end", "data": {"cmd": "ls", "exit_code": 0, "duration": 1}},
             {"ts": t0 + 9, "source": "agent", "kind": "exec.end",
              "data": {"cmd": "npm test", "exit_code": None, "duration": None, "observed": "wall", "unfinished": True}},
             {"ts": t0 + 10, "source": "harness", "kind": "agent.end", "data": {}}]
    (tmp_path / "trace.jsonl").write_text("".join(json.dumps(e) + "\n" for e in trace))
    (tmp_path / "manifest.json").write_text(json.dumps({"run_id": "r", "task": {"id": "t"}, "agent": {"adapter": "console"},
                                                         "limits": {"timeout_minutes": 10, "max_commands": 100}}))
    m = metrics.compute(tmp_path)
    assert m["actions"]["exec"] == 2


def test_show_keeps_strings_that_contain_null(tmp_path):
    from hypercube import report
    t0 = 1000.0
    trace = [{"ts": t0, "source": "harness", "kind": "agent.start", "data": {}},
             {"ts": t0 + 2, "source": "agent", "kind": "exec.end",
              "data": {"cmd": "ls", "exit_code": 0, "duration": 1}},
             {"ts": t0 + 3, "source": "harness", "kind": "agent.end", "data": {}}]
    (tmp_path / "trace.jsonl").write_text("".join(json.dumps(e) + "\n" for e in trace))
    (tmp_path / "manifest.json").write_text(json.dumps({"run_id": "r", "task": {"id": "t"},
                                                         "agent": {"adapter": "command", "command": "pi -p x 2>/dev/null"},
                                                         "limits": {"timeout_minutes": 10, "max_commands": 100}}))
    assert "r  task=t" in report.show(tmp_path, recompute=True)


def _write_minimal_run(run_dir, model_lines):
    t0 = 1000.0
    trace = [{"ts": t0, "source": "harness", "kind": "agent.start", "data": {}},
             {"ts": t0 + 5, "source": "harness", "kind": "agent.end", "data": {}}]
    (run_dir / "trace.jsonl").write_text("".join(json.dumps(e) + "\n" for e in trace))
    (run_dir / "manifest.json").write_text(json.dumps({"run_id": "r", "task": {"id": "t"},
                                                         "agent": {"adapter": "console"},
                                                         "limits": {"timeout_minutes": 10}}))
    (run_dir / "model.jsonl").write_text("".join(json.dumps(x) + "\n" for x in model_lines))


def test_compute_openai_recorder_cache_metrics_without_double_counting(tmp_path):
    _write_minimal_run(tmp_path, [{
        "path": "/v1/chat/completions", "latency_s": 1.0,
        "response": {"usage": {"prompt_tokens": 100, "completion_tokens": 20,
                               "prompt_tokens_details": {"cached_tokens": 60}}},
        "usage": {"in": 100, "out": 20, "cache_read": 60, "cache_write": None},
    }])
    m = metrics.compute(tmp_path)["model"]
    assert m["source"] == "recorder"
    assert m["input"] == 40
    assert m["output"] == 20
    assert m["cache_read"] == 60
    assert m["cache_write"] == 0
    assert m["total_tokens"] == 120
    assert m["fresh_tokens"] == 60
    assert m["cache_hit_rate"] == 0.6


def test_compute_anthropic_recorder_cache_metrics(tmp_path):
    _write_minimal_run(tmp_path, [{
        "path": "/v1/messages", "latency_s": 1.0,
        "response": {"usage": {"input_tokens": 100, "output_tokens": 20,
                               "cache_read_input_tokens": 60, "cache_creation_input_tokens": 5}},
        "usage": {"in": 100, "out": 20, "cache_read": 60, "cache_write": 5},
    }])
    m = metrics.compute(tmp_path)["model"]
    assert m["source"] == "recorder"
    assert m["input"] == 100
    assert m["output"] == 20
    assert m["cache_read"] == 60
    assert m["cache_write"] == 5
    assert m["total_tokens"] == 185
    assert m["fresh_tokens"] == 125
    assert m["cache_hit_rate"] == round(60 / 165, 4)
