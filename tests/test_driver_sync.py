"""hc-sync: a driver's read-only snapshot of the room never counts against the command budget.

Docker is replaced by running the snapshot's own bash command in a local folder, so the real find/awk/tar runs."""
import base64
import io
import json
import os
import subprocess
import sys
import tarfile
import time

import pytest

from hypercube import metrics, sandbox
from hypercube.bridge import Bridge
from hypercube.sandbox import Sandbox, SandboxClosed
from hypercube.trace import EventLog


@pytest.fixture
def room(tmp_path, monkeypatch):
    ws = tmp_path / "ws"
    (ws / "src").mkdir(parents=True)
    (ws / "node_modules" / "dep").mkdir(parents=True)
    (ws / "src" / "a.py").write_text("print('a')\n")
    (ws / "start.sh").write_text("#!/bin/sh\n")
    (ws / "node_modules" / "dep" / "x.js").write_text("x")
    old = time.time() - 1000
    os.utime(ws / "start.sh", (old, old))
    real = subprocess.run

    def fake_run(args, **kw):
        if args[:2] == ["docker", "exec"]:
            cmd = args[-1].replace("cd /workspace", f"cd {ws}")
            return real(["bash", "-c", cmd], **kw)
        return real(args, **kw)

    monkeypatch.setattr(sandbox.subprocess, "run", fake_run)
    sb = Sandbox("x", "task:img", EventLog(tmp_path / "trace.jsonl", "x"), resources={}, base_image="b", run_dir=tmp_path)
    sb.open_for_agent(None, 2)
    return sb, ws, old


def names(tar: bytes) -> set[str]:
    with tarfile.open(fileobj=io.BytesIO(tar)) as t:
        return set(t.getnames())


def test_snapshot_lists_everything_and_tars_only_changes(room):
    sb, ws, old = room
    snap = sb.snapshot()
    assert {f["path"] for f in snap["files"]} == {"src/a.py", "start.sh"}  # node_modules pruned
    assert names(snap["tar"]) == {"src/a.py", "start.sh"}
    snap2 = sb.snapshot(since=old + 10)
    assert {f["path"] for f in snap2["files"]} == {"src/a.py", "start.sh"} and names(snap2["tar"]) == {"src/a.py"}
    assert abs(snap2["now"] - time.time()) < 60
    assert sb.command_count == 0 and sb.exempt_count == 0
    ev = [json.loads(line) for line in (ws.parent / "trace.jsonl").read_text().splitlines()]
    syncs = [e for e in ev if e["kind"] == "sync.pull"]
    assert len(syncs) == 2 and all(e["source"] == "driver" for e in syncs)
    assert "a.py" not in json.dumps(syncs)  # counts only: a private room's names stay out of the trace


def test_snapshot_refuses_unsafe_prune_names_and_a_closed_room(room):
    sb, _, _ = room
    with pytest.raises(ValueError):
        sb.snapshot(prune=["x; rm -rf /"])
    sb.close_for_agent()
    with pytest.raises(SandboxClosed):
        sb.snapshot()


def test_hc_sync_shim_through_the_bridge(room, tmp_path):
    sb, ws, old = room
    b = Bridge(sb, tmp_path / "bin")
    env = {**os.environ, **b.start(), "NO_PROXY": "*"}
    try:
        out = subprocess.run([sys.executable, str(tmp_path / "bin" / "hc-sync"), "--since", str(old + 10)],
                             env=env, capture_output=True, text=True, timeout=60)
        assert out.returncode == 0, out.stderr
        head, _, tar = out.stdout.partition("@@HC-TAR@@\n")
        lines = head.splitlines()
        float(lines[0])
        assert sorted(ln.split("\t")[3] for ln in lines[1:]) == ["src/a.py", "start.sh"]
        assert names(base64.b64decode(tar)) == {"src/a.py"}
        js = subprocess.run([sys.executable, str(tmp_path / "bin" / "hc-sync"), "--json", "--prune", "src"],
                            env=env, capture_output=True, text=True, timeout=60)
        files = {f["path"] for f in json.loads(js.stdout)["files"]}
        assert files == {"start.sh", "node_modules/dep/x.js"}
    finally:
        b.stop()
    assert sb.command_count == 0  # a budget of 2 is untouched after the syncs


def test_metrics_keep_driver_syncs_out_of_the_budget(tmp_path):
    t0 = 1000.0
    trace = [{"ts": t0, "source": "harness", "kind": "agent.start", "data": {}},
             *[{"ts": t0 + i, "source": "driver", "kind": "sync.pull",
                "data": {"files": 3, "changed": 1, "tar_bytes": 2000, "duration": 0.04, "exit_code": 0}} for i in range(5)],
             {"ts": t0 + 6, "source": "agent", "kind": "exec.end", "data": {"cmd": "ls", "exit_code": 0, "duration": 1}},
             {"ts": t0 + 9, "source": "harness", "kind": "agent.end", "data": {}}]
    (tmp_path / "trace.jsonl").write_text("".join(json.dumps(e) + "\n" for e in trace))
    (tmp_path / "manifest.json").write_text(json.dumps({"run_id": "r", "task": {"id": "t"}, "agent": {"adapter": "command"},
                                                         "limits": {"timeout_minutes": 10, "max_commands": 100}}))
    (tmp_path / "grades.json").write_text(json.dumps({"passed": True, "score": 1.0, "checks": []}))
    a = metrics.compute(tmp_path)["actions"]
    assert a["total"] == 1 and a["budget_used"] == 0.01
    assert a["driver_syncs"] == {"count": 5, "failed": 0, "seconds": 0.2, "mb": 0.01}


def test_wall_writes_are_actions_but_not_counted_commands(tmp_path):
    from hypercube import peek
    t0 = 1000.0
    trace = [{"ts": t0, "source": "harness", "kind": "agent.start", "data": {}},
             {"ts": t0 + 1, "source": "agent", "kind": "exec.end", "data": {"cmd": "ls", "exit_code": 0, "duration": 1}},
             *[{"ts": t0 + 2 + i, "source": "agent", "kind": "file.write", "data": {"path": f"f{i}", "bytes": 1, "observed": "wall"}}
               for i in range(3)],
             {"ts": t0 + 9, "source": "harness", "kind": "agent.end", "data": {}}]
    (tmp_path / "trace.jsonl").write_text("".join(json.dumps(e) + "\n" for e in trace))
    (tmp_path / "manifest.json").write_text(json.dumps({"run_id": "r", "task": {"id": "t"}, "agent": {"adapter": "console"},
                                                         "limits": {"timeout_minutes": 10, "max_commands": 100}}))
    (tmp_path / "grades.json").write_text(json.dumps({"passed": True, "score": 1.0, "checks": []}))
    a = metrics.compute(tmp_path)["actions"]
    assert a["total"] == 4 and a["counted"] == 1
    assert "Commands  1 of 100 counted" in peek.render(tmp_path)
