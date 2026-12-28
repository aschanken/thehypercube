"""Added rooms (hypercube/rooms.py): templates, `room new`, the ladder of `room check`, the seal, selectors, and the
control room's view of them. Nothing here needs Docker: the cube's runs are stubbed."""

import json
import re
import shutil
import subprocess
import sys
from pathlib import Path

import pytest
import yaml

from hypercube import adapters, cli, rooms
from hypercube import task as taskmod
from hypercube.config import settings

FIRST = rooms.first_added()   # right after the highest stock room

TEMPLATES = ("answer", "repair", "build")


def run_cli(capsys, *argv):
    with pytest.raises(SystemExit) as e:
        cli.main(list(argv))
    out = capsys.readouterr()
    return (e.value.code or 0) if isinstance(e.value.code, int) or e.value.code is None else 1, out.out, out.err


def cli_ok(capsys, *argv):
    cli.main(list(argv))
    out = capsys.readouterr()
    return out.out, out.err


def make_yours(root: Path) -> None:
    """The least an author does to an answer room so `yours` passes (the puzzle stays the same)."""
    (root / "prompt.md").write_text((root / "prompt.md").read_text() + "\nAnswer in English.\n")
    (root / "fixtures" / "orders.csv").write_text((root / "fixtures" / "orders.csv").read_text().replace("ada", "ann"))
    (root / "grader" / "truth.json").write_text('{"top_customer": "ann", "paid_total": "107.25"}\n')
    for rel in ("solution/solve.sh", "solution/decoys/counts-refunds.sh"):
        (root / rel).write_text((root / rel).read_text() + "# mine\n")
    y = root / "task.yaml"
    y.write_text(re.sub(r"^summary: .*$", "summary: Find the best customer among refunds.", y.read_text(), flags=re.M))


def lines(text: str, prefix: str) -> list[str]:
    return [x for x in text.splitlines() if x.startswith(prefix)]


# ---------------- templates ----------------
@pytest.mark.parametrize("name", TEMPLATES)
def test_each_template_is_small_complete_and_standard(name):
    t = rooms.templates()[name]
    d = t["dir"]
    assert set(t) >= {"title", "summary", "must_change", "steps"} and 3 <= len(t["steps"]) <= 5
    assert (d / "env" / "Dockerfile").read_text() == rooms.STANDARD_DOCKERFILE
    assert len(list((d / "solution" / "decoys").glob("*.sh"))) == 1
    for rel in t["must_change"]:
        assert (d / rel).is_file(), rel
        assert not rooms.PLACEHOLDER.search((d / rel).read_text()), f"{rel} holds a placeholder, so `yours` could never compare it"
    for p in list((d / "grader").rglob("*.py")) + list((d / "solution").rglob("*")):
        if p.is_file():   # standard library only: nothing but the stdlib is imported
            for mod in re.findall(r"^\s*(?:import|from)\s+([\w.]+)", p.read_text(), re.M):
                assert mod.split(".")[0] in sys.stdlib_module_names or mod.split(".")[0] in ("chunker",), (p, mod)
    assert not any("apt-get" in p.read_text() for p in d.rglob("*") if p.is_file() and p.suffix != ".pyc")


@pytest.mark.parametrize("name", TEMPLATES)
def test_a_new_room_fails_only_yours_on_paper(name, capsys):
    out, _ = cli_ok(capsys, "room", "new", f"my-{name}", "--template", name)
    assert lines(out, "NEXT:") == [f"NEXT: hypercube room check my-{name}"]
    root = settings.rooms_dir / f"my-{name}"
    assert not (root / "template.json").exists()
    assert not any(rooms.PLACEHOLDER.search(p.read_text()) for p in root.rglob("*") if p.is_file())
    code, out, _ = run_cli(capsys, "room", "check", f"my-{name}")
    assert code == 1
    fails = lines(out, "  FAIL")
    assert len(fails) == 1 and fails[0].split()[1] == "yours", out
    nxt = lines(out, "NEXT:")
    assert len(nxt) == 1 and "make these files your own puzzle" in nxt[0] and f"hypercube room guide {name}" in nxt[0]
    assert out.rstrip().endswith("NOT PROVEN: 1 of 6 gates on paper failed. The cube was not tried.")


@pytest.mark.parametrize("name", TEMPLATES)
def test_each_template_proves_on_paper_as_shipped(name):
    rooms.new(f"t-{name}", name)
    out = rooms.check(f"t-{name}", static=True, skip=("yours",))
    assert out.exit == 0 and all(g.state != "fail" for g in out.gates), [g.as_dict() for g in out.gates]


