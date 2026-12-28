"""One-file rooms (hypercube/onefile.py): a whole room as one pasted <id>.room.yaml, unpacked into a normal folder."""

import json
import os
import re
import shutil
import stat

import pytest

from hypercube import cli, onefile, rooms
from hypercube import task as taskmod
from hypercube.config import settings


def guide_example() -> str:
    return re.search(r"```yaml\n(.*?)```", rooms.GUIDE.read_text(), re.S).group(1)


def tree(root):
    """{relative path: (bytes, executable)} plus the empty folders, for comparing two rooms exactly."""
    files, empty = {}, []
    for dirpath, dirnames, filenames in os.walk(root):
        rel = os.path.relpath(dirpath, root)
        if not dirnames and not filenames and rel != ".":
            empty.append(rel)
        for f in filenames:
            p = os.path.join(dirpath, f)
            r = os.path.relpath(p, root)
            if r in (onefile.MARKER, rooms.SEAL, rooms.WARDEN):
                continue
            files[r] = (open(p, "rb").read(), bool(os.stat(p).st_mode & stat.S_IXUSR))
    return files, sorted(empty)


def write(rid, text):
    p = settings.rooms_dir / f"{rid}{onefile.SUFFIX}"
    p.write_text(text)
    return p


def run_cli(capsys, *argv):
    with pytest.raises(SystemExit) as e:
        cli.main(list(argv))
    out = capsys.readouterr()
    return e.value.code or 0, out.out, out.err


def test_the_guide_example_is_a_one_file_room_that_passes_on_paper():
    src = write("add-the-column", guide_example())
    t = taskmod.load("add-the-column")
    assert (t.origin, t.form, t.source) == ("added", "file", src.resolve())
    assert t.root == (settings.rooms_dir / onefile.UNPACKED / "add-the-column").resolve()
    assert (t.root / "env" / "Dockerfile").read_text() == onefile.STANDARD_DOCKERFILE
    assert os.stat(t.root / "solution" / "solve.sh").st_mode & stat.S_IXUSR
    out = rooms.check("add-the-column", static=True)
    assert out.exit == 0 and out.form == "file", [g.as_dict() for g in out.gates if g.state == "fail"]
    st = rooms.state(t)
    assert st["form"] == "file" and st["source"] == str(src.resolve()) and st["state"] == "draft"
    assert [x.id for x in taskmod.discover() if x.origin == "added"] == ["add-the-column"]


def seal(t):
    (t.root / rooms.SEAL).write_text(json.dumps({"room": t.id, "hash": rooms.room_hash(t.root)}))


def test_unpacked_again_only_when_the_file_changes():
    src = write("add-the-column", guide_example())
    t = taskmod.load("add-the-column")
    seal(t)
    assert rooms.state(taskmod.load("add-the-column"))["state"] == "proven"
    src.write_text(src.read_text())          # same content, new mtime: nothing is unpacked, the seal stays
    assert rooms.state(taskmod.load("add-the-column"))["state"] == "proven"
    src.write_text(src.read_text().replace("Add up the column\n", "Add up the column, quickly\n", 1))
    t2 = taskmod.load("add-the-column")
    assert t2.spec["title"] == "Add up the column, quickly"
    assert not (t2.root / rooms.SEAL).exists() and rooms.state(t2)["state"] == "draft"
    assert not [p for p in (settings.rooms_dir / onefile.UNPACKED).iterdir() if p.name.startswith(".")]


