"""skills/hypercube-room-builder: the Hermes skill that takes an agent from an idea to a room zip the Dock accepts.

Its script (scripts/roomkit.py) wraps `hypercube room ...`; these tests keep it in step with the Dock's limits and zip
reader, and keep SKILL.md naming only commands the script has."""
import importlib.util
import os
import re
import sys
import zipfile
from pathlib import Path

import pytest
import yaml

from hypercube import onefile, rooms
from hypercube.config import settings

SKILL_DIR = Path(__file__).resolve().parent.parent / "skills" / "hypercube-room-builder"
REPO = SKILL_DIR.parent.parent


@pytest.fixture(scope="module")
def kit():
    spec = importlib.util.spec_from_file_location("roomkit", SKILL_DIR / "scripts" / "roomkit.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


@pytest.fixture
def cli(tmp_path, monkeypatch):
    """A `hypercube` program for the kit to find: this checkout's CLI, run by this Python."""
    shim = tmp_path / "bin" / "hypercube"
    shim.parent.mkdir()
    shim.write_text(f'#!/bin/sh\nPYTHONPATH="{REPO}" exec "{sys.executable}" -m hypercube.cli "$@"\n')
    shim.chmod(0o755)
    (shim.parent / "python").symlink_to(sys.executable)
    monkeypatch.setenv("HC_BIN", str(shim))
    monkeypatch.setenv("PYTHONPATH", str(REPO))
    monkeypatch.setenv("HC_ROOMKIT_HOME", str(tmp_path / "bench"))
    return shim


def a_room(folder: Path) -> Path:
    """A finished room folder: the guide's example, unpacked."""
    text = re.search(r"```yaml\n(.*?)```", rooms.GUIDE.read_text(), re.S).group(1)
    onefile.write_tree(folder, onefile.parse(text, "the guide's example"))
    return folder


def test_the_kit_has_the_docks_limits(kit):
    assert (kit.MAX_ZIP_BYTES, kit.MAX_BYTES, kit.MAX_MEMBERS) == (onefile.MAX_ZIP_BYTES, onefile.MAX_BYTES, onefile.MAX_MEMBERS)
    assert (kit.ID.pattern, kit.ID_MAX) == (rooms.ID.pattern, rooms.ID_MAX)


def test_the_zip_is_one_the_dock_reads_without_the_seal_or_the_room_number(kit, tmp_path):
    folder = a_room(tmp_path / "add-the-column")
    task = folder / "task.yaml"
    task.write_text(task.read_text().replace("version: 1\n", "room: 101\nversion: 1\n", 1))
    (folder / "seal.json").write_text("{}")
    (folder / "grader" / "__pycache__").mkdir()
    (folder / "grader" / "__pycache__" / "check.pyc").write_bytes(b"x")
    made = kit.build_zip(folder, tmp_path / "out" / "add-the-column.zip")
    with zipfile.ZipFile(tmp_path / "out" / "add-the-column.zip") as z:
        names = z.namelist()
        solve = z.getinfo("add-the-column/solution/solve.sh")
    assert made["files"] == len(names) and all(n.startswith("add-the-column/") for n in names)
    assert not [n for n in names if "seal.json" in n or "__pycache__" in n]
    assert (solve.external_attr >> 16) & 0o100
    parsed = onefile.parse(onefile.from_zip((tmp_path / "out" / "add-the-column.zip").read_bytes()), "the zip")
    assert parsed["spec"]["id"] == "add-the-column" and "room" not in parsed["spec"]


def test_a_symbolic_link_or_an_oversized_room_is_refused_in_plain_words(kit, tmp_path):
    folder = a_room(tmp_path / "add-the-column")
    (folder / "fixtures" / "big.bin").write_bytes(os.urandom(kit.MAX_BYTES + 1))
    with pytest.raises(kit.KitError, match="unpacks to"):
        kit.build_zip(folder, tmp_path / "a.zip")
    assert not list(tmp_path.glob("a.zip*"))
    (folder / "fixtures" / "big.bin").unlink()
    (folder / "fixtures" / "link").symlink_to("numbers.txt")
    with pytest.raises(kit.KitError, match="symbolic link"):
        kit.build_zip(folder, tmp_path / "a.zip")


def test_the_clis_next_lines_name_the_kits_own_commands(kit):
    assert kit.rewrite("NEXT: hypercube room check parcel-sort --static") == f"NEXT: {kit.SELF} check parcel-sort"
    assert kit.rewrite("(how: hypercube room guide answer)") == f"(how: {kit.SELF} guide answer)"
    assert kit.rewrite("NEXT: it can run now: hypercube campaign start x", "x") == f"NEXT: zip it for the Dock: {kit.SELF} zip x"


def test_only_a_proven_room_is_zipped_and_the_zip_passes_the_docks_paper_gates(kit, cli, capsys, monkeypatch):
    assert kit.main(["new", "parcel-sort", "--template", "answer"]) == 0
    folder = kit.rooms_dir() / "parcel-sort"
    assert folder.is_dir() and not (settings.rooms_dir / "parcel-sort").exists()
    assert kit.main(["zip", "parcel-sort"]) == 1
    assert "NOT ZIPPED: parcel-sort is `draft`" in capsys.readouterr().out
    # a seal for the room as it stands is what `check` writes when the cube proves it
    (folder / "task.yaml").write_text((folder / "task.yaml").read_text().replace("TODO say in one line what the subject must find out", "Find who paid the most."))
    (folder / "seal.json").write_text('{"room": "parcel-sort", "hash": "%s"}' % rooms.current_hash(folder))
    monkeypatch.setattr(kit, "verify_zip", lambda *a: (True, []))   # the example is not yet anyone's own: gate `yours`
    assert kit.main(["zip", "parcel-sort"]) == 0
    out = capsys.readouterr().out
    dest = kit.zips_dir() / "parcel-sort.zip"
    assert f"ZIP READY: {dest}" in out and dest.is_file()
    (folder / "prompt.md").write_text((folder / "prompt.md").read_text() + "\nOne more line.\n")
    assert kit.main(["zip", "parcel-sort"]) == 1
    assert "`seal broken`" in capsys.readouterr().out


def test_a_zip_the_dock_would_refuse_is_not_left_behind(kit, cli, capsys):
    kit.main(["new", "parcel-sort"])
    folder = kit.rooms_dir() / "parcel-sort"
    (folder / "seal.json").write_text('{"room": "parcel-sort", "hash": "%s"}' % rooms.current_hash(folder))
    assert kit.main(["zip", "parcel-sort"]) == 1          # still the template's example: the paper gate `yours` fails
    out = capsys.readouterr().out
    assert "NOT ZIPPED: the Dock would refuse" in out and "yours" in out
    assert not (kit.zips_dir() / "parcel-sort.zip").exists()


def test_a_bad_id_and_a_stock_rooms_id_stop_before_anything_is_made(kit, cli, capsys):
    stock = sorted(p.name for p in Path(settings.tasks_dir).iterdir() if (p / "task.yaml").is_file())[0]
    assert kit.main(["new", "Parcel Sort"]) == 2 and kit.main(["new", stock]) == 2
    out = capsys.readouterr().out
    assert "cannot be a room id" in out and "stock room" in out and not kit.rooms_dir().exists()


def test_skill_md_is_a_hermes_skill_that_names_only_the_kits_commands(kit):
    text = (SKILL_DIR / "SKILL.md").read_text()
    front = yaml.safe_load(text.split("---\n", 2)[1])
    assert front["name"] == SKILL_DIR.name and re.fullmatch(r"[a-z0-9][a-z0-9_-]*", front["name"])
    assert len(front["description"]) <= 60, "Hermes' skill index clips a description at 60 characters"
    assert {"version", "author", "license"} <= set(front) and front["metadata"]["hermes"]["tags"]
    have = set(kit.build_parser()._subparsers._group_actions[0].choices)
    named = set(re.findall(r"`KIT ([a-z]+)", text))
    assert named and named <= have, f"SKILL.md names commands the kit lacks: {sorted(named - have)}"
    assert have <= named | {"templates"}, f"SKILL.md leaves out: {sorted(have - named)}"
    for ref in re.findall(r"`(references/[a-z-]+\.md)`", text):
        assert (SKILL_DIR / ref).is_file(), ref