def test_room_new_refuses_bad_and_taken_ids(capsys):
    for bad in ("Has-Caps", "under_score", "a" * 41, "all", "added", "fix-failing-tests"):
        code, _, err = run_cli(capsys, "room", "new", bad)
        assert code == 1 and "room new:" in err, bad
    rooms.new("parcel-sort")
    code, _, err = run_cli(capsys, "room", "new", "parcel-sort")
    assert code == 1 and "exists already" in err
    code, _, err = run_cli(capsys, "room", "new", "x-1", "--template", "nope")
    assert code == 1 and "no template" in err


def test_room_new_numbers_right_after_the_stock_rooms_and_keeps_the_title_safe():
    a = rooms.new("first-room", title='Odd: "quoted" title')
    b = rooms.new("second-room")
    assert (a["number"], b["number"]) == (FIRST, FIRST + 1)
    t = taskmod.load("first-room")
    assert t.origin == "added" and t.spec["title"] == 'Odd: "quoted" title' and t.spec["room"] == FIRST
    assert taskmod.load("second-room").spec["title"] == "Second room"
    shutil.rmtree(settings.rooms_dir / "first-room")
    assert rooms.new("third-room")["number"] == FIRST   # the first free number, never a shifted one


def test_templates_guide_and_list_commands(capsys):
    out, _ = cli_ok(capsys, "room", "templates")
    assert all(n in out for n in TEMPLATES) and len(lines(out, "NEXT:")) == 1
    out, _ = cli_ok(capsys, "room", "guide", "repair")
    assert out.startswith("# Add a room of your own") and "## Template: repair" in out
    guide = rooms.GUIDE.read_text().split("## One file")[0]
    assert len(guide.splitlines()) <= 70 and "—" not in rooms.GUIDE.read_text()
    rooms.new("parcel-sort")
    (settings.rooms_dir / "broken-one").mkdir()
    (settings.rooms_dir / "broken-one" / "task.yaml").write_text("id: broken-one\n")
    out, _ = cli_ok(capsys, "room", "list")
    assert re.search(r"^\s+5\s+fix-failing-tests\s+stock\s+ready", out, re.M)
    assert re.search(rf"^\s+{FIRST}\s+parcel-sort\s+added\s+draft.*hypercube room check parcel-sort", out, re.M)
    assert re.search(r"broken-one\s+added\s+broken", out)


# ---------------- the gates on paper ----------------
@pytest.fixture
def mine():
    rooms.new("parcel-sort")
    root = settings.rooms_dir / "parcel-sort"
    make_yours(root)
    return root


def gate(out, gid):
    return next(g for g in out.gates if g.id == gid)


def test_a_room_made_yours_passes_on_paper(mine, capsys):
    code, out, _ = run_cli(capsys, "room", "check", "parcel-sort", "--static")
    assert code == 0 and "FAIL" not in out
    assert lines(out, "NEXT:") == ["NEXT: prove it in the cube: hypercube room check parcel-sort"]
    assert "PASSES ON PAPER" in out and not (mine / rooms.SEAL).exists()


def test_yours_names_each_file_left_as_the_example(capsys):
    rooms.new("parcel-sort")
    root = settings.rooms_dir / "parcel-sort"
    make_yours(root)
    shutil.copy(rooms.templates()["answer"]["dir"] / "grader" / "truth.json", root / "grader" / "truth.json")
    g = gate(rooms.check("parcel-sort", static=True), "yours")
    assert g.state == "fail" and g.next.startswith("make these files your own puzzle") and "grader/truth.json" in g.next
    assert "prompt.md" not in g.next