def test_both_forms_of_a_room_have_the_same_hash_and_round_trip_exactly(tmp_path):
    rooms.new("parcel-sort")
    folder = settings.rooms_dir / "parcel-sort"
    extra = {"fixtures/blob.bin": bytes(range(256)) * 3, "fixtures/crlf.txt": b"one\r\ntwo\r\n",
             "fixtures/no-newline.txt": b"last line has none", "fixtures/trailing.txt": b"spaces   \n\ttab\n\n\n",
             "fixtures/indented.txt": b"  starts indented\nthen not\n", "fixtures/empty.txt": b"",
             "fixtures/newlines.txt": b"\n\n", "fixtures/unicode.txt": "caf\u00e9 \u2603\n".encode(),
             "fixtures/nul.txt": b"a\x00b\n", "fixtures/run-me": b"#!/bin/sh\necho hi\n", "solution/plain.sh": b"echo\n"}
    for rel, data in extra.items():
        (folder / rel).write_bytes(data)
    os.chmod(folder / "fixtures" / "run-me", 0o755)
    os.chmod(folder / "solution" / "plain.sh", 0o644)
    (folder / "fixtures" / "empty-dir" / "inner").mkdir(parents=True)
    y = folder / "task.yaml"
    y.write_bytes(y.read_bytes().rstrip(b"\n") + b"  # no final newline")
    before, h = tree(folder), rooms.room_hash(folder)
    text = onefile.pack(folder)
    assert '"fixtures/blob.bin": {base64:' in text and '"fixtures/run-me": {mode: "755"' in text
    assert '"solution/plain.sh": {mode: "644"' in text and "empty-dir/inner" in text
    assert '"fixtures/orders.csv": |' in text   # plain text stays readable
    shutil.move(str(folder), tmp_path / "away")
    write("parcel-sort", text)
    t = taskmod.load("parcel-sort")
    assert t.form == "file" and rooms.room_hash(t.root) == h
    assert tree(t.root) == before


def test_room_pack_and_unpack_commands(capsys, tmp_path):
    rooms.new("parcel-sort")
    folder = settings.rooms_dir / "parcel-sort"
    seal_hash = rooms.room_hash(folder)
    (folder / rooms.SEAL).write_text(json.dumps({"room": "parcel-sort", "hash": seal_hash}))
    cli.main(["room", "pack", "parcel-sort", "-o", str(tmp_path / "p.room.yaml")])
    capsys.readouterr()
    text = (tmp_path / "p.room.yaml").read_text()
    cli.main(["room", "pack", "parcel-sort"])
    assert capsys.readouterr().out == text
    shutil.rmtree(folder)
    write("parcel-sort", text)
    cli.main(["room", "unpack", "parcel-sort"])
    out = capsys.readouterr().out
    assert "NEXT: hypercube room check parcel-sort" in out
    assert folder.is_dir() and not (settings.rooms_dir / "parcel-sort.room.yaml").exists()
    assert not (folder / onefile.MARKER).exists() and rooms.room_hash(folder) == seal_hash
    code, _, err = run_cli(capsys, "room", "unpack", "parcel-sort")
    assert code and "there is no" in str(code) + err


@pytest.mark.parametrize("path", ["/etc/passwd", "../outside", "a/../b", "a\\b", "C:/x", "./x", "a//b"])
def test_paths_in_files_must_stay_inside_the_room(path):
    text = guide_example().replace("  fixtures/numbers.txt: |", f"  {json.dumps(path)}: |")
    with pytest.raises(onefile.OneFileError):
        onefile.parse(text)


@pytest.mark.parametrize("bad, words", [
    ("  task.yaml: |\n    id: x\n", "task.yaml cannot be given here"),
    ("  fixtures/numbers.txt/inner: x\n", "is a file and a folder at once"),
    ("  grader/x.bin: {base64: \"!!!\"}\n", "not valid base64"),
    ("  grader/x.sh: {text: \"echo\", mode: \"rwx\"}\n", "mode must be three digits"),
])
def test_bad_entries_in_files_are_refused_in_plain_words(bad, words):
    with pytest.raises(onefile.OneFileError, match=re.escape(words)):
        onefile.parse(guide_example() + bad)


def test_a_broken_file_is_listed_and_its_check_names_the_line(capsys):
    text = guide_example().replace("difficulty: easy", "difficulty: easy: really")
    write("add-the-column", text)
    problems = []
    assert "add-the-column" not in [t.id for t in taskmod.discover(problems)]
    assert problems and re.search(r"add-the-column.room.yaml line 6: a colon and a space inside a value", problems[0]["problem"])
    cli.main(["room", "list"])
    assert re.search(r"add-the-column\s+added\s+broken\s+add-the-column.room.yaml line 6", capsys.readouterr().out)
    code, out, _ = run_cli(capsys, "room", "check", "add-the-column")
    assert code == 1 and re.search(r"FAIL  shape .*line 6", out)
    nxt = [x for x in out.splitlines() if x.startswith("NEXT:")]
    assert len(nxt) == 1 and "fix it in" in nxt[0] and "add-the-column.room.yaml" in nxt[0]
    write("add-the-column", "id: [unclosed\n")
    with pytest.raises(taskmod.TaskError):
        taskmod.load("add-the-column")


