"""`hypercube grade`: finding what a kept container is a room of, and what it cannot be graded on. No Docker."""
import json
import subprocess

import pytest

from hypercube import cli, grade
from hypercube import docker as dk
from hypercube import task as taskmod


def info(image="hypercube/task-calc-web:abc123", labels=None, running=True, name="/hc-r1"):
    return {"Name": name, "State": {"Running": running},
            "Config": {"Image": image, "Labels": {"hypercube": "1", **(labels or {})}}}


def test_the_task_comes_from_the_label_else_the_image_name():
    assert grade.task_id_of(info()) == "calc-web"
    assert grade.task_id_of(info(labels={"hypercube.task": "x-y"}, image="other:1")) == "x-y"
    assert grade.task_id_of(info(image="ubuntu:24.04")) is None


def test_the_origin_run_is_the_shell_label_or_the_run_the_container_is_named_for(tmp_path, monkeypatch):
    (tmp_path / "r1").mkdir()
    (tmp_path / "r1" / "manifest.json").write_text("{}")
    monkeypatch.setattr(grade.settings, "runs_dir", tmp_path)
    assert grade.origin_of(info(), "hc-r1") == tmp_path / "r1"
    assert grade.origin_of(info(), "hc-nope") is None
    (tmp_path / "o").mkdir()
    (tmp_path / "o" / "manifest.json").write_text("{}")
    assert grade.origin_of(info(labels={"hypercube.origin": str(tmp_path / "o")}), "hc-zz-sh-1") == tmp_path / "o"


def test_integrity_checks_are_not_evaluated_without_a_before_snapshot():
    class T:
        grading = {"checks": [{"id": "tests-untouched", "type": "integrity"}, {"id": "app", "type": "command"}]}
    assert [c["id"] for c in grade.unevaluable(T, None)] == ["tests-untouched"]
    assert grade.unevaluable(T, {"files": {}}) == []


def test_a_name_that_is_not_a_container_says_what_to_give(monkeypatch):
    monkeypatch.setattr(dk, "docker", lambda *a, **k: subprocess.CompletedProcess(a, 1, b"", b"no such"))
    with pytest.raises(grade.CannotGrade, match="no container named nope"):
        grade.inspect("nope")


@pytest.mark.parametrize("bad,msg", [(info(running=False), "not running"), (info(image="ubuntu:24"), "not a task image")])
def test_a_stopped_or_foreign_container_is_refused(monkeypatch, bad, msg):
    monkeypatch.setattr(grade, "inspect", lambda n: bad)
    with pytest.raises(grade.CannotGrade, match=msg):
        grade.grade_container("hc-r1")


def test_a_container_that_is_not_ours_is_refused(monkeypatch):
    bad = info()
    bad["Config"]["Labels"] = {}
    monkeypatch.setattr(grade, "inspect", lambda n: bad)
    with pytest.raises(grade.CannotGrade, match="not one of TheHypercube's rooms"):
        grade.grade_container("hc-r1")


def test_a_run_folder_without_a_point_or_a_kept_container_says_what_to_give(tmp_path, capsys):
    (tmp_path / "manifest.json").write_text(json.dumps({"run_id": "r"}))
    with pytest.raises(SystemExit) as e:
        cli.main(["grade", str(tmp_path)])
    assert "--at" in str(e.value) and "kept_container" in str(e.value)


def test_a_run_folder_with_a_point_is_regrade(tmp_path, monkeypatch):
    (tmp_path / "manifest.json").write_text("{}")
    seen = {}
    monkeypatch.setattr(cli, "_regrade", lambda d, seq, n, keep=False, out=None: seen.update(d=d, seq=seq, n=n, out=out))
    cli.main(["grade", str(tmp_path), "--at", "12", "--out", "/x"])
    assert seen == {"d": tmp_path, "seq": 12, "n": None, "out": "/x"}


def test_a_run_folder_with_a_kept_container_grades_that_container(tmp_path, monkeypatch):
    (tmp_path / "manifest.json").write_text(json.dumps({"kept_container": "hc-r9"}))
    called = {}

    def fake(name, out_dir=None, restart=True):
        called.update(name=name, restart=restart)
        return {"info": {"container": name, "task": "t", "passed": True, "score": 1.0, "notes": [], "not_evaluated": [
            {"id": "i", "why": "needs before"}]}, "result": {"checks": [
                {"id": "a", "passed": True, "skipped": False, "score": 1.0, "detail": ""}]}, "dir": None}
    monkeypatch.setattr(grade, "grade_container", fake)
    cli.main(["grade", str(tmp_path), "--no-restart"])
    assert called == {"name": "hc-r9", "restart": False}
