"""A run records its kit by content: the tree hash ignores timestamps, sees every byte, mode bit and link, and
series that mix builds, or observation profiles, are said to in a comparison."""
import json
import os
import time
from pathlib import Path

from fastapi.testclient import TestClient

from hypercube import kitid
from hypercube.control.auth import Auth
from hypercube.control.server import create_app
from hypercube.control.store import Store
from test_control import attempt


def kit(root: Path) -> Path:
    (root / "bin").mkdir(parents=True)
    (root / "bin" / "agent").write_text("#!/bin/sh\necho hi\n")
    (root / "bin" / "agent").chmod(0o755)
    (root / "lib").mkdir()
    (root / "lib" / "a.js").write_text("console.log(1)\n")
    os.symlink("../lib/a.js", root / "bin" / "a.js")
    return root


def test_the_tree_hash_is_the_files_not_when_they_were_written(tmp_path):
    a, b = kit(tmp_path / "a"), kit(tmp_path / "b")
    os.utime(b / "lib" / "a.js", (time.time() - 9999, time.time() - 9999))
    da, db = kitid.tree_digest(str(a)), kitid.tree_digest(str(b))
    assert da == db and da["tree"].startswith("sha256:") and da["files"] == 2
    assert da["bytes"] == len("#!/bin/sh\necho hi\n") + len("console.log(1)\n")


def test_content_mode_links_and_new_files_each_change_the_tree(tmp_path):
    base = kitid.tree_digest(str(kit(tmp_path / "k")))["tree"]
    seen = {base}
    root = tmp_path / "k"
    (root / "lib" / "a.js").write_text("console.log(2)\n")
    seen.add(kitid.tree_digest(str(root))["tree"])
    (root / "bin" / "agent").chmod(0o644)
    seen.add(kitid.tree_digest(str(root))["tree"])
    os.remove(root / "bin" / "a.js")
    os.symlink("../lib/b.js", root / "bin" / "a.js")
    seen.add(kitid.tree_digest(str(root))["tree"])
    (root / "lib" / "empty").mkdir()
    seen.add(kitid.tree_digest(str(root))["tree"])
    assert len(seen) == 5


def test_a_development_folder_is_hashed_on_this_machine(tmp_path):
    got = kitid.identity(None, agent_dir=str(kit(tmp_path / "dev")))
    assert got["dir"].endswith("dev") and got["tree"].startswith("sha256:")
    assert kitid.identity(None) is None


class FakeRoom:
    name = "hc-test"

    def __init__(self, root: Path, fail: bool = False):
        self.root, self.fail, self.calls = root, fail, 0

    def exec(self, cmd, *, actor, log, timeout, stdin):
        """Runs the script it is sent, as the room would, against a folder standing in for /opt/agent."""
        import subprocess
        import sys
        from hypercube.sandbox import ExecResult
        self.calls += 1
        assert actor == "harness" and log is False and cmd.startswith("python3 -I - /opt/agent")
        if self.fail:
            return ExecResult(1, "", "python3: not found", 0.1)
        p = subprocess.run([sys.executable, "-I", "-", str(self.root)], input=stdin, capture_output=True)
        return ExecResult(p.returncode, p.stdout.decode(), p.stderr.decode(), 0.1)


def test_a_kit_is_read_in_the_room_once_per_build(tmp_path, monkeypatch):
    monkeypatch.setenv("HC_KIT_ID_CACHE", str(tmp_path / "cache"))
    monkeypatch.setattr(kitid, "mounted_image_id", lambda sb: "sha256:abc123")
    room = FakeRoom(kit(tmp_path / "k"))
    first = kitid.identity(room, kit_image="hypercube/kit-x:latest")
    again = kitid.identity(room, kit_image="hypercube/kit-x:latest")
    assert first == again and room.calls == 1
    assert first["image"] == "hypercube/kit-x:latest" and first["image_id"] == "sha256:abc123"
    assert first["tree"] == kitid.tree_digest(str(tmp_path / "k"))["tree"]


def test_a_kit_that_cannot_be_read_costs_the_run_nothing(tmp_path, monkeypatch):
    monkeypatch.setenv("HC_KIT_ID_CACHE", str(tmp_path / "cache"))
    monkeypatch.setattr(kitid, "mounted_image_id", lambda sb: "sha256:def")
    got = kitid.identity(FakeRoom(tmp_path, fail=True), kit_image="hypercube/kit-x:latest")
    assert "tree" not in got and "not found" in got["error"]
    assert not (tmp_path / "cache").exists()


