"""--agent-dir: a local harness folder mounted at /opt/agent, which makes the run a development run."""
import json
import subprocess

import pytest

from hypercube import adapters, cli
from hypercube import docker as dk
from hypercube.sandbox import Sandbox
from hypercube.trace import EventLog


def harness(tmp_path):
    d = tmp_path / "harness"
    (d / "bin").mkdir(parents=True, exist_ok=True)
    return d


def test_the_folder_is_resolved_and_must_have_a_bin_folder(tmp_path):
    d = harness(tmp_path)
    assert adapters.check_agent_dir(str(d)) == str(d.resolve())
    with pytest.raises(ValueError, match="not a folder"):
        adapters.check_agent_dir(str(tmp_path / "nope"))
    (tmp_path / "flat").mkdir()
    with pytest.raises(ValueError, match="needs a bin/ folder"):
        adapters.check_agent_dir(str(tmp_path / "flat"))


def test_the_console_adapter_records_the_folder_and_passes_it_to_the_sandbox(tmp_path):
    d = str(harness(tmp_path).resolve())
    a = adapters.make("console", agent_cmd="x {prompt}", agent_dir=d)
    assert a.describe()["agent_dir"] == d and a.sandbox_options()["agent_dir"] == d and not a.sandbox_options()["kit_image"]


def test_a_kit_and_a_folder_are_exclusive(tmp_path):
    with pytest.raises(ValueError, match="give one"):
        adapters.make("console", agent_cmd="x", agent_kit="k", agent_dir=str(harness(tmp_path)))


def test_the_sandbox_mounts_the_folder_read_only_instead_of_a_kit(tmp_path, monkeypatch):
    calls = []
    monkeypatch.setattr(dk, "docker", lambda *a, **k: calls.append([str(x) for x in a]) or subprocess.CompletedProcess(a, 0, b"{}", b""))
    Sandbox("x", "task:i", EventLog(tmp_path / "t.jsonl", "x"), resources={}, base_image="b:i", agent_dir="/h/agent").start()
    run = next(c for c in calls if c[0] == "run" and "hc-x" in c)
    assert run[run.index("-v") + 1] == "/h/agent:/opt/agent:ro" and "--volumes-from" not in run


def test_the_cli_refuses_both_flags_and_a_campaign(tmp_path, capsys):
    with pytest.raises(SystemExit) as e:
        cli.main(["run", "calc-web", "--agent", "console", "--agent-cmd", "x", "--agent-dir", str(harness(tmp_path)), "--agent-kit", "k"])
    assert "give one" in str(e.value)
    with pytest.raises(SystemExit) as e:
        cli.main(["campaign", "start", "all", "--label", "l", "--agent", "console", "--agent-cmd", "x", "--agent-dir", str(harness(tmp_path))])
    assert "series meant to be compared" in str(e.value) and "hypercube kit dir" in str(e.value)
    with pytest.raises(SystemExit) as e:
        cli.main(["run", "calc-web", "--agent", "command", "--agent-cmd", "x", "--agent-dir", str(harness(tmp_path))])
    assert "--agent console" in str(e.value)


def test_a_run_with_an_agent_dir_is_marked_not_comparable(tmp_path, monkeypatch):
    """The manifest the runner writes carries comparable: false and the folder, whatever else happens in the run."""
    from hypercube import runner, task as taskmod
    from hypercube.config import settings
    a = adapters.make("console", agent_cmd="x {prompt}", agent_dir=str(harness(tmp_path)))
    monkeypatch.setattr(runner, "build_task", lambda *x, **k: (_ for _ in ()).throw(RuntimeError("stop here")))
    r = runner.run(taskmod.load("calc-web"), a, runs_dir=tmp_path, quiet=True)
    m = json.loads((tmp_path / r["manifest"]["run_id"] / "manifest.json").read_text())
    assert m["comparable"] is False and m["agent_dir"] == str(harness(tmp_path).resolve())