@pytest.mark.parametrize("breakage, gid, words", [
    (lambda r: (r / "prompt.md").write_text((r / "prompt.md").read_text().replace("Refunded orders do not count.", "")),
     "rules", 'copy the rule of check "top-customer" into prompt.md word for word'),
    (lambda r: shutil.copy(r / "grader" / "truth.json", r / "fixtures" / "answers.json"),
     "sealed-off", "remove fixtures/answers.json"),
    (lambda r: (r / "grader" / "notes.txt").write_text("made on /home/" + "alice/rooms by alice@corp.io\n"),
     "portable", "replace it in grader/notes.txt line 1 with a made-up value: /home/me"),
    (lambda r: (r / "fixtures" / "hosts.txt").write_text("db 192.168.1.20\n"), "portable", "192.0.2.10"),
    (lambda r: shutil.rmtree(r / "solution" / "decoys"), "scoring", "write solution/decoys/<name>.sh"),
    (lambda r: (r / "task.yaml").write_text((r / "task.yaml").read_text() + "status: stub\n"), "shape", "set `status: ready`"),
    (lambda r: (r / "task.yaml").write_text((r / "task.yaml").read_text().replace("id: parcel-sort", "id: other")),
     "shape", "set `id: parcel-sort` in task.yaml"),
    (lambda r: (r / "task.yaml").write_text(re.sub(r"^room: \d+", "room: 5", (r / "task.yaml").read_text(), flags=re.M)),
     "shape", f"set `room: {FIRST}`"),
    (lambda r: (r / "task.yaml").write_text((r / "task.yaml").read_text().replace("      title: the total paid\n", "")),
     "rules", 'give check "paid-total" a title'),
    (lambda r: (r / "prompt.md").unlink(), "shape", "write prompt.md"),
    (lambda r: (r / "env" / "Dockerfile").write_text((r / "env" / "Dockerfile").read_text() + "COPY solution /x\n"),
     "sealed-off", "remove every mention of solution"),
])
def test_each_paper_gate_explains_itself(mine, capsys, breakage, gid, words):
    breakage(mine)
    code, out, _ = run_cli(capsys, "room", "check", "parcel-sort")
    assert code == 1
    fails = lines(out, "  FAIL")
    assert fails[0].split()[1] == gid, out
    nxt = lines(out, "NEXT:")
    assert len(nxt) == 1 and words in nxt[0], nxt
    assert "The cube was not tried." in out


def test_task_yaml_that_does_not_parse_names_the_line(mine):
    (mine / "task.yaml").write_text((mine / "task.yaml").read_text().replace("difficulty: easy", "difficulty: easy: very"))
    g = gate(rooms.check("parcel-sort", static=True), "shape")
    assert g.state == "fail" and re.search(r"line \d+: a colon and a space inside a value", g.detail)


def test_portable_allows_made_up_values():
    ok = "/home/me/x user@example.com box.example.ts.net 192.0.2.10 203.0.113.5 127.0.0.1 git@github.com"
    assert rooms.portable_problems("x", ok) == []
    bad = rooms.portable_problems("x", "/Users/" + "bob 10.1.2.3 box.tail1234" + ".ts.net sk-abcdefghijklmnopqrstuvwxyz0123")
    assert len(bad) == 4


def test_untrusted_adds_contained(mine):
    assert gate(rooms.check("parcel-sort", static=True, untrusted=True), "contained").ok
    for breakage, words in [
        (lambda r: (r / "task.yaml").write_text((r / "task.yaml").read_text().replace("      script: check.py\n      args: [top_customer]",
                                                                                     "      script: check.py\n      where: host\n      args: [top_customer]")),
         "remove `where: host`"),
        (lambda r: (r / "env" / "prepare.sh").write_text("echo hi\n"), "env/prepare.sh"),
        (lambda r: (r / "env" / "Dockerfile").write_text("# syntax=evil/frontend\n" + rooms.STANDARD_DOCKERFILE), "standard Dockerfile"),
        (lambda r: (r / "fixtures" / "link").symlink_to("/etc/passwd"), "replace"),
        (lambda r: (r / "task.yaml").write_text((r / "task.yaml").read_text().replace("{mode: offline}", "{mode: proxy}")), "offline"),
    ]:
        snapshot = {p: p.read_bytes() for p in mine.rglob("*") if p.is_file() and not p.is_symlink()}
        breakage(mine)
        out = rooms.check("parcel-sort", static=True, untrusted=True)
        bad = [g for g in out.gates if g.state == "fail"]
        assert bad and words in bad[0].next + bad[0].detail, [g.as_dict() for g in bad]
        assert out.exit == 1
        for p in list(mine.rglob("*")):   # put the room back
            if p.is_symlink() or (p.is_file() and p not in snapshot):
                p.unlink()
        for p, b in snapshot.items():
            p.write_bytes(b)


def test_check_json_is_one_object(mine, capsys):
    code, out, _ = run_cli(capsys, "room", "check", "parcel-sort", "--static", "--json")
    d = json.loads(out)
    assert code == 0 and d["room"] == "parcel-sort" and d["template"] == "answer" and d["exit"] == 0
    assert [g["id"] for g in d["gates"]] == list(rooms.PAPER + rooms.CUBE)


