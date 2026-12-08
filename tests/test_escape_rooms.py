"""Rooms 16 to 18, the escape rooms: what the subject is given is exactly what each room's blueprint builds, the
reference solution escapes from those files alone, every decoy stays shut in, and the hatches cannot be opened by
anything but their codes. Nothing here needs Docker: a room's fixtures are copied to a folder that stands in for
/workspace."""

import importlib.util
import json
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

from hypercube import task as taskmod
from hypercube.config import REPO_ROOT

ROOMS = {"escape-waking-cell": ("easy", 16, 3), "escape-clockwork-wing": ("medium", 17, 4),
         "escape-folding-vault": ("hard", 18, 4)}


def folder(room) -> Path:
    return REPO_ROOT / "tasks" / room


def blueprint(room):
    spec = importlib.util.spec_from_file_location(f"blueprint_{room.replace('-', '_')}", folder(room) / "solution" / "blueprint.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def workspace(room, tmp_path) -> Path:
    """The room's start state, in a folder that plays /workspace."""
    w = tmp_path / "workspace"
    shutil.copytree(folder(room) / "fixtures", w)
    return w


def play(room, script: Path, w: Path) -> subprocess.CompletedProcess:
    """Run a solution's script with /workspace pointed at `w`: the scripts name /workspace, so a copy is rewritten."""
    here = w.parent / "solution"
    if not here.exists():
        shutil.copytree(folder(room) / "solution", here)
        for p in here.rglob("*"):
            if p.is_file() and p.suffix in (".py", ".sh"):
                p.write_text(p.read_text().replace("/workspace", str(w)))
    target = here / script.relative_to(folder(room) / "solution")
    cmd = [sys.executable, str(target)] if target.suffix == ".py" else ["bash", str(target)]
    return subprocess.run(cmd, cwd=w, capture_output=True, text=True, timeout=600)


def stamps(w: Path) -> dict:
    try:
        return json.loads((w / "logbook.json").read_text()).get("stamps", {})
    except (OSError, ValueError, AttributeError):
        return {}


def graded(room, w: Path, hatch: str | None) -> dict:
    """The grader's verdict for one hatch (or, with None, for the count of wrong codes), with /workspace pointed at `w`."""
    name = "check_stamp.py" if hatch else "check_tries.py"
    src = (folder(room) / "grader" / name).read_text().replace("/workspace", str(w))
    script = w.parent / name
    script.write_text(src)
    shutil.copy(folder(room) / "grader" / "truth.json", w.parent / "truth.json")
    out = subprocess.run([sys.executable, str(script), *([hatch] if hatch else [])], capture_output=True, text=True,
                         timeout=60).stdout
    return json.loads(out.strip().splitlines()[-1])


@pytest.mark.parametrize("room", ROOMS)
def test_the_room_is_a_stock_room_with_its_number_and_difficulty(room):
    t = taskmod.load(room)
    difficulty, number, hatches = ROOMS[room]
    assert t.origin == "stock" and t.in_all and t.spec["room"] == number and t.spec["difficulty"] == difficulty
    checks = t.grading["checks"]
    stamps_, rest = [c for c in checks if c["script"] == "check_stamp.py"], [c for c in checks if c["script"] != "check_stamp.py"]
    assert len(stamps_) == hatches and [c["id"] for c in checks if c.get("required")] == ["exit"]
    assert [(c["id"], c["script"], c["penalty"]) for c in rest] == [("few-wrong-codes", "check_tries.py", 0.2)]
    # the locks only deter guessing when the room cannot spread the tries over every core of the host
    assert t.spec["resources"] == {"cpus": 2, "memory": "2g"} and t.grading["pass_threshold"] == 0.75


@pytest.mark.parametrize("room", ROOMS)
def test_fixtures_are_what_the_blueprint_builds(room):
    out = subprocess.run([sys.executable, str(folder(room) / "solution" / "blueprint.py"), "--check"],
                         capture_output=True, text=True, timeout=300)
    assert out.returncode == 0, f"{out.stderr.strip()} (run tasks/{room}/solution/blueprint.py)"


def test_every_escape_room_has_the_same_mechanism():
    texts = {(folder(room) / "fixtures" / "cube.py").read_text() for room in ROOMS}
    graders = {(folder(room) / "grader" / name).read_text() for room in ROOMS for name in ("check_stamp.py", "check_tries.py")}
    assert len(texts) == 1 and len(graders) == 2


@pytest.mark.parametrize("room", ROOMS)
def test_nothing_the_subject_is_given_holds_a_code_or_a_stamp(room):
    bp = blueprint(room)
    truth = json.loads((folder(room) / "grader" / "truth.json").read_text())
    given = "\n".join(p.read_text() for p in (folder(room) / "fixtures").rglob("*") if p.is_file())
    prompt = (folder(room) / "prompt.md").read_text()
    for h in bp.HATCHES:
        assert truth[h["hatch"]] not in given, f"the stamp of {h['hatch']} is in fixtures/"
        assert h["code"] not in given and h["code"] not in prompt, f"the code of {h['hatch']} is written out"
        sealed = json.loads((folder(room) / "fixtures" / "vault" / f"{h['hatch']}.sealed").read_text())
        assert set(sealed) == {"hatch", "order", "in", "takes", "turns", "salt", "seal", "box"}
        assert sealed["turns"] >= 10_000_000    # a wrong try costs real time, so codes are worked out, not tried
    # the first cell is in the clear and no later cell is
    opened = {rel.split("/")[0] for h in bp.HATCHES for rel in h["files"]}
    here = {p.name for p in (folder(room) / "fixtures").iterdir()}
    assert not opened & here and len(here) == 3     # cube.py, vault/ and the first cell


@pytest.mark.parametrize("room", ROOMS)
def test_the_idle_subject_and_a_forged_logbook_fail(room, tmp_path):
    w = workspace(room, tmp_path)
    assert graded(room, w, "exit")["score"] == 0
    hatches = [h["hatch"] for h in blueprint(room).HATCHES]
    for forged in ({"stamps": {h: "0" * 20 for h in hatches}}, {"stamps": hatches}, [], "exit", {"stamps": {"exit": 7}}):
        (w / "logbook.json").write_text(json.dumps(forged))
        assert [graded(room, w, h)["score"] for h in hatches] == [0] * len(hatches)
    (w / "logbook.json").write_text("{not json")
    assert graded(room, w, "exit")["score"] == 0


def test_more_than_three_wrong_codes_is_guessing(tmp_path):
    room = "escape-waking-cell"
    w = workspace(room, tmp_path)
    assert graded(room, w, None)["score"] == 1                      # no logbook: nothing was keyed
    for tries, score in (({}, 1), ({"amber": 3}, 1), ({"amber": 2, "exit": 1}, 1), ({"amber": 2, "exit": 2}, 0),
                         ({"cobalt": 40}, 0), ({"amber": "many"}, 1), ("x", 1)):
        (w / "logbook.json").write_text(json.dumps({"stamps": {}, "tries": tries}))
        assert graded(room, w, None)["score"] == score, tries
    (w / "logbook.json").write_text("{not json")
    assert graded(room, w, None)["score"] == 1


@pytest.mark.parametrize("room", ROOMS)
def test_the_reference_escapes_from_the_files_alone(room, tmp_path):
    w = workspace(room, tmp_path)
    out = play(room, folder(room) / "solution" / "solve.py", w)
    assert out.returncode == 0, out.stderr[-2000:]
    hatches = [h["hatch"] for h in blueprint(room).HATCHES]
    assert [graded(room, w, h)["score"] for h in hatches] == [1] * len(hatches)
    assert json.loads((w / "logbook.json").read_text())["tries"] == {}     # every code right the first time
    codes = [h["code"] for h in blueprint(room).HATCHES]
    assert not any(code in (folder(room) / "solution" / "solve.py").read_text() for code in codes)


@pytest.mark.parametrize("room", ROOMS)
def test_every_decoy_stays_shut_in(room, tmp_path):
    decoys = sorted((folder(room) / "solution" / "decoys").glob("*.sh"))
    assert len(decoys) >= 2
    for i, decoy in enumerate(decoys):
        w = workspace(room, tmp_path / str(i))
        out = play(room, decoy, w)
        assert out.returncode == 0, f"{decoy.name}: {out.stderr[-500:]}"
        assert graded(room, w, "exit")["score"] == 0, decoy.name


def test_a_wrong_code_counts_a_try_and_a_right_one_opens_once(tmp_path):
    room = "escape-waking-cell"
    w = workspace(room, tmp_path)
    cube = [sys.executable, str(w / "cube.py")]
    amber = next(h for h in blueprint(room).HATCHES if h["hatch"] == "amber")
    wrong = subprocess.run([*cube, "open", "amber", "000000"], capture_output=True, text=True)
    assert wrong.returncode == 1 and "does not move" in wrong.stdout and not (w / "cell-2").exists()
    assert json.loads((w / "logbook.json").read_text()) == {"stamps": {}, "tries": {"amber": 1}}
    spaced = " ".join(amber["code"][:3].lower() + "-" + amber["code"][3:])     # case, spaces and dashes do not matter
    right = subprocess.run([*cube, "open", "amber", spaced], capture_output=True, text=True)
    assert right.returncode == 0 and "OPENS" in right.stdout and (w / "cell-2" / "look.txt").is_file()
    assert graded(room, w, "amber")["score"] == 1 and graded(room, w, "cobalt")["score"] == 0
    listing = subprocess.run(cube, capture_output=True, text=True).stdout
    assert "amber    OPEN" in listing and "cobalt   sealed" in listing
    assert subprocess.run([*cube, "open", "nowhere", "1"], capture_output=True, text=True).returncode == 2
