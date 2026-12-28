"""`hypercube calibrate`: the recorder against a direct line, the workload's own timings, and the watchers' figures
from runs on disk. The room measurement needs Docker and is run by hand; its parts are tested here."""
import json
from pathlib import Path

from hypercube import calibrate, task as taskmod
from hypercube.cli import build_parser


def test_the_recorder_is_timed_against_a_direct_line_in_pairs():
    r = calibrate.recorder(calls=4, tokens=20)
    assert r["upstream"] == "stub" and r["calls"] == 4 and r["failed"] == 0
    assert r["chunks"] == 22                      # 20 deltas, the last with usage, and [DONE]
    for key in ("first", "total"):
        x = r[key]
        assert x["direct_s"] > 0 and x["recorded_s"] > 0 and x["overhead_s"] is not None
    assert r["per_chunk_s"] is not None
    text = calibrate.recorder_text(r)
    assert "4 calls each way" in text and "first chunk" in text and "whole reply" in text


def test_the_workload_prints_each_step_and_the_parser_reads_it():
    t = taskmod.load(calibrate.TASK_DIR)
    assert t.id == "calibrate" and t.status == "ready" and t.watch == ["/workspace"]
    for step in calibrate.STEPS:
        assert f"step {step} " in t.prompt or step == "total"
    out = "noise\n@@HC-CALIB commands 1500\r\n@@HC-CALIB total 2000000\n"
    assert calibrate.steps_from(out) == {"commands": 0.0015, "total": 2.0}


def test_a_recording_is_read_back_as_text(tmp_path):
    cast = tmp_path / "console.cast"
    cast.write_text('{"version": 3}\n[0.1, "o", "@@HC-CALIB commands 10\\r\\n"]\n[0.2, "x", "0"]\n[0.3, "o", "@@HC-CALIB total 20\\r\\n"]\n')
    assert calibrate.steps_from(calibrate.cast_text(cast)) == {"commands": 0.00001, "total": 0.00002}


def test_the_watchers_own_figures_are_read_from_console_runs(tmp_path):
    def run(name, mode, cpu, agent_s, cps=()):
        d = tmp_path / name
        d.mkdir()
        (d / "manifest.json").write_text(json.dumps({"mode": mode, "phases": {"agent": agent_s}, "commands": 7,
            "agent_result": {"files_watched": {"cpu_s": cpu, "scan_ms": 2.0, "rss_kb_peak": 20480}}}))
        if cps:
            (d / "checkpoints").mkdir()
            (d / "checkpoints" / "index.jsonl").write_text("".join(json.dumps({"n": i, "ms": ms}) + "\n" for i, ms in enumerate(cps)))
    run("a", "console", 1.0, 100.0, cps=(200, 300))
    run("b", "console", 3.0, 100.0)
    run("c", None, 9.0, 100.0)
    r = calibrate.runs(tmp_path)
    assert r["count"] == 2 and r["median"]["watcher_cpu_s"] == 2.0 and r["median"]["watcher_share"] == 0.02
    assert r["max"]["watcher_share"] == 0.03 and r["runs"][0]["checkpoint_s"] == 0.5 and r["runs"][1]["checkpoint_s"] is None
    assert "2 console runs" in calibrate.runs_text(r) and "2.00% of agent time (3.00%)" in calibrate.runs_text(r)
    assert calibrate.runs_text(calibrate.runs(tmp_path / "none")) == "no console runs on disk"


def test_the_room_table_says_what_it_measured():
    r = {"observe": {"tier": "hooked", "version": 1}, "rounds": 2, "checkpoints": True, "incomplete": 0,
         "steps": [{"step": "shell_loop", "plain_s": 0.04, "watched_s": 1.2, "overhead_s": 1.16, "overhead_pct": 2900.0}],
         "watchers": {"cpu_s": 0.25, "scan_ms": 0.1, "rss_kb": 16000, "checkpoints": 5, "checkpoint_s": 1.1,
                      "commands_seen": 46, "tripwires": 0}}
    text = calibrate.room_text(r)
    assert "hooked v1" in text and "+1.160 s" in text and "+2900%" in text and "46 commands seen" in text


def test_calibrate_is_a_command_with_three_measurements():
    p = build_parser()
    assert p.parse_args(["calibrate", "recorder", "--calls", "3"]).calls == 3
    assert p.parse_args(["calibrate", "room", "--rounds", "2", "--no-checkpoints"]).no_checkpoints is True
    assert p.parse_args(["calibrate", "runs"]).action == "runs"


def test_the_calibration_room_ships_with_the_package():
    import tomllib
    data = tomllib.loads((Path(__file__).parents[1] / "pyproject.toml").read_text())
    assert "calibration/**/*" in data["tool"]["setuptools"]["package-data"]["hypercube"]