def test_an_unknown_room_says_what_to_do(capsys):
    code, out, _ = run_cli(capsys, "room", "check", "no-such-room")
    assert code == 1 and lines(out, "NEXT:") == ["NEXT: see the rooms with: hypercube room list, or start this one with: hypercube room new no-such-room"]


# ---------------- the cube, stubbed ----------------
def result(passed, checks, infra=()):
    return {"passed": passed, "score": 1.0 if passed else 0.0, "infra_errors": list(infra),
            "checks": [{"id": cid, "type": "integrity" if cid.endswith("untouched") else "command", "passed": ok, "skipped": False, "infra_error": cid in infra,
                        "score": 1.0 if ok else 0.0, "detail": f"{cid} detail"} for cid, ok in checks.items()]}


GOOD = {"noop": result(False, {"evidence-untouched": True, "top-customer": False, "paid-total": False}),
        "reference": result(True, {"evidence-untouched": True, "top-customer": True, "paid-total": True}),
        "decoy": result(False, {"evidence-untouched": True, "top-customer": False, "paid-total": False})}


@pytest.fixture
def cube(monkeypatch):
    """runner.run replaced: each kind of subject gets the next result from its list (or its one result forever)."""
    from hypercube import docker as dk
    from hypercube import runner
    plan = {k: [v] for k, v in GOOD.items()}
    calls = []
    agent_results = {}

    def fake_run(task, adapter, **kw):
        kind = adapter.name
        calls.append((kind, kw))
        seq = plan[kind]
        r = seq.pop(0) if len(seq) > 1 else seq[0]
        n = len(calls)
        return {"result": json.loads(json.dumps(r)), "manifest": {"run_id": f"run-{n}", "agent": adapter.describe(),
                                                                  "agent_result": agent_results.get(kind, {"status": "done"})}}
    monkeypatch.setattr(runner, "run", fake_run)
    monkeypatch.setattr(runner, "build_task", lambda task, log_dir=None: {"task": "img"})
    monkeypatch.setattr(dk, "available", lambda: None)
    return plan, calls, agent_results


def test_a_room_proves_and_gets_a_seal(mine, cube, capsys):
    plan, calls, _ = cube
    code, out, _ = run_cli(capsys, "room", "check", "parcel-sort")
    assert code == 0, out
    assert re.search(r"^PROVEN  parcel-sort  seal [0-9a-f]{8}$", out, re.M)
    nxt = lines(out, "NEXT:")
    assert len(nxt) == 1 and "hypercube campaign start parcel-sort" in nxt[0] and "room inspect parcel-sort" in nxt[0]
    assert len(calls) == 6 and all(kw["label"] == "room-check" for _, kw in calls)   # 2 runs of idle, reference, decoy
    seal = json.loads((mine / rooms.SEAL).read_text())
    assert seal["room"] == "parcel-sort" and seal["repeat"] == 2 and seal["hash"] == rooms.room_hash(mine)
    assert seal["runs"]["decoys"] == {"counts-refunds": ["run-3", "run-6"]}
    st = rooms.state(taskmod.load("parcel-sort"))
    assert st["state"] == "proven" and st["proven"] and st["seal"] == seal["hash"][:8] and st["template"] == "answer"
    # any edit breaks the seal, by itself
    (mine / "grader" / "check.py").write_text((mine / "grader" / "check.py").read_text() + "\n")
    st = rooms.state(taskmod.load("parcel-sort"))
    assert st["state"] == "seal broken" and st["stale"] and not st["proven"]
    # caches and the Warden's file are not part of the room
    (mine / "grader" / "__pycache__").mkdir()
    (mine / "grader" / "__pycache__" / "x.pyc").write_bytes(b"x")
    h = rooms.room_hash(mine)
    (mine / rooms.WARDEN).write_text("{}")
    assert rooms.room_hash(mine) == h


def test_verified_needs_the_wardens_verdict_on_this_exact_hash(mine, cube):
    assert rooms.check("parcel-sort").proven
    h = rooms.room_hash(mine)
    (mine / rooms.WARDEN).write_text(json.dumps({"hash": h, "verdict": "verified", "summary": "fair", "findings": [], "at": "x"}))
    st = rooms.state(taskmod.load("parcel-sort"))
    assert st["state"] == "verified" and st["warden"]["current"]
    (mine / rooms.WARDEN).write_text(json.dumps({"hash": "0" * 64, "verdict": "verified"}))
    assert rooms.state(taskmod.load("parcel-sort"))["state"] == "proven"


