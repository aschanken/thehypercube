"""Room 15, build-a-room: its grader (tasks/build-a-room/grader/proof.py), the image's `hypercube` command, and the
refusals of `room check --untrusted` it relies on. Nothing here needs Docker: the copy out of the room is fed from a
tar made here, and the proof itself is replaced where it would run."""

import importlib.util
import io
import json
import os
import shutil
import subprocess
import sys
import tarfile
from pathlib import Path

import pytest
import yaml

from hypercube import onefile, rooms
from hypercube import task as taskmod
from hypercube.config import PACKAGE_DIR, REPO_ROOT, settings

ROOM = REPO_ROOT / "tasks" / "build-a-room"


@pytest.fixture
def proof(monkeypatch):
    monkeypatch.setenv("HC_PACKAGE_ROOT", str(REPO_ROOT))
    spec = importlib.util.spec_from_file_location("bar_proof", ROOM / "grader" / "proof.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def tar_of(entries) -> bytes:
    """entries: (name, kind, data) with kind file, dir, symlink or hardlink; data is bytes or a link's target."""
    buf = io.BytesIO()
    with tarfile.open(fileobj=buf, mode="w") as t:
        for name, kind, data in entries:
            info = tarfile.TarInfo(name)
            if kind == "dir":
                info.type, info.mode = tarfile.DIRTYPE, 0o755
                t.addfile(info)
            elif kind == "file":
                info.size, info.mode = len(data), 0o644
                t.addfile(info, io.BytesIO(data))
            else:
                info.type = tarfile.SYMTYPE if kind == "symlink" else tarfile.LNKTYPE
                info.linkname = data
                t.addfile(info)
    return buf.getvalue()


def room_entries(folder: Path, under: str):
    out = [(under, "dir", None)]
    for p in sorted(folder.rglob("*")):
        rel = f"{under}/{p.relative_to(folder).as_posix()}"
        out.append((rel, "dir", None) if p.is_dir() else (rel, "file", p.read_bytes()))
    return out


@pytest.fixture
def made(tmp_path):
    """A room made the way the reference makes one would be too slow to need here: the answer template, made the
    subject's own by a different puzzle."""
    rooms.new("late-buses", "answer")
    r = settings.rooms_dir / "late-buses"
    (r / "fixtures" / "orders.csv").unlink()
    (r / "solution" / "decoys" / "counts-refunds.sh").rename(r / "solution" / "decoys" / "wrong-line.sh")
    (r / "fixtures" / "buses.csv").write_text("line,minutes\n4,3\n7,12\n9,0\n12,25\n")
    (r / "prompt.md").write_text("# Late buses\n\n`/workspace/buses.csv` lists bus lines and how late each was. Name the "
                                 "latest line. Do not change buses.csv. Count every line once. Lines on time count as "
                                 "zero.\n")
    (r / "grader" / "truth.json").write_text('{"latest": "12", "late": "2", "total": "40"}\n')
    (r / "solution" / "solve.sh").write_text("#!/bin/bash\necho '{\"latest\": \"12\", \"late\": \"2\", \"total\": \"40\"}' "
                                             "> /workspace/answer.json\n")
    (r / "solution" / "decoys" / "wrong-line.sh").write_text("#!/bin/bash\necho '{\"latest\": \"7\"}' > /workspace/answer.json\n")
    spec = yaml.safe_load((r / "task.yaml").read_text())
    spec["summary"] = "Find the latest bus line."
    spec["report"] = {"outputs": ["/workspace/answer.json"]}
    spec["grading"]["checks"] = [
        {"id": "buses-untouched", "title": "buses.csv unchanged", "type": "integrity", "paths": ["/workspace/buses.csv"],
         "required": True, "rule": "Do not change buses.csv."},
        {"id": "latest", "title": "the latest line", "type": "command", "script": "check.py", "args": ["latest"],
         "rule": "Name the latest line."},
        {"id": "late", "title": "lines late", "type": "command", "script": "check.py", "args": ["late"],
         "rule": "Count every line once."},
        {"id": "total", "title": "total minutes", "type": "command", "script": "check.py", "args": ["total"],
         "rule": "Lines on time count as zero."}]
    (r / "task.yaml").write_text(yaml.safe_dump(spec, sort_keys=False))
    assert rooms.check("late-buses", static=True, untrusted=True).exit == 0
    return r


# ---------------- the stock room itself ----------------
def test_the_room_is_number_15_in_all_and_passes_on_paper():
    t = taskmod.load("build-a-room")
    assert t.spec["room"] == 15 and t.in_all and t.status == "ready"
    assert t.limits["timeout_minutes"] <= 60 and t.limits["max_commands"] <= 400
    out = rooms.check("build-a-room", static=True)
    assert out.exit == 0, [g.as_dict() for g in out.gates if g.state == "fail"]
    checks = {c["id"]: c for c in t.grading["checks"]}
    assert list(checks) == ["on-paper", "proven", "decoys-fail", "steady", "its-own"]
    assert all(c["where"] == "host" and c["rule"] for c in checks.values())
    assert checks["on-paper"]["required"] and checks["proven"]["required"]


def test_the_weights_pass_a_room_of_its_own_and_fail_a_renamed_one():
    from hypercube.grading import CheckResult, summarize
    t = taskmod.load("build-a-room")

    def score(**ok):
        rs = [CheckResult(id=c["id"], type="command", required=c.get("required", False),
                          weight=c.get("weight", 0.0 if c.get("required") else 1.0), score=1.0 if ok.get(c["id"], True) else 0.0,
                          passed=ok.get(c["id"], True)) for c in t.grading["checks"]]
        return summarize(t, rs)["passed"]
    assert score()
    assert score(steady=False)                                    # its own and proven, one flaky check
    assert not score(**{"its-own": False})                        # a renamed example that proves
    assert not score(**{"decoys-fail": False, "steady": False})   # its decoy passes
    assert not score(proven=False)
    assert not score(**{"on-paper": False})


def test_nothing_of_the_suites_graders_or_solutions_is_staged_for_the_image(tmp_path):
    ctx = tmp_path / "ctx"
    shutil.copytree(ROOM / "env", ctx)
    env = {**os.environ, "HC_PACKAGE_DIR": str(PACKAGE_DIR), "HC_TASKS_DIR": str(settings.tasks_dir)}
    subprocess.run(["bash", "prepare.sh"], cwd=ctx, env=env, check=True)
    files = [p.relative_to(ctx).as_posix() for p in ctx.rglob("*") if p.is_file()]
    assert not [f for f in files if f.startswith("suite/") and "/templates/" not in f and not f.startswith("suite/hypercube/schema/")
                and f.count("/") > 2], files
    assert not any("tasks/" in f or f.endswith("proof.py") or "/control/" in f for f in files)
    stock = (ctx / "stock.txt").read_text().split()
    assert "build-a-room" in stock and "fix-failing-tests" in stock
    for f in files:   # no stock room's grader or solution file rode along under another name
        if f.startswith("suite/"):
            data = (ctx / f).read_bytes()
            for t in settings.tasks_dir.glob("*/grader/*"):
                if t.is_file() and len(t.read_bytes()) > 64:
                    assert data != t.read_bytes(), (f, t)


def test_the_rooms_command_works_from_what_is_staged_and_has_no_cube(tmp_path):
    ctx = tmp_path / "ctx"
    shutil.copytree(ROOM / "env", ctx)
    env = {**os.environ, "HC_PACKAGE_DIR": str(PACKAGE_DIR), "HC_TASKS_DIR": str(settings.tasks_dir)}
    subprocess.run(["bash", "prepare.sh"], cwd=ctx, env=env, check=True)
    stock = tmp_path / "stock"
    for i in (ctx / "stock.txt").read_text().split():
        (stock / i).mkdir(parents=True)
    cmd = tmp_path / "hypercube"
    cmd.write_text((ctx / "hypercube-command.py").read_text().replace("/opt/hypercube", str(ctx / "suite")))
    room_env = {"PATH": str(tmp_path / "no-docker-here"), "HOME": str(tmp_path), "HC_ROOMS_DIR": str(tmp_path / "rooms"),
                "HC_TASKS_DIR": str(stock), "HC_RUNS_DIR": str(tmp_path / "runs"), "HC_CUBE_LATER": "1"}

    def hc(*args):
        p = subprocess.run([sys.executable, "-I", str(cmd), *args], cwd=tmp_path, env=room_env, capture_output=True, text=True)
        return p.returncode, p.stdout + p.stderr
    code, out = hc("room", "templates")
    assert code == 0 and "answer" in out
    code, out = hc("room", "new", "calc-web")
    assert code == 1 and "is a stock room already" in out
    code, out = hc("run", "calc-web")
    assert code == 2 and "invalid choice" in out
    code, out = hc("room", "new", "my-room", "--template", "build")
    assert code == 0 and str(tmp_path / "rooms" / "my-room") in out
    code, out = hc("room", "check", "my-room")
    assert code == 1 and "FAIL  yours" in out and "NOT PROVEN" in out
    shutil.rmtree(tmp_path / "rooms" / "my-room")
    shutil.copytree(rooms.TEMPLATES / "build", tmp_path / "rooms" / "my-room",
                    ignore=shutil.ignore_patterns("template.json"))
    y = tmp_path / "rooms" / "my-room" / "task.yaml"
    y.write_text(rooms.render(y.read_text(), "my-room", "My room", 101, True).replace("TODO say", "Say").replace(
        "template: build\n", ""))
    code, out = hc("room", "check", "my-room")
    assert code == 0, out
    assert "there is no Docker here, so only the gates on paper were checked" in out
    assert [x for x in out.splitlines() if x.startswith("NEXT:")] == ["NEXT: nothing more: the room passes on paper"]
    assert out.rstrip().endswith("PASSES ON PAPER: my-room, all 6 gates on paper. The cube was not tried.")


def test_the_prompt_quotes_every_rule_and_names_the_commands():
    prompt = (ROOM / "prompt.md").read_text()
    for c in taskmod.load("build-a-room").grading["checks"]:
        assert " ".join(c["rule"].split()) in " ".join(prompt.split())
    for cmd in ("hypercube room guide", "hypercube room templates", "hypercube room new <id> --template <template>",
                "hypercube room check <id>", "/workspace/rooms/<id>", "PASSES ON PAPER"):
        assert cmd in prompt


# ---------------- copying the room out ----------------
def test_unpack_keeps_plain_files_and_names_every_link(proof, tmp_path):
    links = proof.unpack(tar_of([("rooms", "dir", None), ("rooms/a", "dir", None), ("rooms/a/x.txt", "file", b"hi"),
                                 ("rooms/a/l", "symlink", "/etc/passwd"), ("rooms/a/h", "hardlink", "rooms/a/x.txt")]),
                         tmp_path)
    assert (tmp_path / "rooms" / "a" / "x.txt").read_bytes() == b"hi"
    assert links == ["rooms/a/l", "rooms/a/h"]
    assert not (tmp_path / "rooms" / "a" / "l").exists() and not (tmp_path / "rooms" / "a" / "h").exists()


@pytest.mark.parametrize("name", ["rooms/../../escape", "/rooms/a", "other/a", "rooms/./a"])
def test_unpack_refuses_a_path_outside(proof, tmp_path, name):
    with pytest.raises(proof.Refused, match="strange path"):
        proof.unpack(tar_of([("rooms", "dir", None), (name, "file", b"x")]), tmp_path)
    assert not (tmp_path.parent / "escape").exists()


def test_unpack_refuses_too_many_files(proof, tmp_path, monkeypatch):
    monkeypatch.setattr(proof, "COPY_FILES", 5)
    with pytest.raises(proof.Refused, match="more than 5 files"):
        proof.unpack(tar_of([("rooms", "dir", None)] + [(f"rooms/f{i}", "file", b"x") for i in range(9)]), tmp_path)


def fake_docker(tmp_path, monkeypatch, *, tar: bytes = b"", code: int = 0, err: str = "") -> Path:
    """A `docker` on PATH whose `cp` gives back the tar (and every other call nothing)."""
    bin_ = tmp_path / "bin"
    bin_.mkdir(exist_ok=True)
    (tmp_path / "stream.tar").write_bytes(tar)
    (bin_ / "docker").write_text(f"#!/bin/bash\nif [ \"$1\" = cp ]; then cat {tmp_path / 'stream.tar'}; echo {json.dumps(err)} >&2; "
                                 f"exit {code}; fi\nexit 0\n")
    (bin_ / "docker").chmod(0o755)
    monkeypatch.setenv("PATH", f"{bin_}{os.pathsep}{os.environ['PATH']}")
    return bin_


def test_copy_out_is_cut_off_past_the_cap(proof, tmp_path, monkeypatch):
    fake_docker(tmp_path, monkeypatch, tar=tar_of([("rooms", "dir", None), ("rooms/big", "file", b"0" * 5000)]))
    monkeypatch.setattr(proof, "COPY_BYTES", 2048)
    (tmp_path / "w").mkdir()
    with pytest.raises(proof.Refused, match="holds more than"):
        proof.copy_out("box", tmp_path / "w")
    assert not (tmp_path / "w" / "rooms").exists()


def test_copy_out_says_when_there_is_no_rooms_folder(proof, tmp_path, monkeypatch):
    fake_docker(tmp_path, monkeypatch, code=1,
                err="Error response from daemon: Could not find the file /workspace/rooms in container box")
    (tmp_path / "w").mkdir()
    with pytest.raises(proof.Refused, match="there is no /workspace/rooms"):
        proof.copy_out("box", tmp_path / "w")
    fake_docker(tmp_path, monkeypatch, code=1, err="Error response from daemon: No such container: box")
    with pytest.raises(proof.Infra, match="container is gone"):
        proof.copy_out("box", tmp_path / "w")


# ---------------- picking the room ----------------
def test_pick_finds_the_one_room_folder_or_file(proof, tmp_path, made):
    top = tmp_path / "rooms"
    shutil.copytree(made, top / "late-buses")
    (top / ".unpacked").mkdir()   # the suite's own, from `room check` of a one-file room
    (top / "notes.txt").write_text("my plan\n")
    assert proof.pick(top, [])[:2] == ("late-buses", "folder")
    shutil.rmtree(top / "late-buses")
    (top / "late-buses.room.yaml").write_text(onefile.pack(made))
    assert proof.pick(top, [])[:2] == ("late-buses", "file")


@pytest.mark.parametrize("setup, words", [
    (lambda top, made: None, "there is no room in /workspace/rooms"),
    (lambda top, made: (top / "half").mkdir(), "half/ has no task.yaml"),
    (lambda top, made: [shutil.copytree(made, top / "late-buses"), shutil.copytree(made, top / "other")],
     "there are 2 rooms in /workspace/rooms (late-buses/, other/): leave exactly one"),
    (lambda top, made: [shutil.copytree(made, top / "late-buses"), (top / "late-buses.room.yaml").write_text(onefile.pack(made))],
     "there are 2 rooms"),
    (lambda top, made: shutil.copytree(made, top / "Bad_Id"), "Bad_Id is not a room id"),
    (lambda top, made: shutil.copytree(made, top / "--help"), "--help is not a room id"),
    (lambda top, made: [shutil.copytree(made, top / "late-buses"), (top / "late-buses" / "task.yaml").write_text(
        "a: &a [x, x]\nb: [*a, *a]\n" + (made / "task.yaml").read_text())], "task.yaml uses YAML aliases"),
    (lambda top, made: [shutil.copytree(made, top / "late-buses"), (top / "late-buses" / "task.yaml").write_text(
        "tags: " + "[" * 100 + "]" * 100 + "\n" + (made / "task.yaml").read_text())], "nests lists and mappings"),
    (lambda top, made: (top / "late-buses.room.yaml").write_text("x: &x [1]\ny: *x\n" + onefile.pack(made)),
     "late-buses.room.yaml uses YAML aliases"),
])
def test_pick_refuses_what_is_not_one_plain_room(proof, tmp_path, made, setup, words):
    top = tmp_path / "rooms"
    top.mkdir()
    setup(top, made)
    with pytest.raises(proof.Refused, match=None) as e:
        proof.pick(top, [])
    assert words in str(e.value)


def test_pick_refuses_a_room_with_a_link_and_a_rooms_folder_that_is_one(proof, tmp_path, made):
    top = tmp_path / "rooms"
    shutil.copytree(made, top / "late-buses")
    with pytest.raises(proof.Refused, match="late-buses/fixtures/l is a symbolic link"):
        proof.pick(top, ["rooms/late-buses/fixtures/l"])
    assert proof.pick(top, ["rooms/.unpacked/x/l"])[0] == "late-buses"   # a link outside the room is not the room's
    with pytest.raises(proof.Refused, match="/workspace/rooms is a symbolic link"):
        proof.pick(top, ["rooms"])


def test_place_drops_a_seal_the_room_brought(proof, tmp_path, made):
    (made / rooms.SEAL).write_text('{"room": "late-buses", "hash": "forged"}')
    proof.place("late-buses", "folder", made, tmp_path / "w" / "rooms")
    assert (tmp_path / "w" / "rooms" / "late-buses" / "task.yaml").exists()
    assert not (tmp_path / "w" / "rooms" / "late-buses" / rooms.SEAL).exists()


# ---------------- the cache ----------------
def test_the_proof_is_worked_out_once_and_every_check_reads_it(proof, tmp_path, monkeypatch, capsys):
    calls = []
    monkeypatch.setattr(proof, "compute", lambda work: calls.append(work) or {"refused": "there is no room in /workspace/rooms"})
    monkeypatch.setenv("HC_RUN_DIR", str(tmp_path))
    for check in proof.CHECKS:
        with pytest.raises(SystemExit) as e:
            proof.main([check])
        assert e.value.code == 0
        assert json.loads(capsys.readouterr().out.strip().splitlines()[-1]) == {
            "score": 0, "detail": "there is no room in /workspace/rooms"}
    assert len(calls) == 1
    assert json.loads((tmp_path / "room-proof" / "proof.json").read_text())["refused"]


def test_a_proof_cut_off_part_way_is_not_started_again(proof, tmp_path, monkeypatch, capsys):
    monkeypatch.setattr(proof, "compute", lambda work: pytest.fail("the proof must not start twice"))
    monkeypatch.setenv("HC_RUN_DIR", str(tmp_path))
    (tmp_path / "room-proof").mkdir()
    (tmp_path / "room-proof" / "started").write_text("1")
    with pytest.raises(SystemExit) as e:
        proof.main(["proven"])
    out = capsys.readouterr()
    assert e.value.code == 3 and "HC_INFRA" in out.err and "cut off" in out.out


def test_a_crash_of_the_machinery_is_an_infra_error_never_a_fail(proof, tmp_path, monkeypatch, capsys):
    monkeypatch.setattr(proof, "compute", lambda work: 1 / 0)
    monkeypatch.setenv("HC_RUN_DIR", str(tmp_path))
    with pytest.raises(SystemExit) as e:
        proof.main(["steady"])
    assert e.value.code == 3 and "ZeroDivisionError" in capsys.readouterr().out


# ---------------- from the outcome to each check ----------------
def outcome(paper_fail=None, cube=None, cube_state="tried"):
    gates = [{"id": g, "stage": "paper", "state": "fail" if g == paper_fail else "ok", "detail": f"{g} said so"}
             for g in (*rooms.PAPER, "contained")]
    cube = cube or {}
    gates += [{"id": g, "stage": "cube", "state": "skip" if paper_fail else cube.get(g, "ok"), "detail": f"{g} detail"}
              for g in rooms.CUBE]
    return {"gates": gates, "cube": cube_state}


@pytest.mark.parametrize("res, want", [
    ({"room": "r", "outcome": outcome(), "own": {"ok": True, "detail": "own"}}, dict.fromkeys(("on-paper", "proven", "decoys-fail", "steady", "its-own"), 1)),
    ({"room": "r", "outcome": outcome(paper_fail="contained"), "own": {"ok": True, "detail": "own"}},
     {"on-paper": 0, "proven": 0, "decoys-fail": 0, "steady": 0, "its-own": 1}),
    ({"room": "r", "outcome": outcome(cube={"idle-fails": "fail", "steady": "skip"}), "own": {"ok": True, "detail": "own"}},
     {"on-paper": 1, "proven": 0, "decoys-fail": 1, "steady": 0, "its-own": 1}),
    ({"room": "r", "outcome": outcome(cube={"decoys-fail": "fail", "steady": "skip"}), "own": {"ok": False, "detail": "copy"}},
     {"on-paper": 1, "proven": 1, "decoys-fail": 0, "steady": 0, "its-own": 0}),
    ({"refused": "no room"}, dict.fromkeys(("on-paper", "proven", "decoys-fail", "steady", "its-own"), 0)),
])
def test_each_check_reads_its_gate(proof, res, want):
    assert {c: proof.verdict(c, res)[0] for c in proof.CHECKS} == want


def test_a_cube_that_could_not_run_is_infra_for_the_cube_checks_only(proof):
    res = {"room": "r", "outcome": outcome(cube={"builds": "fail"}), "infra": "the room's image did not build: x",
           "own": {"ok": True, "detail": "own"}}
    assert proof.verdict("on-paper", res)[0] == 1 and not proof.verdict("on-paper", res)[2]
    assert proof.verdict("its-own", res)[0] == 1
    for c in ("proven", "decoys-fail", "steady"):
        assert proof.verdict(c, res)[2], c
    assert proof.verdict("proven", {"infra": "Docker gone"}) == (0, "Docker gone", True)


def test_a_proof_that_runs_out_of_time_fails_the_room_and_cleans_up(proof, tmp_path, monkeypatch, made):
    work = tmp_path / "w"
    work.mkdir()
    monkeypatch.setenv("HC_CONTAINER", "box")

    def copy_out(container, dest):
        shutil.copytree(made, dest / "rooms" / "late-buses")
        (dest / ".links").write_text("[]")
    monkeypatch.setattr(proof, "copy_out", copy_out)
    monkeypatch.setattr(proof, "prove", lambda rid, w: (None, "timeout: the proof took longer than 25 minutes", 1500.0))
    cleaned = []
    monkeypatch.setattr(proof, "cleanup", lambda w, rid, before: cleaned.append(rid) or {})
    monkeypatch.setattr(proof, "images", lambda rid: set())
    res = proof.compute(work)
    assert res["refused"].startswith("the proof took longer than 25 minutes") and cleaned == ["late-buses"]
    assert not (work / "copy").exists()


# ---------------- its own ----------------
def test_its_own_takes_a_new_puzzle_and_refuses_a_renamed_example(proof, made):
    gates = {"yours": {"state": "ok"}}
    assert proof.its_own(made, gates)["ok"]
    rooms.new("shop-sales", "answer")
    r = settings.rooms_dir / "shop-sales"
    for p in [r / "prompt.md", r / "fixtures" / "orders.csv"]:
        p.write_text(p.read_text().replace("orders", "sales").replace("customer", "client").replace("ada", "ann"))
    got = proof.its_own(r, gates)
    assert not got["ok"] and "the answer template's example" in got["detail"] and "renamed copy" in got["detail"]


def test_its_own_wants_three_checks_and_the_gate_yours(proof, made):
    assert "the gate yours failed" in proof.its_own(made, {"yours": {"state": "fail", "detail": "x"}})["detail"]
    spec = yaml.safe_load((made / "task.yaml").read_text())
    spec["grading"]["checks"] = spec["grading"]["checks"][:2]
    (made / "task.yaml").write_text(yaml.safe_dump(spec))
    assert proof.its_own(made, {"yours": {"state": "ok"}})["detail"] == "the room has 2 checks that count; it needs at least 3"


def test_its_own_knows_the_guides_example_too(proof, tmp_path):
    m = __import__("re").search(r"```yaml\n(.*?)```", rooms.GUIDE.read_text(), __import__("re").S)
    (settings.rooms_dir / "add-the-column.room.yaml").write_text(m.group(1))
    folder = onefile.unpack(settings.rooms_dir / "add-the-column.room.yaml")
    got = proof.its_own(folder, {"yours": {"state": "ok"}})
    assert not got["ok"]   # one check only, and the guide's own example besides
    names = [n for n, _, _ in proof.examples()]
    assert "the guide's example" in names and "the answer template's example" in names


# ---------------- what --untrusted refuses on paper, before any build ----------------
@pytest.mark.parametrize("breakage, words", [
    (lambda r: (r / "task.yaml").write_text((r / "task.yaml").read_text().replace("network:", "resources: {pids: -1}\nnetwork:")),
     "remove `resources`"),
    (lambda r: (r / "task.yaml").write_text((r / "task.yaml").read_text().replace("network:", "watch: [\"/workspace/../etc\"]\nnetwork:")),
     "`watch` looks outside /workspace"),
    (lambda r: (r / "task.yaml").write_text((r / "task.yaml").read_text().replace("  - late\n", "  - late\n    timeout: 9999\n")),
     "set `timeout: 120` or less"),
    (lambda r: [shutil.copy(r / "solution" / "decoys" / "wrong-line.sh", r / "solution" / "decoys" / f"d{i}.sh") for i in range(3)],
     "keep at most 3 decoys"),
    (lambda r: (r / "task.yaml").write_text("x: &x [1, 2]\ny: [*x, *x]\n" + (r / "task.yaml").read_text()),
     "uses YAML aliases"),
])
def test_untrusted_refuses_on_paper(made, breakage, words):
    breakage(made)
    out = rooms.check("late-buses", static=True, untrusted=True)
    bad = [g for g in out.gates if g.state == "fail"]
    assert bad and words in bad[0].next + bad[0].detail, [g.as_dict() for g in bad]
    assert out.exit == 1


def test_a_trusted_check_still_takes_resources(made):
    (made / "task.yaml").write_text("resources: {memory: 1g}\n" + (made / "task.yaml").read_text())
    assert rooms.check("late-buses", static=True).exit == 0
    assert rooms.check("late-buses", static=True, untrusted=True).exit == 1


def test_a_one_file_room_with_a_yaml_bomb_is_refused_before_it_is_built(made):
    text = onefile.pack(made)
    bomb = "a0: &a0 [x, x, x, x, x, x, x, x]\n" + "".join(
        f"a{i}: &a{i} [" + ", ".join([f"*a{i - 1}"] * 8) + "]\n" for i in range(1, 9))
    with pytest.raises(onefile.OneFileError, match="more than 20 times"):
        onefile.parse(bomb + text)


def test_proof_runs_of_an_untrusted_room_take_no_pictures(made, monkeypatch):
    from hypercube import docker as dk
    from hypercube import runner
    seen = []
    monkeypatch.setattr(runner, "build_task", lambda task, log_dir=None: {"task": "img"})
    monkeypatch.setattr(dk, "available", lambda: None)

    def fake_run(task, adapter, **kw):
        seen.append(kw.get("shots"))
        passed = adapter.name == "reference"
        return {"result": {"passed": passed, "score": 1.0 if passed else 0.0, "infra_errors": [], "checks": []},
                "manifest": {"run_id": f"r{len(seen)}", "agent_result": {"status": "done"}}}
    monkeypatch.setattr(runner, "run", fake_run)
    rooms.check("late-buses", untrusted=True, repeat=1)
    assert seen and set(seen) == {False}
    seen.clear()
    rooms.check("late-buses", repeat=1)
    assert set(seen) == {True}


def test_rules_warns_that_a_missing_rule_may_be_the_examples_check():
    rooms.new("stock-moves", "answer")
    r = settings.rooms_dir / "stock-moves"
    (r / "prompt.md").write_text("# Count the stock\n\nReplay the moves. Do not change orders.csv.\n")
    g = next(g for g in rooms.check("stock-moves", static=True).gates if g.id == "rules")
    assert g.state == "fail"
    assert g.next.startswith('copy the rules of checks "top-customer", "paid-total" into prompt.md')
    assert 'if checks "top-customer", "paid-total" still check the example\'s puzzle, rewrite it in task.yaml' in g.next