def test_a_room_that_is_both_a_folder_and_a_file_is_an_error(capsys):
    rooms.new("parcel-sort")
    write("parcel-sort", guide_example().replace("id: add-the-column", "id: parcel-sort"))
    problems = []
    assert "parcel-sort" not in [t.id for t in taskmod.discover(problems)]
    assert "both a folder" in problems[0]["problem"]
    with pytest.raises(taskmod.TaskError, match="both a folder"):
        taskmod.load("parcel-sort")
    g = rooms.check("parcel-sort", static=True).gates[0]
    assert g.state == "fail" and "remove one of them" in g.next


def test_a_new_one_file_room_points_at_the_file(capsys):
    cli.main(["room", "new", "parcel-sort", "--one-file"])
    out = capsys.readouterr().out
    src = settings.rooms_dir / "parcel-sort.room.yaml"
    assert src.is_file() and not (settings.rooms_dir / "parcel-sort").exists() and f"file: {src}" in out
    assert "\nprompt: |" in src.read_text() and "env/Dockerfile" not in src.read_text()
    code, out, _ = run_cli(capsys, "room", "check", "parcel-sort")
    fails = [x for x in out.splitlines() if x.startswith("  FAIL")]
    assert code == 1 and len(fails) == 1 and "yours" in fails[0]
    nxt = [x for x in out.splitlines() if x.startswith("NEXT:")][0]
    assert "the text under `prompt`, files: fixtures/orders.csv, files: grader/truth.json" in nxt and f"(edit {src})" in nxt
    assert "one file" in out.splitlines()[0]


def test_untrusted_applies_to_one_file_rooms():
    text = guide_example().replace("      script: check.py\n", "      script: check.py\n      where: host\n")
    write("add-the-column", text)
    out = rooms.check("add-the-column", static=True, untrusted=True)
    bad = [g for g in out.gates if g.state == "fail"]
    assert bad[0].id == "contained" and "edit" in bad[0].next and ".room.yaml" in bad[0].next


def test_pack_refuses_links_and_big_rooms(tmp_path):
    rooms.new("parcel-sort")
    folder = settings.rooms_dir / "parcel-sort"
    (folder / "fixtures" / "link").symlink_to("orders.csv")
    with pytest.raises(ValueError, match="fixtures/link is a symbolic link.*replace it with the file"):
        onefile.pack(folder)
    (folder / "fixtures" / "link").unlink()
    (folder / "fixtures" / "big.bin").write_bytes(b"x" * (onefile.MAX_BYTES + 1))
    with pytest.raises(ValueError, match="keep it as a folder.*env/Dockerfile"):
        onefile.pack(folder)
    with pytest.raises(onefile.OneFileError, match="over 2 MB"):
        onefile.parse("x" * (onefile.MAX_BYTES + 1))


def test_cube_failures_of_a_one_file_room_point_into_the_file(monkeypatch):
    from hypercube import docker as dk
    from hypercube import runner
    src = write("add-the-column", guide_example())
    checks = [{"id": "total", "type": "command", "passed": False, "skipped": False, "score": 0, "detail": "total.txt holds None"}]

    def fake(task, adapter, **kw):
        return {"result": {"passed": False, "score": 0.0, "infra_errors": [], "checks": checks},
                "manifest": {"run_id": "r", "agent_result": {"status": "done"}}}
    monkeypatch.setattr(runner, "run", fake)
    monkeypatch.setattr(runner, "build_task", lambda *a, **k: {})
    monkeypatch.setattr(dk, "available", lambda: None)
    out = rooms.check("add-the-column", repeat=1)
    g = next(x for x in out.gates if x.id == "reference-passes")
    assert "Make files: solution/solve.sh produce" in g.next and g.next.endswith(f"(edit {src})")


def test_one_file_rooms_take_numbers_too():
    a = rooms.new("one-a", one_file=True)
    b = rooms.new("one-b")
    assert (a["number"], b["number"]) == (rooms.first_added(), rooms.first_added() + 1)
    assert taskmod.load("one-a").spec["room"] == rooms.first_added()