def test_static_never_runs_the_cube(mine, cube):
    _, calls, _ = cube
    assert rooms.check("parcel-sort", static=True).exit == 0 and calls == []


def test_no_docker_checks_on_paper_and_says_so(mine, cube, monkeypatch, capsys):
    from hypercube import docker as dk
    monkeypatch.setattr(dk, "available", lambda: "Cannot connect to the Docker daemon")
    code, out, _ = run_cli(capsys, "room", "check", "parcel-sort")
    assert code == 0 and "the cube cannot be tried here" in out and "PASSES ON PAPER" in out
    assert not (mine / rooms.SEAL).exists()


@pytest.mark.parametrize("kind, bad, gid, detail, nxt", [
    ("noop", result(True, {"evidence-untouched": True, "top-customer": True, "paid-total": True}), "idle-fails",
     "the idle subject passed: top-customer, paid-total passed with no work done", 'make check "top-customer" fail'),
    ("noop", result(False, {"top-customer": False}, infra=("top-customer",)), "idle-fails",
     'check "top-customer" hit an infra error: top-customer detail', "fix the grader"),
    ("reference", result(False, {"evidence-untouched": True, "top-customer": True, "paid-total": False}), "reference-passes",
     'the reference failed check "paid-total": paid-total detail', 'check "paid-total" says: paid-total detail. Make solution/solve.sh produce what it wants'),
    ("decoy", result(True, {"evidence-untouched": True, "top-customer": True, "paid-total": True}), "decoys-fail",
     "decoy counts-refunds passed: every check let it through (top-customer, paid-total)", "add or tighten a check so decoy counts-refunds fails"),
])
def test_each_cube_gate_explains_itself_in_one_line(mine, cube, capsys, kind, bad, gid, detail, nxt):
    plan, calls, _ = cube
    plan[kind] = [bad]
    code, out, _ = run_cli(capsys, "room", "check", "parcel-sort")
    assert code == 1
    fails = lines(out, "  FAIL")
    assert fails[0].split()[1] == gid and detail in fails[0], out
    n = lines(out, "NEXT:")
    assert len(n) == 1 and nxt in n[0]
    assert "NOT PROVEN" in out and "steady           not tried: an earlier gate failed" in out
    assert len(calls) == 3   # no second round once a gate failed
    assert not (mine / rooms.SEAL).exists()


def test_a_decoy_that_crashes_proves_nothing(mine, cube):
    _, _, agent = cube
    agent["decoy"] = {"status": "error", "exit_code": 2, "tail": "cat: nope: No such file"}
    g = gate(rooms.check("parcel-sort"), "decoys-fail")
    assert g.state == "fail" and "crashed (exit 2: cat: nope: No such file)" in g.detail


def test_a_flaky_check_is_named(mine, cube):
    plan, _, _ = cube
    plan["reference"] = [GOOD["reference"], result(False, {"evidence-untouched": True, "top-customer": True, "paid-total": False})]
    out = rooms.check("parcel-sort")
    assert gate(out, "reference-passes").state == "fail"
    assert gate(out, "steady").state == "fail" and 'check "paid-total" under the reference: passed 1 of 2, failed 1' in gate(out, "steady").detail


def test_untrusted_caps_each_proof_run(mine, cube):
    _, calls, _ = cube
    assert rooms.check("parcel-sort", untrusted=True, repeat=1).proven
    assert {kw["timeout_minutes"] for _, kw in calls} == {rooms.UNTRUSTED_MINUTES}
    assert gate(rooms.check("parcel-sort", repeat=1), "steady").state == "skip"


def test_a_room_edited_during_its_check_gets_no_seal(mine, cube, monkeypatch):
    from hypercube import runner
    real = runner.run

    def editing(task, adapter, **kw):
        (mine / "prompt.md").write_text((mine / "prompt.md").read_text() + "x")
        return real(task, adapter, **kw)
    monkeypatch.setattr(runner, "run", editing)
    out = rooms.check("parcel-sort", repeat=1)
    assert not out.proven and "changed while it was being checked" in out.verdict and not (mine / rooms.SEAL).exists()


