"""Sandbox limits, OOM attribution and the revision stamp; Docker is replaced by a recorder."""
import json
import subprocess

import pytest

from hypercube import docker as dk
from hypercube import metrics, sandbox
from hypercube.sandbox import Sandbox
from hypercube.trace import EventLog


class Recorder:
    def __init__(self, oom="false"):
        self.calls: list[list[str]] = []
        self.oom = oom

    def __call__(self, *args, **kw):
        self.calls.append([str(a) for a in args])
        out = b""
        if args[0] == "inspect" and "OOMKilled" in " ".join(args):
            out = self.oom.encode()
        elif args[0] == "inspect":
            out = b"{}"
        return subprocess.CompletedProcess(["docker", *args], 0, out, b"")

    def runs(self):
        return {c[c.index("--name") + 1]: c for c in self.calls if c[0] == "run"}


def flag(call, name):
    return call[call.index(name) + 1]


@pytest.fixture
def rec(monkeypatch):
    r = Recorder()
    monkeypatch.setattr(dk, "docker", r)
    return r


def make(tmp_path, **kw):
    return Sandbox("x", "task:img", EventLog(tmp_path / "t.jsonl", "x"), resources={"memory": "2g", "cpus": 2, "pids": 100},
                   base_image="base:img", run_dir=tmp_path, **kw)


def test_task_container_cannot_use_swap_beyond_its_memory(rec, tmp_path):
    make(tmp_path).start()
    task = rec.runs()["hc-x"]
    assert flag(task, "--memory") == "2g" and flag(task, "--memory-swap") == "2g"


def test_service_sidecars_are_capped(rec, tmp_path):
    svcs = [{"name": "pypi", "image": "pypi:img"}, {"name": "big", "image": "b:img", "memory": "1g", "cpus": 3, "pids": 900}]
    make(tmp_path, services=svcs).start()
    a, b = rec.runs()["hc-x-pypi"], rec.runs()["hc-x-big"]
    assert (flag(a, "--memory"), flag(a, "--memory-swap"), flag(a, "--cpus"), flag(a, "--pids-limit")) == ("512m", "512m", "1", "512")
    assert (flag(b, "--memory"), flag(b, "--memory-swap"), flag(b, "--cpus"), flag(b, "--pids-limit")) == ("1g", "1g", "3", "900")


def test_proxy_sidecar_is_capped(rec, tmp_path):
    make(tmp_path, network_mode="proxy", allow_hosts=["a.test"]).start()
    p = rec.runs()["hc-x-proxy"]
    assert (flag(p, "--cpus"), flag(p, "--memory"), flag(p, "--memory-swap"), flag(p, "--pids-limit")) == ("1", "256m", "256m", "256")


def test_write_file_makes_the_folder_once(rec, tmp_path, monkeypatch):
    sb = make(tmp_path)
    execs = []
    monkeypatch.setattr(sb, "exec", lambda cmd, **kw: execs.append(cmd))
    sb.write_file("/workspace/a/b.txt", b"hi", actor="harness")
    mkdirs = [c for c in execs if "mkdir" in c] + [c for c in rec.calls if "mkdir" in c]
    assert len(mkdirs) == 1


def test_oom_is_read_from_the_container(tmp_path, monkeypatch):
    for text, want in (("true", True), ("false", False)):
        monkeypatch.setattr(dk, "docker", Recorder(oom=text))
        assert make(tmp_path).oom_killed() is want


def test_an_oom_kill_is_remembered_across_a_restart(tmp_path, monkeypatch):
    sb = make(tmp_path)
    monkeypatch.setattr(dk, "docker", Recorder(oom="true"))
    assert sb.oom_killed() is True
    monkeypatch.setattr(dk, "docker", Recorder(oom="false"))   # the grader's restart cleared Docker's flag
    assert sb.oom_killed() is True


def test_sandbox_rev_is_three():
    assert sandbox.SANDBOX_REV == 3


def _run(tmp_path, manifest, passed=False):
    (tmp_path / "trace.jsonl").write_text(json.dumps({"ts": 1, "source": "harness", "kind": "agent.start", "data": {}}) + "\n")
    (tmp_path / "manifest.json").write_text(json.dumps({"run_id": "r", "task": {"id": "t"}, "agent": {"adapter": "command"},
                                                         "limits": {"timeout_minutes": 10, "max_commands": 100}, **manifest}))
    (tmp_path / "grades.json").write_text(json.dumps({"passed": passed, "score": 0.0, "checks": []}))
    return metrics.compute(tmp_path)


def test_an_oom_kill_is_its_own_failure_class(tmp_path):
    m = _run(tmp_path, {"oom_killed": True, "agent_result": {"status": "crash"}})
    assert m["outcome"]["failure_class"] == "oom"


def test_no_oom_flag_changes_nothing(tmp_path):
    m = _run(tmp_path, {"oom_killed": False, "agent_result": {"status": "crash"}})
    assert m["outcome"]["failure_class"] == "agent_error"


def test_a_pass_stays_a_pass_even_with_an_oom_kill(tmp_path):
    assert _run(tmp_path, {"oom_killed": True}, passed=True)["outcome"]["failure_class"] == "pass"
