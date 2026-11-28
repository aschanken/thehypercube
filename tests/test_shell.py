"""`hypercube shell`: which record a run's end state is rebuilt from, and what is refused. Docker is not used."""
import gzip
import hashlib
import io
import json
import tarfile

import pytest

from hypercube import checkpoints as cp
from hypercube import shell


def sha(b: bytes) -> str:
    return hashlib.sha256(b).hexdigest()


def tar_gz(files: dict[str, bytes]) -> bytes:
    buf = io.BytesIO()
    with tarfile.open(fileobj=buf, mode="w") as t:
        for p, data in files.items():
            i = tarfile.TarInfo(p.lstrip("/"))
            i.size = len(data)
            t.addfile(i, io.BytesIO(data))
    return gzip.compress(buf.getvalue())


def make_run(tmp_path, *, checkpoints=None, after=None, kept=None, before=None):
    """checkpoints: [{index line fields}] with entries; after: {path: bytes} the end state; kept: what the tar holds."""
    (tmp_path / "manifest.json").write_text(json.dumps({"run_id": "r1", "task": {"id": "t"}}))
    if checkpoints:
        store = cp.Store(tmp_path / "checkpoints")
        with open(tmp_path / "checkpoints" / "index.jsonl", "w") as fh:
            for line, entries in checkpoints:
                store.write_entries(line["n"], {p: {"t": "f", "sha": store.put(b)[0], "mode": 0o644} for p, b in entries.items()})
                fh.write(json.dumps(line) + "\n")
    snaps = tmp_path / "snapshots"
    if after is not None:
        snaps.mkdir()
        (snaps / "after.json").write_text(json.dumps({"files": {p: {"sha256": sha(b)} for p, b in after.items()}}))
        (snaps / "after.tar.gz").write_bytes(tar_gz(after if kept is None else kept))
    if before is not None:
        snaps.mkdir(exist_ok=True)
        (snaps / "before.json").write_text(json.dumps({"files": {p: {"sha256": sha(b)} for p, b in before.items()}}))
    return tmp_path


CP = [({"n": 0, "seq": 0, "changed": [], "deleted": []}, {"/workspace/a": b"1"}),
      ({"n": 1, "seq": 7, "changed": ["/workspace/a"], "deleted": []}, {"/workspace/a": b"2"})]


def test_the_end_state_is_the_last_checkpoint_when_there_is_one(tmp_path):
    run = make_run(tmp_path, checkpoints=CP, after={"/workspace/a": b"2"})
    pl = shell.plan(run)
    assert pl.kind == "checkpoint" and pl.last and pl.cp["n"] == 1 and pl.state["/workspace/a"]["sha"] == sha(b"2")


def test_at_and_n_pick_the_same_point_as_regrade(tmp_path):
    run = make_run(tmp_path, checkpoints=CP)
    assert shell.plan(run, seq=3).cp["n"] == 0 and not shell.plan(run, seq=3).last
    assert shell.plan(run, n=1).cp["seq"] == 7


def test_without_checkpoints_the_after_snapshot_is_used(tmp_path):
    run = make_run(tmp_path, after={"/workspace/a": b"2"})
    assert shell.plan(run).kind == "after"


def test_a_run_with_neither_is_refused_and_the_message_names_what_is_missing(tmp_path):
    run = make_run(tmp_path)
    with pytest.raises(shell.Cannot) as e:
        shell.plan(run)
    msg = str(e.value)
    assert "no checkpoints" in msg and "snapshots/after.json" in msg and "snapshots/after.tar.gz" in msg


def test_at_without_checkpoints_is_refused(tmp_path):
    with pytest.raises(shell.Cannot, match="no checkpoints"):
        shell.plan(make_run(tmp_path, after={"/workspace/a": b"x"}), seq=3)


def test_checkpoints_that_stopped_at_the_size_cap_are_not_the_end_state(tmp_path):
    capped = [CP[0], ({**CP[1][0], "full": True}, CP[1][1])]
    run = make_run(tmp_path, checkpoints=capped)
    with pytest.raises(shell.Cannot, match="size cap"):
        shell.plan(run)
    # ...but the after snapshot can stand in when it has the files
    other = tmp_path / "b"
    other.mkdir()
    assert shell.plan(make_run(other, checkpoints=capped, after={"/workspace/a": b"2"})).kind == "after"