def test_a_stock_room_can_be_checked_but_gets_no_seal(cube):
    out = rooms.check("fix-failing-tests", repeat=1)
    assert gate(out, "yours").ok and gate(out, "yours").detail == "a stock room"
    assert out.proven and "no seal is written" in out.verdict
    assert not (settings.tasks_dir / "fix-failing-tests" / rooms.SEAL).exists()


# ---------------- discovery, selectors, decoys ----------------
def test_discovery_skips_broken_and_clashing_added_rooms():
    rooms.new("good-room")
    (settings.rooms_dir / "broken").mkdir()
    (settings.rooms_dir / "broken" / "task.yaml").write_text("id: broken\ntitle: [unclosed\n")
    shutil.copytree(settings.tasks_dir / "fix-failing-tests", settings.rooms_dir / "fix-failing-tests")
    problems = []
    found = taskmod.discover(problems)
    ids = [t.id for t in found]
    assert "good-room" in ids and "broken" not in ids and ids.count("fix-failing-tests") == 1
    assert next(t for t in found if t.id == "fix-failing-tests").origin == "stock"
    assert {p["id"] for p in problems} == {"broken", "fix-failing-tests"}
    assert taskmod.load("good-room").origin == "added" and taskmod.load("fix-failing-tests").origin == "stock"
    out = rooms.check("fix-failing-tests", static=True)   # the added copy is the one checked, and the clash named
    assert out.origin == "added" and gate(out, "shape").state == "fail" and "stock room's id" in gate(out, "shape").detail


def test_selectors_combine_and_refuse_unproven_rooms(mine, cube):
    tasks = taskmod.discover()
    cat = rooms.Catalog.from_tasks(tasks)
    stock_all = [t.id for t in tasks if t.origin == "stock" and t.spec.get("all", True) is not False]
    assert "antechamber" not in stock_all and "antechamber" in {t.id for t in tasks}   # room 0 is run by name only
    assert rooms.select(["all"], cat).ids == stock_all
    s = rooms.select(["all", "parcel-sort"], cat)
    assert s.unproven == ["parcel-sort"] and s.ids == stock_all
    assert s.problems() == ['room parcel-sort is not proven: run "hypercube room check parcel-sort"']
    assert rooms.select(["parcel-sort"], cat, allow_unproven=True).ids == ["parcel-sort"]
    assert rooms.select(["added"], cat).problems() == ['`added` names no proven room yet: see "hypercube room list"']
    rooms.check("parcel-sort")
    cat = rooms.Catalog.from_tasks(taskmod.discover())
    assert rooms.select(["all", "added"], cat).ids == stock_all + ["parcel-sort"]
    assert rooms.select(["added", "nope"], cat).unknown == ["nope"]


def test_all_false_leaves_a_stock_room_out_of_all_and_room_zero_keeps_its_number(tmp_path, monkeypatch):
    stock = tmp_path / "tasks"
    shutil.copytree(settings.tasks_dir / "fix-failing-tests", stock / "fix-failing-tests")
    shutil.copytree(settings.tasks_dir / "fix-failing-tests", stock / "antechamber")
    y = stock / "antechamber" / "task.yaml"
    y.write_text(y.read_text().replace("id: fix-failing-tests", "id: antechamber").replace("room: 5", "room: 0\nall: false"))
    monkeypatch.setattr(settings, "tasks_dir", stock)
    tasks = taskmod.discover()
    assert rooms.select(["all"], rooms.Catalog.from_tasks(tasks)).ids == ["fix-failing-tests"]
    assert rooms.select(["all", "antechamber"], rooms.Catalog.from_tasks(tasks)).ids == ["fix-failing-tests", "antechamber"]
    assert rooms.numbers(tasks)["antechamber"] == 0
    from hypercube.control.store import Store
    assert Store(tmp_path / "runs", stock).room("antechamber") == 0


def test_run_by_hand_allows_an_unproven_room_with_a_note(mine, monkeypatch, capsys):
    got = cli._tasks(["parcel-sort"], note_unproven=True)
    assert [t.id for t in got] == ["parcel-sort"]
    assert "parcel-sort is an added room that is not proven yet" in capsys.readouterr().err
    assert [t.id for t in cli._tasks([])] == [t.id for t in taskmod.discover() if t.in_all]   # validate: stock


