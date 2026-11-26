from pathlib import Path

from hypercube import hosttraces


def _setup(tmp_path):
    run = tmp_path / "runs" / "calc-web-command-1"
    home = run / "agent-home"
    home.mkdir(parents=True)
    claude, sess = tmp_path / "claude", tmp_path / "sessions"
    mine = claude / "projects" / hosttraces.encode(home.resolve())
    mine.mkdir(parents=True)
    (mine / "s.jsonl").write_text("{}\n")
    other = claude / "projects" / "-home-ais-elsewhere"
    other.mkdir()
    sess.mkdir()
    (sess / "a.json").write_text(f'{{"cwd": "{home.resolve()}"}}')
    (sess / "b.json").write_text('{"cwd": "/home/ais/elsewhere"}')
    return run, claude, sess, mine, other


def test_collect_moves_only_this_attempts_traces(tmp_path):
    run, claude, sess, mine, other = _setup(tmp_path)
    moved = hosttraces.collect(run, claude=claude, sessions=sess)
    assert sorted(moved) == [f"host-traces/claude-projects/{mine.name}", "host-traces/pi-bridge-sessions/a.json"]
    assert not mine.exists() and other.exists() and (sess / "b.json").exists() and not (sess / "a.json").exists()
    assert (run / "host-traces" / "claude-projects" / mine.name / "s.jsonl").read_text() == "{}\n"
    assert hosttraces.collect(run, claude=claude, sessions=sess) == []  # nothing left the second time


def test_sweep_and_missing_folders(tmp_path):
    run, claude, sess, mine, _ = _setup(tmp_path)
    assert hosttraces.sweep(tmp_path / "runs", claude=claude, sessions=sess) == {
        run.name: [f"host-traces/claude-projects/{mine.name}", "host-traces/pi-bridge-sessions/a.json"]}
    assert hosttraces.collect(run, claude=tmp_path / "none", sessions=tmp_path / "none") == []


def test_encode_matches_claude_code():
    assert hosttraces.encode(Path("/home/ais/thehypercube/runs/x_y-1/agent-home")) == \
        "-home-ais-thehypercube-runs-x-y-1-agent-home"
