"""Checkpoint bookkeeping and state rebuilding, and the timeline summary. No Docker needed."""
import io
import json
import tarfile

from hypercube import checkpoints as cp
from hypercube import timeline


def _tar(files: dict) -> bytes:
    buf = io.BytesIO()
    with tarfile.open(fileobj=buf, mode="w") as t:
        for name, data in files.items():
            if data is None:
                i = tarfile.TarInfo(name.lstrip("/"))
                i.type = tarfile.DIRTYPE
                t.addfile(i)
            else:
                i = tarfile.TarInfo(name.lstrip("/"))
                i.size = len(data)
                t.addfile(i, io.BytesIO(data))
    return buf.getvalue()


def test_listing_and_changes():
    raw = "f\t3\t1.0\t1.0\t11\t644\t/w/a\0d\t4096\t1.0\t1.0\t12\t755\t/w/d\0l\t1\t1.0\t1.0\t13\t777\t/w/l\0"
    prev = cp.parse_listing(raw)
    assert prev["/w/a"][0] == "f" and len(prev) == 3
    now = dict(prev)
    now["/w/a"] = ("f", "4", "2.0", "2.0", "11", "644")   # rewritten
    now["/w/d"] = ("d", "4096", "9.0", "9.0", "12", "755")  # a directory's mtime alone is not a change
    now["/w/b"] = ("f", "1", "2.0", "2.0", "14", "644")
    del now["/w/l"]
    assert cp.changed_paths(prev, now) == (["/w/a", "/w/b"], ["/w/l"])


def test_store_dedupes_and_state_rebuilds(tmp_path):
    store = cp.Store(tmp_path / "checkpoints")
    e0, new0, _ = cp.unpack(store, _tar({"/w": None, "/w/a": b"one", "/w/d": None, "/w/d/x": b"x"}), 10**6)
    store.write_entries(0, e0)
    e1, new1, _ = cp.unpack(store, _tar({"/w/a": b"two"}), 10**6)
    store.write_entries(1, e1)
    e2, new2, big = cp.unpack(store, _tar({"/w/a": b"one", "/w/huge": b"z" * 50}), 10)
    store.write_entries(2, e2)
    assert new0 > 0 and new2 == 0 and big == ["/w/huge"]  # "one" was stored once
    (tmp_path / "checkpoints" / "index.jsonl").write_text("".join(json.dumps(x) + "\n" for x in [
        {"n": 0, "seq": 0, "changed": [], "deleted": []},
        {"n": 1, "seq": 5, "changed": ["/w/a"], "deleted": []},
        {"n": 2, "seq": 9, "changed": ["/w/a"], "deleted": ["/w/d"]}]))
    s, at = cp.state_at(tmp_path, seq=7)
    assert at["n"] == 1 and store.get(s["/w/a"]["sha"]) == b"two" and "/w/d/x" in s
    s, at = cp.state_at(tmp_path, seq=100)
    assert at["seq"] == 9 and store.get(s["/w/a"]["sha"]) == b"one" and "/w/d/x" not in s and "/w/d" not in s
    with tarfile.open(fileobj=io.BytesIO(cp.build_tar(tmp_path, s))) as t:
        assert sorted(m.name for m in t) == ["w", "w/a"]


def test_full_store_refuses_later_points(tmp_path):
    (tmp_path / "checkpoints").mkdir()
    (tmp_path / "checkpoints" / "index.jsonl").write_text(
        json.dumps({"n": 0, "seq": 0, "changed": [], "deleted": [], "full": True}) + "\n"
        + json.dumps({"n": 1, "seq": 4, "changed": [], "deleted": []}) + "\n")
    try:
        cp.state_at(tmp_path, seq=4)
    except ValueError as e:
        assert "size cap" in str(e)
    else:
        raise AssertionError("expected a refusal")


def test_timeline_names_the_breaking_command(tmp_path):
    trace = [{"seq": 16, "kind": "exec.end", "phase": "builder", "data": {"cmd": "git commit"}},
             {"seq": 20, "kind": "exec.end", "phase": "tidy", "data": {"cmd": "git reset --soft HEAD~1"}}]
    (tmp_path / "trace.jsonl").write_text("".join(json.dumps(e) + "\n" for e in trace))
    by_n = {0: {"n": 0, "seq": 0}, 1: {"n": 1, "seq": 16}, 2: {"n": 2, "seq": 20}}
    g = lambda ok: {"history": {"passed": ok, "score": float(ok), "skipped": False}}  # noqa: E731
    graded = {0: {"checks": g(False), "score": 0, "passed": False},
              1: {"checks": g(True), "score": 1, "passed": True},
              2: {"checks": g(False), "score": 0, "passed": False}}
    data = timeline.summarize(tmp_path, graded, by_n, every=1, refine=True)
    h = data["checks"]["history"]
    assert h["first_pass"]["seq"] == 16 and h["broke"][0]["seq"] == 20 and h["broke"][0]["exact"]
    assert h["broke"][0]["phase"] == "tidy" and "git reset" in timeline.render(data)
    assert (tmp_path / "timeline.json").exists()