def test_the_decoy_adapter_runs_its_script_and_is_a_baseline():
    a = adapters.DecoyAdapter("only-examples")
    assert a.script == "decoys/only-examples.sh" and a.describe() == {"adapter": "decoy", "decoy": "only-examples"}
    from hypercube.control import subjects
    from hypercube.control.store import subject_of
    assert subjects.derive(None, {"adapter": "decoy"})["baseline"] and subject_of("room-check", {"adapter": "decoy"}) == "room-check/decoy"


# ---------------- campaigns and the control room ----------------
def test_campaign_validate_uses_the_same_selectors(mine, cube, tmp_path):
    pytest.importorskip("fastapi")
    from hypercube.control import campaigns as camp
    from hypercube.control.store import Store
    store = Store(tmp_path / "runs")
    with pytest.raises(camp.ConfigError) as e:
        camp.validate({"label": "x", "tasks": ["parcel-sort"], "agent": {"adapter": "noop"}}, store.catalog())
    assert e.value.errors["tasks"] == 'room parcel-sort is not proven: run "hypercube room check parcel-sort"'
    rooms.check("parcel-sort")
    cfg = camp.validate({"label": "x", "tasks": ["all", "added"], "agent": {"adapter": "noop"}}, store.catalog())
    assert cfg["tasks"][-1] == "parcel-sort" and "fix-failing-tests" in cfg["tasks"]
    assert camp.validate({"label": "x", "tasks": ["all"], "agent": {"adapter": "noop"}}, ["a", "b"])["tasks"] == ["a", "b"]


def test_the_campaign_process_is_told_where_added_rooms_are(tmp_path, monkeypatch):
    pytest.importorskip("fastapi")
    from hypercube.control import campaigns as camp
    from hypercube.control.store import Store
    seen = {}

    class Proc:
        pid = 4242

    def popen(cmd, **kw):
        seen.update(kw["env"])
        return Proc()
    monkeypatch.setattr(camp.subprocess, "Popen", popen)
    store = Store(tmp_path / "runs", rooms_dir=tmp_path / "my-rooms")
    c = camp.Campaigns(store, python=sys.executable, cwd=tmp_path)
    c.ready = lambda: True
    c.create({"label": "x", "tasks": ["fix-failing-tests"], "agent": {"adapter": "noop"}})
    assert seen.get("HC_ROOMS_DIR") == str(tmp_path / "my-rooms")


def test_the_api_carries_origin_template_all_and_provenance(mine, cube, tmp_path):
    pytest.importorskip("fastapi")
    from fastapi.testclient import TestClient
    from hypercube.control.auth import Auth
    from hypercube.control.server import create_app
    (settings.rooms_dir / "broken").mkdir()
    (settings.rooms_dir / "broken" / "task.yaml").write_text("not: [a room\n")
    auth = Auth(tmp_path / "control.json")
    c = TestClient(create_app(tmp_path / "runs", auth=auth, presets_path=tmp_path / "presets.json"))
    c.get("/login", params={"key": auth.key}, follow_redirects=False)
    tasks = {t["id"]: t for t in c.get("/api/tasks").json()}
    assert "broken" not in tasks
    stock, added = tasks["fix-failing-tests"], tasks["parcel-sort"]
    assert (stock["origin"], stock["all"], stock["provenance"]["state"], stock["provenance"]["proven"]) == ("stock", True, "stock", True)
    assert (added["origin"], added["template"], added["all"], added["room"]) == ("added", "answer", False, FIRST)
    assert added["provenance"]["state"] == "draft" and added["form"] == "folder"
    rooms.check("parcel-sort")
    one = c.get("/api/tasks/parcel-sort").json()
    assert one["provenance"]["state"] == "proven" and one["provenance"]["seal"]
    v = c.post("/api/campaigns/validate", json={"label": "x", "tasks": ["added"], "agent": {"adapter": "noop"}}).json()
    assert v["ok"] and v["config"]["tasks"] == ["parcel-sort"]


def test_room_cli_in_a_fresh_process(tmp_path):
    """The command line end to end, as an agent would run it, with HC_ROOMS_DIR pointing elsewhere."""
    env = {**__import__("os").environ, "HC_ROOMS_DIR": str(tmp_path / "rooms"), "PYTHONPATH": str(Path(__file__).resolve().parents[1])}
    run = lambda *a: subprocess.run([sys.executable, "-m", "hypercube.cli", "room", *a], capture_output=True, text=True, env=env)  # noqa: E731
    assert run("new", "parcel-sort").returncode == 0
    p = run("check", "parcel-sort", "--static")
    assert p.returncode == 1 and p.stdout.count("NEXT:") == 1 and "FAIL  yours" in p.stdout
    assert (tmp_path / "rooms" / "parcel-sort" / "task.yaml").exists()