def test_an_after_snapshot_missing_changed_files_is_refused_before_anything_is_built(tmp_path):
    big = b"x" * 10
    run = make_run(tmp_path, after={"/workspace/a": b"new", "/workspace/big.bin": big, "/workspace/same": b"s"},
                   kept={"/workspace/a": b"new"}, before={"/workspace/a": b"old", "/workspace/same": b"s"})
    with pytest.raises(shell.Cannot) as e:
        shell.plan(run)
    assert "1 of the 3 files" in str(e.value) and "/workspace/big.bin" in str(e.value)


def test_a_file_the_room_already_has_is_not_a_gap(tmp_path):
    run = make_run(tmp_path, after={"/workspace/a": b"new", "/workspace/same": b"s"}, kept={"/workspace/a": b"new"})
    assert shell.after_gaps(run, {"/workspace/same": sha(b"s")}) == ([], 2)
    assert shell.after_gaps(run, {})[0] == ["/workspace/same"]


def test_checkpoint_state_is_compared_with_the_end_of_run_hashes(tmp_path):
    run = make_run(tmp_path, checkpoints=CP, after={"/workspace/a": b"2", "/workspace/b": b"3", "/workspace/x/.cache/c": b"4"})
    state, _ = cp.state_at(run)
    n, off = shell.compare_end(run, state, ["*/.cache"])
    assert (n, off) == (2, ["/workspace/b"])


class FakeRoom:
    """Just enough of a Sandbox for restore_after: a dict of files, and the commands it is given."""
    def __init__(self, files):
        self.files, self.ran = dict(files), []
        self.stdout_for = {}

    def exec(self, cmd, **kw):
        self.ran.append(cmd)
        if cmd.startswith("for r in"):
            out = "".join(f"{sha(b)}  {p}\n" for p, b in sorted(self.files.items()))
            return type("R", (), {"stdout": out, "stderr": "", "exit_code": 0})()
        if cmd.startswith("xargs"):
            for p in kw["stdin"].decode().split("\0"):
                self.files.pop(p, None)
        if cmd.startswith("tar -x"):
            with tarfile.open(fileobj=io.BytesIO(kw["stdin"])) as t:
                for m in t:
                    self.files["/" + m.name] = t.extractfile(m).read()
        return type("R", (), {"stdout": "", "stderr": "", "exit_code": 0})()


class T:
    watch = ["/workspace"]


def test_restore_after_puts_back_changed_files_removes_deleted_ones_and_verifies(tmp_path):
    run = make_run(tmp_path, after={"/workspace/a": b"new", "/workspace/same": b"s"})
    room = FakeRoom({"/workspace/a": b"old", "/workspace/same": b"s", "/workspace/gone": b"g"})
    assert shell.restore_after(room, T, run) == {"files": 2, "removed": 1}
    assert room.files == {"/workspace/a": b"new", "/workspace/same": b"s"}


def test_restore_after_refuses_when_the_room_does_not_match_afterwards(tmp_path):
    run = make_run(tmp_path, after={"/workspace/a": b"new"})
    room = FakeRoom({"/workspace/a": b"old"})
    room.exec_orig = room.exec

    def broken(cmd, **kw):
        r = room.exec_orig(cmd, **kw)
        if cmd.startswith("tar -x"):
            room.files["/workspace/a"] = b"garbled"
        return r
    room.exec = broken
    with pytest.raises(shell.Cannot, match="not exactly as it left them"):
        shell.restore_after(room, T, run)


def test_restore_after_names_what_the_snapshot_lacks(tmp_path):
    run = make_run(tmp_path, after={"/workspace/a": b"new", "/workspace/big": b"B"}, kept={"/workspace/a": b"new"})
    with pytest.raises(shell.Cannot, match="1 of the 2 files .*/workspace/big"):
        shell.restore_after(FakeRoom({}), T, run)


def test_the_state_line_says_what_and_how_exact():
    pl = shell.Plan("checkpoint", {}, {"n": 4, "seq": 31}, last=True)
    line = shell.state_line("r1", pl, {"files": 9, "removed": 2}, checked=9, off=[], end_checked=9, end_off=[], skip=["*/.cache"])
    assert "checkpoint 4" in line and "seq 31" in line and "9 files compared by hash, all match" in line
    assert "agrees with the run's end-of-run file hashes" in line and "processes the agent started are not running" in line
    bad = shell.state_line("r1", pl, {"files": 9, "removed": 2}, checked=9, off=["/w/x"], end_checked=9, end_off=["/w/y"])
    assert "1 differ (for example /w/x)" in bad and "differs from the run's end-of-run file hashes in 1 of 9" in bad
    after = shell.state_line("r1", shell.Plan("after"), {"files": 5, "removed": 0})
    assert "`after` snapshot" in after and "match the run's end-of-run hashes" in after