def test_series_and_comparisons_say_when_builds_or_watching_differ(tmp_path):
    runs = tmp_path / "runs"
    c1, c2 = "c-20270115-080001-ab01", "c-20270115-080002-ab02"
    k1, k2 = "sha256:" + "1" * 64, "sha256:" + "2" * 64
    for i, k in enumerate((k1, k2)):
        attempt(runs, f"a{i}", campaign=c1, at=i * 10, adapter="console", kit={"tree": k}, observe={"tier": "hooked", "version": 1})
    attempt(runs, "b0", campaign=c2, at=100, adapter="console", kit={"tree": k1}, observe={"tier": "hooked", "version": 2})
    attempt(runs, "b1", campaign=c2, at=110, adapter="console", kit={"tree": k1}, observe={"tier": "hooked", "version": 2})
    store = Store(runs)
    assert (store.summary("a0")["kit"], store.summary("b0")["observe"]) == (k1, 2)
    c = TestClient(create_app(runs, auth=Auth(tmp_path / "control.json", open=True), presets_path=tmp_path / "p.json"))
    got = c.get("/api/compare", params={"a": c1, "b": c2}).json()
    assert got["a"]["kits"] == [k1, k2] and got["b"]["kits"] == [k1]
    warn = " ".join(got["warnings"])
    assert "Arm A ran 2 different builds of its harness (sha256:111111111111 and sha256:222222222222)" in warn
    assert "Arm B ran" not in warn
    assert "watched the same way: A under observation profile 1, B under 2" in warn


def test_older_runs_without_an_identity_compare_as_before(tmp_path):
    runs = tmp_path / "runs"
    attempt(runs, "o0", campaign="c-20270115-080001-ab01")
    attempt(runs, "o1", campaign="c-20270115-080002-ab02")
    c = TestClient(create_app(runs, auth=Auth(tmp_path / "control.json", open=True), presets_path=tmp_path / "p.json"))
    got = c.get("/api/compare", params={"a": "c-20270115-080001-ab01", "b": "c-20270115-080002-ab02"}).json()
    assert got["a"]["kits"] == [] and got["a"]["observe_versions"] == []
    assert not [w for w in got["warnings"] if "builds" in w or "watched" in w]


def test_a_runs_usage_comes_from_its_model_log_when_the_agent_reported_none(tmp_path):
    from hypercube.runner import usage_of
    zero = {"prompt_tokens": 0, "completion_tokens": 0, "requests": 0, "cache_read_tokens": 0, "cache_write_tokens": 0}
    assert usage_of(dict(zero), tmp_path) == zero                       # no model log: as reported
    (tmp_path / "model.jsonl").write_text(
        json.dumps({"usage": {"in": 100, "out": 20, "cache_read": 60, "cache_write": None}}) + "\n"
        + json.dumps({"usage": {"in": 150, "out": 30, "cache_read": 0, "cache_write": 5}}) + "\nnot json\n")
    got = usage_of(dict(zero), tmp_path)
    assert got == {"prompt_tokens": 250, "completion_tokens": 50, "requests": 2, "cache_read_tokens": 60,
                   "cache_write_tokens": 5, "from": "model_log"}
    own = {**zero, "requests": 1, "prompt_tokens": 7}
    assert usage_of(dict(own), tmp_path) == own                         # the agent's own count wins


def test_metrics_read_the_model_log_as_before_when_the_manifest_copies_it(tmp_path):
    """Filling the manifest's usage from model.jsonl must not change a run's metrics (they read model.jsonl themselves)."""
    from hypercube import metrics
    from test_control import make_run
    d = make_run(tmp_path / "runs", "r1", adapter="console")
    (d / "model.jsonl").write_text(json.dumps({"usage": {"in": 100, "out": 20, "cache_read": 60}, "latency_s": 1.0}) + "\n")
    before = metrics.compute(d)["model"]
    man = json.loads((d / "manifest.json").read_text())
    from hypercube.runner import usage_of
    man["usage"] = usage_of({"prompt_tokens": 0, "completion_tokens": 0, "requests": 0, "cache_read_tokens": 0,
                             "cache_write_tokens": 0}, d)
    (d / "manifest.json").write_text(json.dumps(man))
    after = metrics.compute(d)["model"]
    assert after == before and after["calls"] == 1