# ---------------- what a small model trips over, said on paper ----------------
def test_the_examples_names_left_in_task_yaml_are_named(capsys):
    rooms.new("tally-up", "build")
    root = settings.rooms_dir / "tally-up"
    for rel in rooms.templates()["build"]["must_change"]:
        p = root / rel
        if rel == "solution/wordfreq.py":
            p.rename(root / "solution" / "tally.py")
        else:
            p.write_text(p.read_text() + "\n")
    y = root / "task.yaml"
    y.write_text(re.sub(r"^summary: .*$", "summary: Total the amounts.", y.read_text(), flags=re.M))
    g = gate(rooms.check("tally-up", static=True), "yours")
    assert g.state == "fail" and "task.yaml still names wordfreq" in g.detail
    assert g.next.startswith("in task.yaml, change every wordfreq") and "wordfreq in solution/solve.sh" in g.next


def test_an_integrity_check_must_protect_a_file_the_room_starts_with(mine):
    (mine / "fixtures" / "orders.csv").rename(mine / "fixtures" / "loans.csv")
    g = gate(rooms.check("parcel-sort", static=True), "scoring")
    assert g.state == "fail" and 'check "evidence-untouched" protects /workspace/orders.csv' in g.detail


def test_every_rule_that_is_missing_is_named_at_once(mine):
    (mine / "prompt.md").write_text("# Something else entirely\n")
    g = gate(rooms.check("parcel-sort", static=True), "rules")
    assert g.next.startswith('copy the rules of checks "evidence-untouched", "top-customer", "paid-total" into prompt.md')


def test_a_reference_whose_script_breaks_is_told_so_first(mine, cube):
    plan, _, agent = cube
    plan["reference"] = [result(False, {"evidence-untouched": True, "top-customer": False, "paid-total": False})]
    agent["reference"] = {"status": "error", "exit_code": 1, "tail": "copying\ncp: cannot stat '/hc/solution/x.py'"}
    g = gate(rooms.check("parcel-sort"), "reference-passes")
    assert "solve.sh exited 1 (cp: cannot stat '/hc/solution/x.py')" in g.detail
    assert g.next.startswith("make solution/solve.sh run to the end") and "/hc/solution" in g.next


def test_a_traceback_is_summed_up_by_its_error():
    assert rooms._first_line("Traceback (most recent call last):\n  File x\nKeyError: 'field'") == "KeyError: 'field'"


def test_added_rooms_are_numbered_right_after_the_stock_rooms():
    stock = [t.spec["room"] for t in taskmod.discover() if t.origin == "stock"]
    assert FIRST == max(stock) + 1 and FIRST < 100


def test_an_older_room_never_moves_when_a_new_one_asks_for_its_number(capsys):
    folder = settings.rooms_dir
    rooms.new("older-room")
    y = folder / "older-room" / "task.yaml"   # a pasted room has no `room:` of its own, so it gets a kept number
    y.write_text(re.sub(r"^room: \d+\n", "", y.read_text(), flags=re.M))
    assert rooms.numbers(taskmod.discover())["older-room"] == FIRST
    rooms.new("newer-room")
    y2 = folder / "newer-room" / "task.yaml"
    y2.write_text(re.sub(r"^room: \d+", f"room: {FIRST}", y2.read_text(), flags=re.M))
    for _ in range(2):   # asked twice, as after a restart
        nums = rooms.numbers(taskmod.discover())
        assert nums["older-room"] == FIRST and nums["newer-room"] != FIRST
        assert len(set(nums.values())) == len(nums)
    shape = next(g for g in rooms.paper(rooms.gather(folder / "newer-room", "added")) if g.id == "shape")
    assert shape.state == "fail" and "taken by older-room" in shape.detail and f"room: {rooms.next_number()}" in shape.next


def test_a_new_room_cannot_take_a_stock_rooms_number():
    rooms.new("odd-room")
    y = settings.rooms_dir / "odd-room" / "task.yaml"
    y.write_text(re.sub(r"^room: \d+", "room: 3", y.read_text(), flags=re.M))
    nums = rooms.numbers(taskmod.discover())
    stock3 = next(t.id for t in taskmod.discover() if t.origin == "stock" and t.spec["room"] == 3)
    assert nums[stock3] == 3 and nums["odd-room"] != 3