class FakeRoom:
    """A sandbox whose files change while a checkpoint copies them: each listing and each tar returns the next one."""

    def __init__(self, listings, tars):
        self.listings, self.tars, self.name = list(listings), list(tars), "fake"

    def exec(self, cmd, **kw):
        from types import SimpleNamespace
        return SimpleNamespace(stdout=self.listings.pop(0))


def _ls(**files):
    return "".join(f"f\t{size}\t{mt}\t{mt}\t{ino}\t644\t/w/{name}\0" for name, (size, mt, ino) in files.items())


def _checkpointer(tmp_path, room):
    from types import SimpleNamespace
    c = cp.Checkpointer(room, SimpleNamespace(watch=["/w"], spec={}), tmp_path)
    c._tar = lambda paths: room.tars.pop(0)
    return c


def test_a_file_that_changed_while_it_was_copied_is_copied_again(tmp_path):
    room = FakeRoom([_ls(a=(3, 1.0, 1)), _ls(a=(3, 1.0, 1)),   # start: listed, copied, listed again
                     _ls(a=(4, 2.0, 1)), _ls(a=(5, 2.5, 1)),   # after: listed, copied, but it moved on meanwhile
                     _ls(a=(5, 2.5, 1)), _ls(a=(5, 2.5, 1))],  # listed again, copied, and it held still
                    [_tar({"/w/a": b"one"}), _tar({"/w/a": b"twoo"}), _tar({"/w/a": b"three"})])
    c = _checkpointer(tmp_path, room)
    c.start()
    c.after(7)
    idx = c.store.index()
    assert [(x["n"], x["seq"], x.get("torn")) for x in idx] == [(0, 0, None), (1, 7, None)]
    assert idx[1]["retries"] == 1
    s, _ = cp.state_at(tmp_path, seq=7)
    assert c.store.get(s["/w/a"]["sha"]) == b"three"


def test_a_file_that_never_held_still_is_marked_torn_and_taken_again_next_time(tmp_path):
    moving = [_ls(a=(i, float(i), 1), b=(1, 1.0, 2)) for i in range(10, 17)]
    room = FakeRoom([_ls(a=(3, 1.0, 1), b=(1, 1.0, 2)), _ls(a=(3, 1.0, 1), b=(1, 1.0, 2))] + moving
                    + [_ls(a=(16, 16.0, 1), b=(1, 1.0, 2))] * 2,
                    [_tar({"/w/a": b"x", "/w/b": b"b"})] + [_tar({"/w/a": b"y" * i}) for i in range(4)])
    c = _checkpointer(tmp_path, room)
    c.start()
    c.after(5)      # a changes under every copy
    c.after(9)      # a holds still now: it is taken again although its listing matches the last one
    idx = c.store.index()
    assert idx[1]["torn"] == ["/w/a"] and idx[1]["retries"] == 2
    assert idx[2]["changed"] == ["/w/a"] and "torn" not in idx[2]


def test_a_torn_checkpoint_is_named_until_a_later_one_takes_the_file_cleanly(tmp_path):
    (tmp_path / "checkpoints").mkdir()
    (tmp_path / "checkpoints" / "index.jsonl").write_text("".join(json.dumps(x) + "\n" for x in [
        {"n": 0, "seq": 0, "changed": [], "deleted": []},
        {"n": 1, "seq": 4, "changed": ["/w/a", "/w/b"], "deleted": [], "torn": ["/w/a"]},
        {"n": 2, "seq": 6, "changed": ["/w/b"], "deleted": []},
        {"n": 3, "seq": 9, "changed": ["/w/a"], "deleted": []}]))
    assert cp.torn_in(tmp_path, 0) == [] and cp.torn_in(tmp_path, 1) == ["/w/a"] and cp.torn_in(tmp_path, 2) == ["/w/a"]
    assert cp.torn_in(tmp_path, 3) == []
    data = {"every": 1, "refined": True, "graded": 2, "checkpoints": 2, "checks": {},
            "points": [{"n": 1, "seq": 4, "score": 1.0, "passed": True, "checks": {}, "torn": ["/w/a"]},
                       {"n": 3, "seq": 9, "score": 1.0, "passed": True, "checks": {}, "torn": []}]}
    out = timeline.render(data)
    assert "     4* " in out and "     9  " in out and "half-written" in out


def test_a_checkpoint_listed_after_later_actions_names_them():
    ev = [{"seq": 5, "ts": 10.0, "source": "agent", "kind": "exec.end"},
          {"seq": 6, "ts": 10.4, "source": "agent", "kind": "file.write"},
          {"seq": 7, "ts": 10.6, "source": "agent", "kind": "exec.start"},
          {"seq": 8, "ts": 10.7, "source": "harness", "kind": "exec.start"},
          {"seq": 9, "ts": 12.0, "source": "agent", "kind": "exec.start"}]
    assert cp.later_actions({"n": 1, "seq": 5, "listed": 11.0}, ev) == [6, 7]
    assert cp.later_actions({"n": 1, "seq": 5}, ev) == [] and cp.later_actions({"n": 0, "seq": 0, "listed": 11.0}, ev) == []
