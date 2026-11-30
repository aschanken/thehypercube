"""HC_KIT_SYNC_<KIT>: a command this machine names to refresh a console kit, run once when a series starts."""
import json
import signal
import sys

import pytest

from hypercube import cli, experiment, inference, kitsync, pausing
from hypercube.config import settings


def test_the_machines_command_for_the_kit_is_run(tmp_path, monkeypatch):
    out = tmp_path / "ran"
    monkeypatch.setenv("HC_KIT_SYNC_MY_KIT_2", f"echo yes > {out}")
    kitsync.sync("my-kit.2")
    assert out.read_text() == "yes\n"


def test_a_kit_with_no_command_is_left_alone(monkeypatch):
    monkeypatch.delenv("HC_KIT_SYNC_PI", raising=False)
    kitsync.sync("pi")


def test_a_failed_command_says_which_setting_and_how_it_ended(monkeypatch):
    monkeypatch.setenv("HC_KIT_SYNC_PI", "exit 3")
    with pytest.raises(kitsync.SyncFailed, match=r"HC_KIT_SYNC_PI, exit 3"):
        kitsync.sync("pi")


def test_a_series_is_refreshed_until_it_succeeds_once_and_not_after(tmp_path, monkeypatch):
    """The control room restarts a campaign whose run failed with --resume: a failed refresh must be tried again."""
    ran = tmp_path / "ran"
    monkeypatch.setenv("HC_KIT_SYNC_K", f"echo x >> {ran}; exit 1")
    with pytest.raises(kitsync.SyncFailed):
        kitsync.sync_series("k", tmp_path / "series", started=False)
    monkeypatch.setenv("HC_KIT_SYNC_K", f"echo x >> {ran}")
    kitsync.sync_series("k", tmp_path / "series", started=False)
    kitsync.sync_series("k", tmp_path / "series", started=False)   # paused before anything was graded, then resumed
    assert ran.read_text() == "x\nx\n"


def test_a_series_with_graded_attempts_is_never_refreshed(tmp_path, monkeypatch):
    got = []
    monkeypatch.setattr(kitsync, "sync", got.append)
    kitsync.sync_series("k", tmp_path / "series", started=True)
    assert got == []


class Reached(Exception):
    """The run got past the point where a kit is refreshed."""


@pytest.mark.parametrize("extra,synced", [([], ["k"]), (["--campaign", "c-1"], ["k"]),
                                          (["--campaign", "c-1", "--resume"], ["k"]),   # the first start failed
                                          (["--campaign", "c-1", "--attempt", "1"], [])])
def test_a_run_refreshes_its_kit_only_when_it_starts_a_series(tmp_path, monkeypatch, extra, synced):
    got = []

    def stop(**_):
        raise Reached

    monkeypatch.setattr(kitsync, "sync", got.append)
    monkeypatch.setattr(inference, "server_for", stop)
    monkeypatch.setattr(settings, "runs_dir", tmp_path)
    monkeypatch.setattr("signal.signal", lambda *a: None)
    with pytest.raises(Reached):
        cli.main(["run", "calc-web", "--agent", "console", "--agent-kit", "k", "--agent-cmd", "x", *extra])
    assert got == synced


def experiment_of(tmp_path, monkeypatch, done):
    schedule = [["a", "calc-web", 1], ["b", "calc-web", 1]]
    rec = {"arms": {"a": {"campaign": "c-a"}, "b": {"campaign": "c-b"}}, "schedule": schedule, "parallel": 1}
    for cid in ("c-a", "c-b"):
        (tmp_path / cid).mkdir()
        (tmp_path / cid / "campaign.json").write_text(json.dumps({"config": {"repeat": 1, "agent": {"adapter": "console", "kit": "k"}}}))
    monkeypatch.setattr(experiment, "load", lambda *a: rec)
    monkeypatch.setattr(experiment, "todo", lambda *a: schedule[done:])
    monkeypatch.setattr(pausing, "campaign_dir", lambda runs, cid: tmp_path / cid)
    monkeypatch.setattr(experiment, "attempt_argv", lambda *a: [sys.executable, "-c", "raise SystemExit(7)"])
    monkeypatch.setattr("signal.signal", lambda *a: None)


@pytest.mark.parametrize("done,synced", [(0, ["k"]), (1, [])])
def test_an_experiment_refreshes_a_kit_once_for_both_arms_and_never_part_way(tmp_path, monkeypatch, done, synced):
    got = []
    monkeypatch.setattr(kitsync, "sync", got.append)
    experiment_of(tmp_path, monkeypatch, done)
    assert experiment.run("e-1", tmp_path, sys.executable) == 7
    assert got == synced


def test_an_experiment_does_not_start_when_its_kit_cannot_be_refreshed(tmp_path, monkeypatch, capsys):
    def fail(kit):
        raise kitsync.SyncFailed("kit sync failed (HC_KIT_SYNC_K, exit 1)")

    monkeypatch.setattr(kitsync, "sync", fail)
    experiment_of(tmp_path, monkeypatch, 0)
    assert experiment.run("e-1", tmp_path, sys.executable) == 1
    assert "HC_KIT_SYNC_K" in capsys.readouterr().out


def test_an_experiment_paused_before_anything_was_graded_is_not_refreshed_again(tmp_path, monkeypatch):
    got = []
    monkeypatch.setattr(kitsync, "sync", got.append)
    experiment_of(tmp_path, monkeypatch, 0)
    experiment.run("e-1", tmp_path, sys.executable)
    experiment.run("e-1", tmp_path, sys.executable)
    assert got == ["k"]


def test_a_stop_during_the_refresh_is_heard_and_nothing_starts(tmp_path, monkeypatch):
    handlers = {}
    experiment_of(tmp_path, monkeypatch, 0)
    monkeypatch.setattr("signal.signal", lambda sig, fn: handlers.__setitem__(sig, fn))
    monkeypatch.setattr(kitsync, "sync", lambda kit: handlers[signal.SIGTERM](signal.SIGTERM, None))
    assert experiment.run("e-1", tmp_path, sys.executable) == 0     # the attempt that would exit 7 never ran
