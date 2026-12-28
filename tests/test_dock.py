"""The Dock's rooms (hypercube/control/room_routes.py, proof.py, inspect.py): pasting a room, proving it as a job,
uninstalling, deleting, downloading, kept numbers, and the Warden's inspection. No Docker and no model: the proof's
process and the Warden are stand-ins, as in test_control.py."""

import json
import os
import re
import sys
import time
from pathlib import Path

import pytest

pytest.importorskip("fastapi")
from fastapi.testclient import TestClient  # noqa: E402

from hypercube import onefile, rooms  # noqa: E402
from hypercube import task as taskmod  # noqa: E402
from hypercube.config import PACKAGE_DIR, settings  # noqa: E402
from hypercube.control import campaigns as camp  # noqa: E402
from hypercube.control import inspect as inspectmod  # noqa: E402
from hypercube.control import proof as proofmod  # noqa: E402
from hypercube.control.auth import Auth  # noqa: E402
from hypercube.control.server import create_app  # noqa: E402
from hypercube.control.store import Store  # noqa: E402

FIRST = rooms.first_added()   # added rooms count up from the number after the highest stock room

GUIDE_ROOM = re.search(r"```yaml\n(.*?)```", (PACKAGE_DIR / "templates" / "rooms" / "GUIDE.md").read_text(), re.S).group(1)


@pytest.fixture(autouse=True)
def fresh_claude_status():
    from hypercube.control import claude
    claude._last.update(ok=None, detail="", at=None)


def room_text(rid: str = "add-the-column", extra: str = "") -> str:
    return GUIDE_ROOM.replace("id: add-the-column", f"id: {rid}", 1).replace("version: 1\n", f"version: 1\n{extra}", 1)


@pytest.fixture
def dock(tmp_path, monkeypatch):
    monkeypatch.setattr(proofmod, "WAIT_STEP", 0.05)
    app = create_app(tmp_path / "runs", auth=Auth(tmp_path / "control.json", open=True), presets_path=tmp_path / "p.json")
    app.state.campaigns.ready = lambda: True
    with TestClient(app) as c:
        yield c, app


def until(fn, what="condition", wait=15.0):
    end = time.time() + wait
    while time.time() < end:
        got = fn()
        if got:
            return got
        time.sleep(0.05)
    raise AssertionError(f"timed out waiting for {what}")


def seal(rid: str, runs: dict | None = None) -> Path:
    """Seal a room as a proof would (the hash of its files as they stand)."""
    root = settings.rooms_dir / onefile.UNPACKED / rid
    if not root.exists():
        root = settings.rooms_dir / rid
    (root / rooms.SEAL).write_text(json.dumps({"room": rid, "hash": rooms.room_hash(root), "proved_at": "2027-01-01T00:00:00+00:00",
                                               "gates": [], "runs": runs or {"idle": ["r-idle"], "reference": ["r-ref"], "decoys": {}}}))
    return root


# ---------------- adding a room by pasting it ----------------
def test_a_pasted_room_is_checked_before_it_is_written_and_lands_on_the_dock(dock):
    c, app = dock
    r = c.post("/api/rooms", json={"text": GUIDE_ROOM})
    assert r.status_code == 201
    row = r.json()
    assert row["id"] == "add-the-column" and row["form"] == "file" and row["state"] == "on the dock" and row["number"] == FIRST
    assert row["paper"]["ok"] and [g["id"] for g in row["paper"]["gates"]] == list(rooms.PAPER) and "prove" in row["paper"]["next"]
    assert row["provenance"]["state"] == "draft" and row["job"] is None and not row["installed"]
    assert (settings.rooms_dir / "add-the-column.room.yaml").read_text() == GUIDE_ROOM
    assert not (app.state.store.runs_dir / "_builds").exists()   # nothing in it ran
    # refusals, each before anything is written
    before = sorted(p.name for p in settings.rooms_dir.iterdir())
    for body, code, words in (
            ({"text": GUIDE_ROOM}, 409, "replace: true"),
            ({"text": "id: [unclosed\nprompt: |\n  x\n"}, 422, "line"),
            ({"text": "title: no id\nprompt: |\n  x\n"}, 422, "no id"),
            ({"text": room_text("../../evil")}, 422, "cannot be a room id"),
            ({"text": room_text("Has-Capitals")}, 422, "cannot be a room id"),
            ({"text": room_text("all")}, 422, "cannot be a room id"),
            ({"text": room_text("calc-web")}, 409, "stock room"),
            ({"text": "x" * (onefile.MAX_BYTES + 10)}, 413, "MB"),
            ({"text": 5}, 422, "text"),
            ({"nothing": 1}, 422, "text")):
        r = c.post("/api/rooms", json=body)
        assert r.status_code == code and words in r.json()["error"], (body, r.json())
    assert sorted(p.name for p in settings.rooms_dir.iterdir()) == before
    (settings.rooms_dir / "a-folder-room").mkdir()
    assert c.post("/api/rooms", json={"text": room_text("a-folder-room")}).status_code == 409
    # replace swaps the file in, and the room keeps its number
    r = c.post("/api/rooms", json={"text": GUIDE_ROOM.replace("Add up the column", "Sum the column"), "replace": True})
    assert r.status_code == 201 and r.json()["title"] == "Sum the column" and r.json()["number"] == FIRST


def test_the_dock_lists_broken_rooms_and_stray_files_with_their_reasons(dock):
    c, _ = dock
    d = settings.rooms_dir
    d.mkdir(exist_ok=True)
    (d / "half-done.room.yaml").write_text("id: half-done\ntitle: [unclosed\n")
    (d / "notes.txt").write_text("my notes")
    (d / "preset.json").write_text("{}")
    (d / "empty-folder").mkdir()
    (d / "Bad Name.room.yaml").write_text(GUIDE_ROOM)
    (d / "fix-failing-tests").mkdir()
    (d / "fix-failing-tests" / "task.yaml").write_text("id: fix-failing-tests\n")
    c.post("/api/rooms", json={"text": GUIDE_ROOM})
    got = c.get("/api/dock").json()
    assert got["presets"] == [] and isinstance(got["agents"], list) and got["rooms_dir"] == str(d)   # agents: agent_routes.py
    by = {r.get("id") or r["name"]: r for r in got["rooms"]}
    assert by["half-done"]["state"] == "broken" and "line" in by["half-done"]["broken"]
    assert by["half-done"]["paper"]["gates"][0]["state"] == "fail" and by["half-done"]["paper"]["next"]
    assert by["fix-failing-tests"]["state"] == "broken" and "stock room" in by["fix-failing-tests"]["broken"]
    assert by["add-the-column"]["state"] == "on the dock"
    for name, words in (("notes.txt", "not a room"), ("preset.json", "preset"), ("empty-folder", "no task.yaml"),
                        ("Bad Name.room.yaml", "cannot be a room id")):
        assert by[name]["state"] == "unrecognised" and words in by[name]["broken"], name
    assert not any(n.startswith(".") for n in by)   # the folder's own bookkeeping is not listed
    assert {r["state"] for r in got["rooms"]} <= set(__import__("hypercube.control.room_routes", fromlist=["x"]).ROOM_WORDS)


def test_the_hooks_for_presets_and_agents(dock, monkeypatch):
    c, _ = dock
    from hypercube.control import room_routes
    monkeypatch.setattr(room_routes, "dock_agents", lambda: [{"id": "a"}])
    got = c.get("/api/dock").json()
    assert got["agents"] == [{"id": "a"}]
    assert got["presets"] == [] and got["presets_dir"]      # the preset routes give the custom presets and their folder


# ---------------- numbers ----------------
def test_a_pasted_room_keeps_its_number_until_it_is_deleted(dock):
    c, _ = dock
    assert c.post("/api/rooms", json={"text": room_text("zeta-room")}).json()["number"] == FIRST
    assert c.post("/api/rooms", json={"text": room_text("alpha-room")}).json()["number"] == FIRST + 1   # sorts first, comes later
    assert c.get("/api/rooms/zeta-room").json()["number"] == FIRST
    nums = json.loads((settings.rooms_dir / rooms.NUMBERS).read_text())
    assert nums == {"alpha-room": FIRST + 1, "zeta-room": FIRST}
    # an edit re-unpacks it; the number stays
    p = settings.rooms_dir / "zeta-room.room.yaml"
    p.write_text(p.read_text().replace("Add up the column", "Add up the list"))
    assert c.get("/api/rooms/zeta-room").json()["number"] == FIRST
    # the CLI numbers the same way, and `room new` takes the next free number past the kept ones
    listed = {r["id"]: r["room"] for r in rooms.listing()[0]}
    assert listed["zeta-room"] == FIRST and listed["alpha-room"] == FIRST + 1 and rooms.next_number() == FIRST + 2
    # a `room:` of its own still wins
    assert c.post("/api/rooms", json={"text": room_text("fixed-room", "room: 150\n")}).json()["number"] == 150
    assert "fixed-room" not in json.loads((settings.rooms_dir / rooms.NUMBERS).read_text())
    # deleting a room frees its number, and only then
    assert c.delete("/api/rooms/zeta-room").status_code == 200
    assert "zeta-room" not in json.loads((settings.rooms_dir / rooms.NUMBERS).read_text())
    assert c.post("/api/rooms", json={"text": room_text("new-room")}).json()["number"] == FIRST


def test_a_number_given_explicitly_cannot_take_a_kept_one_silently(dock):
    c, _ = dock
    c.post("/api/rooms", json={"text": room_text("first-room")})
    row = c.post("/api/rooms", json={"text": room_text("second-room", f"room: {FIRST}\n")}).json()
    shape = next(g for g in row["paper"]["gates"] if g["id"] == "shape")
    assert shape["state"] == "fail" and "taken by first-room" in shape["detail"]


# ---------------- proving ----------------
FAKE_PROOF = r'''
import json, os, sys, time
from pathlib import Path
from hypercube import rooms
rid, delay = sys.argv[1], float(os.environ.get("HC_FAKE_DELAY", "0.05"))
print("  ...   building the room's image", file=sys.stderr, flush=True)
for g in rooms.PAPER + ("builds",):
    print(json.dumps({"gate": {"id": g, "stage": "paper", "ok": True, "state": "ok", "detail": "", "next": ""}}), flush=True)
    time.sleep(delay)
root = Path(os.environ["HC_ROOMS_DIR"]) / ".unpacked" / rid
fail = os.environ.get("HC_FAKE_FAIL") == rid
if not fail:
    (root / "seal.json").write_text(json.dumps({"room": rid, "hash": rooms.room_hash(root), "gates": [], "runs": {}}))
print(json.dumps({"outcome": {"proven": not fail, "seal": None if fail else "abcd1234", "next": "make check total fail" if fail else "it can run",
                               "verdict": "NOT PROVEN" if fail else "PROVEN", "gates": [], "cube": "tried"}}), flush=True)
'''


def fake_proofs(app):
    app.state.prover.command = lambda rid, repeat: [sys.executable, "-c", FAKE_PROOF, rid]


def test_a_proof_runs_as_a_job_its_gates_arrive_and_the_room_is_installed(dock, monkeypatch):
    c, app = dock
    fake_proofs(app)
    monkeypatch.setenv("HC_FAKE_DELAY", "0.15")
    c.post("/api/rooms", json={"text": GUIDE_ROOM})
    r = c.post("/api/rooms/add-the-column/prove", json={})
    assert r.status_code == 202 and r.json()["state"] in ("queued", "working") and r.json()["kind"] == "proof"
    assert c.post("/api/rooms/add-the-column/prove").status_code == 409            # one at a time per room
    assert c.post("/api/rooms/add-the-column/prove", json={"repeat": 9}).status_code == 422
    some = until(lambda: (j := c.get("/api/rooms/add-the-column/proof").json())["state"] == "working" and 0 < len(j["gates"]) < 7 and j,
                 "gates arriving one by one")
    assert some["doing"] and c.get("/api/dock").json()["rooms"][0]["job"]["state"] == "working"
    assert app.state.campaigns.busy() and c.get("/api/hold").json()["busy"]         # no campaign starts meanwhile
    assert c.delete("/api/rooms/add-the-column").status_code == 409                  # nor can it be deleted
    done = until(lambda: (j := c.get("/api/rooms/add-the-column/proof").json())["state"] in ("done", "failed") and j, "the proof")
    assert done["state"] == "done" and done["proven"] and done["seal"] == "abcd1234"
    row = c.get("/api/rooms/add-the-column").json()
    assert row["state"] == "installed" and row["installed"] and row["provenance"]["state"] == "proven" and row["job"] is None
    assert app.state.campaigns.busy() is None
    tasks = {t["id"]: t for t in c.get("/api/tasks").json()}
    assert tasks["add-the-column"]["provenance"]["proven"] and tasks["add-the-column"]["room"] == FIRST
    # uninstall: the seal goes, the room stays
    row = c.delete("/api/rooms/add-the-column/seal").json()
    assert row["state"] == "on the dock" and not row["installed"]
    # the last proof is kept for a reloaded page
    assert c.get("/api/rooms/add-the-column/proof").json()["state"] == "done"


def test_a_proof_waits_for_a_held_cube_and_for_the_proof_before_it(dock, monkeypatch):
    c, app = dock
    fake_proofs(app)
    monkeypatch.setenv("HC_FAKE_DELAY", "0.1")
    monkeypatch.setenv("HC_FAKE_FAIL", "second-room")
    for rid in ("first-room", "second-room"):
        c.post("/api/rooms", json={"text": room_text(rid)})
    c.post("/api/pause", json={})
    c.post("/api/rooms/first-room/prove")
    second = c.post("/api/rooms/second-room/prove").json()
    assert "one at a time" in second["waiting_for"]
    held = until(lambda: (j := c.get("/api/rooms/first-room/proof").json())["state"] == "waiting" and j, "waiting")
    assert "held" in held["waiting_for"]
    time.sleep(0.3)
    assert c.get("/api/rooms/first-room/proof").json()["state"] == "waiting"
    c.post("/api/resume")
    until(lambda: c.get("/api/rooms/first-room/proof").json()["state"] == "done", "the first proof")
    failed = until(lambda: (j := c.get("/api/rooms/second-room/proof").json())["state"] == "failed" and j, "the second proof")
    assert failed["next"] == "make check total fail" and not failed["proven"]
    assert c.get("/api/rooms/second-room").json()["state"] == "on the dock"


def test_a_room_that_fails_on_paper_or_is_broken_is_not_sent_to_the_cube(dock):
    c, app = dock
    fake_proofs(app)
    c.post("/api/rooms", json={"text": GUIDE_ROOM.replace('rule: "Lines that end in void do not count."', 'rule: "Not in the prompt."')})
    r = c.post("/api/rooms/add-the-column/prove")
    assert r.status_code == 422 and "on paper" in r.json()["error"] and r.json()["next"]
    (settings.rooms_dir / "torn.room.yaml").write_text("id: torn\nprompt: [\n")
    assert c.post("/api/rooms/torn/prove").status_code == 422
    assert c.post("/api/rooms/nope/prove").status_code == 404
    assert c.post("/api/rooms/calc-web/prove").status_code == 404


def test_a_campaign_waits_while_a_proof_has_the_cube(tmp_path):
    c = camp.Campaigns(Store(tmp_path / "runs"))
    c.ready = lambda: True
    c.busy = lambda: "the room x is being proved"
    v = c.create({"label": "pi-test", "tasks": ["fix-failing-tests"], "agent": {"adapter": "noop"}})
    assert c.get(v["id"])["status"] == "queued" and c.hold()["busy"] and not c.hold()["quiet"]
    c.stop(v["id"])


def test_the_proofs_own_process_prints_each_gate_then_the_outcome(capsys):
    rooms.new("plain-room", "answer")
    proofmod.main(["plain-room", "--repeat", "1"])
    lines = [json.loads(x) for x in capsys.readouterr().out.splitlines()]
    assert [x["gate"]["id"] for x in lines[:-1]] == list(rooms.PAPER)
    assert lines[-1]["outcome"]["proven"] is False and lines[-1]["outcome"]["next"]   # fails `yours`: never reaches Docker


# ---------------- delete, download ----------------
def test_delete_and_download(dock):
    c, app = dock
    c.post("/api/rooms", json={"text": GUIDE_ROOM})
    got = c.get("/api/rooms/add-the-column/file")
    assert got.status_code == 200 and got.text == GUIDE_ROOM and 'filename="add-the-column.room.yaml"' in got.headers["content-disposition"]
    rooms.new("folder-room", "answer")
    packed = c.get("/api/rooms/folder-room/file").text
    assert onefile.parse(packed)["spec"]["id"] == "folder-room"
    assert c.delete("/api/rooms/calc-web").status_code == 403
    assert c.delete("/api/rooms/nope").status_code == 404
    assert c.get("/api/rooms/calc-web/file").status_code == 404
    assert c.delete("/api/rooms/..%2F..%2Ftasks").status_code in (404, 405)   # never reaches a path
    out = c.delete("/api/rooms/add-the-column").json()
    assert out["deleted"] == "add-the-column" and not (settings.rooms_dir / "add-the-column.room.yaml").exists()
    assert not (settings.rooms_dir / onefile.UNPACKED / "add-the-column").exists()
    assert c.delete("/api/rooms/folder-room").status_code == 200 and not (settings.rooms_dir / "folder-room").exists()
    assert (Path(settings.tasks_dir) / "calc-web" / "task.yaml").exists()
    assert c.get("/api/dock").json()["rooms"] == []


def test_a_room_a_campaign_uses_cannot_be_deleted_or_uninstalled(dock, tmp_path):
    c, app = dock
    c.post("/api/rooms", json={"text": GUIDE_ROOM})
    seal("add-the-column")
    app.state.campaigns.busy = lambda: "held for the test"   # keep it queued
    cid = c.post("/api/campaigns", json={"label": "pi-test", "tasks": ["add-the-column"], "agent": {"adapter": "noop"}}).json()["id"]
    for r in (c.delete("/api/rooms/add-the-column"), c.delete("/api/rooms/add-the-column/seal")):
        assert r.status_code == 409 and cid in r.json()["error"]
    c.post(f"/api/campaigns/{cid}/stop")
    assert c.delete("/api/rooms/add-the-column/seal").json()["state"] == "on the dock"


# ---------------- the Warden's inspection ----------------
class ResultMessage:
    is_error, total_cost_usd, duration_ms, num_turns, result, structured_output = False, 0.01, 900, 2, "", None


VERDICT = {"verdict": "verified", "summary": "The room holds. The void lines are the trap, and the prompt names them.",
           "judgments": {j: f"{j}: checked." for j in inspectmod.JUDGMENTS},
           "findings": [{"severity": "note", "where": "grader/check.py", "about": "sound", "text": "Ask someone@private-mail.io."}]}


class FakeInspector:
    """Walks the inspection's tools the way the real Warden is told to, mistakes included."""
    edit_before_filing = False

    def __init__(self, tools):
        self.tools, self.replies = tools, []
        FakeInspector.last = self

    async def __aenter__(self): return self
    async def __aexit__(self, *a): return False
    async def query(self, text): self.brief = text

    async def receive_response(self):
        t = self.tools
        read = lambda res: res["content"][0]["text"]  # noqa: E731
        self.room = json.loads(read(await t.room_brief({})))
        self.grader = read(await t.read_file({"path": "grader/check.py"}))
        for bad in ("../../../etc/passwd", "/etc/passwd", "/workspace/numbers.txt", "grader/../../x", ".room-source", "seal.json/x", ""):
            self.replies.append(await t.read_file({"path": bad}))
        self.replies.append(await t.proof_run({"run_id": "someone-elses-run"}))
        self.proof = json.loads(read(await t.proof_run({"run_id": "r-ref"})))
        self.replies.append(await t.file_verdict({**VERDICT, "verdict": "refused"}))            # refused, no blocker
        self.replies.append(await t.file_verdict({**VERDICT, "extra": 1}))                      # does not fit
        if self.edit_before_filing:
            (t.root / "prompt.md").write_text("changed under the Warden\n")
        self.replies.append(await t.file_verdict(VERDICT))
        yield ResultMessage()


def proven_room(c) -> Path:
    c.post("/api/rooms", json={"text": GUIDE_ROOM})
    return seal("add-the-column")


def follow(c):
    return until(lambda: (j := c.get("/api/rooms/add-the-column/inspection").json())["state"] in ("done", "failed") and j,
                 "the inspection")


def test_the_warden_inspects_a_proven_room_and_its_verdict_is_bound_to_the_hash(dock, monkeypatch):
    c, app = dock
    from hypercube.control import claude as claudemod
    monkeypatch.setattr(claudemod, "status", lambda: {"ready": True, "detail": "test"})
    app.state.inspections.brain = FakeInspector
    FakeInspector.edit_before_filing = False
    c.post("/api/rooms", json={"text": GUIDE_ROOM})
    assert c.post("/api/rooms/add-the-column/inspect").status_code == 409          # not proven yet
    root = seal("add-the-column")
    r = c.post("/api/rooms/add-the-column/inspect")
    assert r.status_code == 202 and r.json()["state"] == "working"
    got = follow(c)
    w = FakeInspector.last
    assert got["state"] == "done", got
    assert got["inspection"]["verdict"] == "verified" and got["inspection"]["current"]
    assert "filed the verdict: verified" in [n["note"] for n in got["notes"]]
    assert w.room["id"] == "add-the-column" and {f["path"] for f in w.room["files"]} >= {"grader/check.py", "fixtures/numbers.txt"}
    assert next(f for f in w.room["files"] if f["path"] == "fixtures/numbers.txt")["subject_sees"] is True
    assert next(f for f in w.room["files"] if f["path"] == "grader/check.py")["subject_sees"] is False
    assert "total.py" in w.grader and w.proof["missing"]
    errors = [x["content"][0]["text"] for x in w.replies if x.get("is_error")]
    assert len(errors) == 10 and "'..'" in errors[0] and "relative" in errors[1] and "fixtures/numbers.txt" in errors[2]
    assert "not part of the room" in errors[4] and "not one of this room's proof runs" in errors[7]
    assert "blocker" in errors[8] and "does not fit" in errors[9]
    filed = json.loads((root / rooms.WARDEN).read_text())
    assert filed["hash"] == rooms.room_hash(root) and filed["judgments"]["sealed"] and "private-mail" not in json.dumps(filed)
    row = c.get("/api/rooms/add-the-column").json()
    assert row["provenance"]["state"] == "verified" and row["provenance"]["warden"]["current"]
    assert next(t for t in c.get("/api/tasks").json() if t["id"] == "add-the-column")["provenance"]["state"] == "verified"
    # an edit takes the blue check away by itself
    p = settings.rooms_dir / "add-the-column.room.yaml"
    p.write_text(p.read_text().replace("as a whole number", "as a whole number, nothing else"))
    row = c.get("/api/rooms/add-the-column").json()
    assert row["state"] == "on the dock" and row["provenance"]["state"] == "draft"   # re-unpacked: seal and verdict gone


def test_a_room_edited_while_the_warden_works_is_not_stamped(dock, monkeypatch):
    c, app = dock
    from hypercube.control import claude as claudemod
    monkeypatch.setattr(claudemod, "status", lambda: {"ready": True, "detail": "test"})
    app.state.inspections.brain = FakeInspector
    FakeInspector.edit_before_filing = True
    root = proven_room(c)
    c.post("/api/rooms/add-the-column/inspect")
    got = follow(c)
    FakeInspector.edit_before_filing = False
    assert got["state"] == "failed" and "changed during the inspection" in got["problem"]
    assert not (root / rooms.WARDEN).exists() and got["inspection"] is None


def test_an_inspection_says_plainly_when_claude_cannot_answer(dock, monkeypatch):
    c, app = dock
    from hypercube.control import claude as claudemod
    proven_room(c)
    monkeypatch.setattr(claudemod, "status", lambda: {"ready": False, "detail": "claude-agent-sdk is not installed"})
    r = c.post("/api/rooms/add-the-column/inspect")
    assert r.status_code == 503 and "not available" in r.json()["error"] and "sdk" in r.json()["error"]
    monkeypatch.undo()
    monkeypatch.setattr(claudemod, "status", lambda: {"ready": True, "detail": "test"})

    class SignedOut:
        def __init__(self, tools): pass
        async def __aenter__(self): raise RuntimeError("Invalid API key · Please run /login")
        async def __aexit__(self, *a): return False
    app.state.inspections.brain = SignedOut
    assert c.post("/api/rooms/add-the-column/inspect").status_code == 202
    got = follow(c)
    assert got["state"] == "failed" and "signed in" in got["problem"] and got["inspection"] is None


def test_the_warden_reads_nothing_outside_the_room(tmp_path):
    root = tmp_path / "room"
    (root / "grader").mkdir(parents=True)
    (root / "grader" / "check.py").write_text("ok")
    (tmp_path / "secret.txt").write_text("outside")
    os.symlink(tmp_path / "secret.txt", root / "grader" / "link.txt")
    os.symlink(tmp_path, root / "up")
    assert inspectmod.confine(root, "grader/check.py")[0] == root / "grader" / "check.py"
    for bad in ("grader/link.txt", "up/secret.txt", "../secret.txt", str(tmp_path / "secret.txt"), "grader\\check.py",
                "C:/x", "~/x", "grader/"):
        p, why = inspectmod.confine(root, bad)
        assert p is None and why, bad


# ---------------- `hypercube room inspect` ----------------
def test_room_inspect_follows_the_warden_and_exits_0_only_when_verified(monkeypatch, capsys):
    from hypercube import cli
    calls = []
    states = iter([{"state": "working", "notes": [{"t": 1, "note": "read grader/check.py"}]},
                   {"state": "done", "notes": [{"t": 1, "note": "read grader/check.py"}, {"t": 2, "note": "filed the verdict: verified"}],
                    "inspection": {**VERDICT, "current": True}}])

    def fake(path, body=None, url=None):
        calls.append((path, body))
        if path == "/api/claude":
            return {"ready": True}
        if path.endswith("/inspect"):
            return {"state": "working"}
        return next(states)
    monkeypatch.setattr(cli, "_control", fake)
    monkeypatch.setattr(inspectmod.time, "sleep", lambda s: None)
    with pytest.raises(SystemExit) as e:
        cli.main(["room", "inspect", "add-the-column", "--wait"])
    out = capsys.readouterr().out
    assert e.value.code == 0 and "VERIFIED  add-the-column" in out and "read grader/check.py" in out and "sealed" in out
    assert out.count("read grader/check.py") == 1

    states = iter([{"state": "done", "notes": [], "inspection": {**VERDICT, "verdict": "refused", "current": True}}])
    with pytest.raises(SystemExit) as e:
        cli.main(["room", "inspect", "add-the-column", "--wait"])
    assert e.value.code == 1 and "REFUSED" in capsys.readouterr().out

    with pytest.raises(SystemExit) as e:
        cli.main(["room", "inspect", "add-the-column"])
    assert e.value.code == 2 and "--wait" in capsys.readouterr().out

    monkeypatch.setattr(cli, "_control", lambda path, body=None, url=None: {"ready": False, "detail": "no login"})
    with pytest.raises(SystemExit) as e:
        cli.main(["room", "inspect", "add-the-column", "--wait"])
    out = capsys.readouterr().out
    assert e.value.code == 1 and "Claude is not available" in out and "no login" in out

    def refused(path, body=None, url=None):
        if path == "/api/claude":
            return {"ready": True}
        sys.exit('the control room refused (409): {"error": "add-the-column is not proven, so it cannot be inspected"}')
    monkeypatch.setattr(cli, "_control", refused)
    with pytest.raises(SystemExit) as e:
        cli.main(["room", "inspect", "add-the-column"])
    assert e.value.code == 1 and "room inspect: add-the-column is not proven" in capsys.readouterr().out


def test_room_inspect_says_so_when_no_control_room_answers(capsys):
    from hypercube import cli
    with pytest.raises(SystemExit) as e:
        cli.main(["room", "inspect", "add-the-column", "--url", "http://127.0.0.1:9"])
    assert "no control room answered" in str(e.value.code) + capsys.readouterr().out


def test_a_pasted_room_cannot_unfold_into_more_than_it_holds(dock):
    c, _ = dock
    big = "x" * 600_000
    text = room_text("alias-bomb") + f"  fixtures/a.txt: &big {big}\n" + "".join(f"  fixtures/b{i}.txt: *big\n" for i in range(8))
    r = c.post("/api/rooms", json={"text": text})
    assert r.status_code == 422 and "alias" in r.json()["error"]
    nest = "id: tree\n" + "a0: &a0 [x, x, x, x, x, x, x, x, x, x]\n" + "".join(
        f"a{i}: &a{i} [" + ", ".join([f"*a{i - 1}"] * 10) + "]\n" for i in range(1, 9))
    r = c.post("/api/rooms", json={"text": nest + "prompt: |\n  x\n"})
    assert r.status_code == 422 and "alias" in r.json()["error"]
    assert not list(settings.rooms_dir.glob("*.room.yaml"))


# ---------------- what the interface reads: decoys by name, marks, the Dock page ----------------
def test_a_rooms_standing_names_its_decoys_and_the_proof_runs_they_failed_in(dock):
    c, _ = dock
    assert c.post("/api/rooms", json={"text": GUIDE_ROOM}).status_code == 201
    root = settings.rooms_dir / onefile.UNPACKED / "add-the-column"
    names = sorted(p.stem for p in (root / "solution" / "decoys").glob("*.sh"))
    assert names
    # unproven: the decoys by name, and no runs
    prov = c.get("/api/tasks/add-the-column").json()["provenance"]
    assert prov["state"] == "draft" and prov["decoys"] == [{"name": n, "runs": []} for n in names]
    # proven: each with the runs its seal records
    seal("add-the-column", {"idle": ["r-idle"], "reference": ["r-ref"], "decoys": {names[0]: ["r-d1", "r-d2"]}})
    prov = c.get("/api/tasks/add-the-column").json()["provenance"]
    assert prov["state"] == "proven" and prov["decoys"][0] == {"name": names[0], "runs": ["r-d1", "r-d2"]}
    # a stock room has none, and the key is there all the same
    assert c.get("/api/tasks/calc-web").json()["provenance"]["decoys"] == []


def test_the_dock_page_its_marks_and_the_verified_token_are_wired_in():
    static = PACKAGE_DIR / "control" / "static"
    app = (static / "js" / "app.js").read_text()
    assert "DockView" in app and "/^\\/dock$/" in app and "'#/dock'" in app
    assert 'href="css/dock.css"' in (static / "index.html").read_text()
    tokens = (static / "css" / "tokens.css").read_text()
    assert tokens.count("--verified:") == 2    # the machine world and the room world
    # the solid blue is the verified mark's alone: no other rule paints with it
    for css in static.glob("css/*.css"):
        for line in css.read_text().splitlines():
            if "var(--verified)" in line:
                assert ".xmark" in line, (css.name, line)
    for page in ("views/cube.js", "views/room.js", "views/launch.js", "components/loadouts.js", "views/dock.js"):
        assert "marks.js" in (static / "js" / page).read_text(), page


# ---------------- adding a room by dropping a zip ----------------
def _zip(files: dict, modes: dict | None = None) -> bytes:
    import io
    import zipfile
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        for name, body in files.items():
            zi = zipfile.ZipInfo(name)
            zi.external_attr = ((modes or {}).get(name, 0o644) & 0xFFFF) << 16
            z.writestr(zi, body)
    return buf.getvalue()


def test_the_llm_doc_carries_the_guides_example_room():
    doc = (PACKAGE_DIR.parent / "docs" / "making-a-room-file.md").read_text()
    assert GUIDE_ROOM in doc


def test_a_zipped_room_folder_installs_like_a_pasted_room(dock, tmp_path):
    c, app = dock
    folder = tmp_path / "f" / "add-the-column"
    folder.parent.mkdir()
    onefile.write_tree(folder, onefile.parse(GUIDE_ROOM, "x"))
    files = {p.relative_to(folder.parent).as_posix(): p.read_bytes() for p in folder.rglob("*") if p.is_file()}
    files["__MACOSX/._junk"] = b"x"
    files["add-the-column/seal.json"] = b"{}"
    r = c.post("/api/rooms/zip", content=_zip(files), headers={"content-type": "application/zip"})
    assert r.status_code == 201, r.json()
    row = r.json()
    assert row["id"] == "add-the-column" and row["paper"]["ok"] and not row["installed"]
    # a room zipped at its top level, and a zip holding one .room.yaml, take the same road
    assert c.post("/api/rooms/zip", content=_zip({"add-the-column.room.yaml": GUIDE_ROOM})).status_code == 409
    r = c.post("/api/rooms/zip?replace=1", content=_zip({"add-the-column.room.yaml": GUIDE_ROOM}))
    assert r.status_code == 201


def test_a_zip_that_could_harm_is_refused_before_anything_is_written(dock):
    import io
    import zipfile
    c, app = dock
    before = sorted(p.name for p in settings.rooms_dir.iterdir()) if settings.rooms_dir.exists() else []
    link = io.BytesIO()
    with zipfile.ZipFile(link, "w") as z:
        zi = zipfile.ZipInfo("task.yaml")
        zi.external_attr = (0o120777) << 16
        z.writestr(zi, "/etc/passwd")
    for body, words in ((b"not a zip", "not a readable zip"),
                        (_zip({"../evil/task.yaml": "x"}), "'..'"),
                        (_zip({"/abs/task.yaml": "x"}), "absolute"),
                        (_zip({"a\\b": "x"}), "backslashes"),
                        (link.getvalue(), "symbolic link"),
                        (_zip({"readme.txt": "hi"}), "holds no room"),
                        (_zip({"x.room.yaml": GUIDE_ROOM, "y.txt": "z"}), "either one"),
                        (_zip({"big": "x" * (onefile.MAX_BYTES + 10)}), "MB"),
                        (_zip({"task.yaml": "id: x\n"}), "prompt.md")):
        r = c.post("/api/rooms/zip", content=body)
        assert r.status_code in (413, 422) and words in r.json()["error"], (words, r.status_code, r.json())
    after = sorted(p.name for p in settings.rooms_dir.iterdir()) if settings.rooms_dir.exists() else []
    assert after == before


# ---------------- needs: tools a room depends on, fetched once after approval ----------------
def _fake_web(monkeypatch, body: bytes):
    import io
    import urllib.request

    class Resp(io.BytesIO):
        headers = {"content-length": str(len(body))}
        def __enter__(self): return self
        def __exit__(self, *a): return False

    class Opener:
        def open(self, req, timeout=None): return Resp(body)
    monkeypatch.setattr(urllib.request, "build_opener", lambda *h: Opener())


def _need(body: bytes, **kw) -> dict:
    import hashlib
    return {"id": "ghidra", "url": "https://github.com/x/y/releases/download/1/g.zip",
            "sha256": hashlib.sha256(body).hexdigest(), "unpack": "zip", "strip": 1, **kw}


def test_needs_are_validated_fetched_hash_checked_and_unpacked_safely(tmp_path, monkeypatch):
    from hypercube import needs
    monkeypatch.setenv("HC_NEEDS_DIR", str(tmp_path / "cache"))
    body = _zip({"g-1/bin/run": "#!/bin/sh\n", "g-1/lib/a.txt": "a"}, {"g-1/bin/run": 0o755})
    good = _need(body)
    assert needs.check([good])[0]["id"] == "ghidra"
    for bad, words in (({**good, "url": "http://github.com/x"}, "https"),
                       ({**good, "url": "https://evil.example/x"}, "not an allowed"),
                       ({**good, "sha256": "abc"}, "sha256"),
                       ({**good, "id": "../x"}, "id"),
                       ({**good, "unpack": "rar"}, "unpack")):
        with pytest.raises(needs.NeedsError, match=words):
            needs.check([bad])
    assert not needs.cached(good)
    with pytest.raises(needs.NeedsError, match="not been downloaded"):
        needs.mounts([good])
    _fake_web(monkeypatch, b"wrong bytes")
    with pytest.raises(needs.NeedsError, match="hash"):
        needs.fetch(good)
    assert not any((tmp_path / "cache").iterdir())          # nothing half-done is kept
    _fake_web(monkeypatch, body)
    got = needs.fetch(good)
    assert (got / "bin" / "run").read_bytes() == b"#!/bin/sh\n" and os.access(got / "bin" / "run", os.X_OK)
    assert needs.mounts([good]) == [(str(got), "/opt/needs/ghidra")]
    evil = _zip({"../escape": "x"})
    _fake_web(monkeypatch, evil)
    with pytest.raises(needs.NeedsError, match="'..'"):
        needs.fetch(_need(evil, strip=0))


def test_a_room_with_needs_is_proved_only_after_the_download_is_approved(dock, tmp_path, monkeypatch):
    c, app = dock
    monkeypatch.setenv("HC_NEEDS_DIR", str(tmp_path / "cache"))
    body = _zip({"g/tool": "x"})
    n = _need(body)
    text = room_text("uses-a-tool", f"needs:\n  - {{id: ghidra, url: \"{n['url']}\", sha256: \"{n['sha256']}\", unpack: zip, strip: 1}}\n")
    row = c.post("/api/rooms", json={"text": text}).json()
    assert row["paper"]["ok"], row["paper"]
    assert [x["cached"] for x in row["needs"]] == [False]
    r = c.post("/api/rooms/uses-a-tool/prove")
    assert r.status_code == 409 and r.json()["needs"] == ["ghidra"]
    _fake_web(monkeypatch, body)
    assert c.post("/api/rooms/uses-a-tool/needs").status_code == 202
    until(lambda: c.get("/api/rooms/uses-a-tool").json()["needs"][0]["cached"], "the download")
    bad = room_text("bad-need", "needs:\n  - {id: x, url: \"http://nope\", sha256: \"00\"}\n")
    row = c.post("/api/rooms", json={"text": bad}).json()
    assert not row["paper"]["ok"] and "https" in row["paper"]["gates"][0]["detail"]


def test_a_tar_need_keeps_links_that_stay_inside_and_refuses_the_rest(tmp_path, monkeypatch):
    """A JDK's tar holds relative links (legal/<module>/LICENSE -> ../java.base/LICENSE): they are kept. A link that
    leaves the download, straight away or through another link, refuses the whole need."""
    import hashlib
    import io
    import tarfile
    from hypercube import needs
    monkeypatch.setenv("HC_NEEDS_DIR", str(tmp_path / "cache"))

    def tar(files: dict, links: dict) -> bytes:
        buf = io.BytesIO()
        with tarfile.open(fileobj=buf, mode="w:gz") as t:
            for name, text in files.items():
                i = tarfile.TarInfo(name)
                i.size = len(text)
                t.addfile(i, io.BytesIO(text.encode()))
            for name, target in links.items():
                i = tarfile.TarInfo(name)
                i.type, i.linkname = tarfile.SYMTYPE, target
                t.addfile(i)
        return buf.getvalue()

    def need(body: bytes) -> dict:
        return {"id": "jdk", "url": "https://github.com/x/y/releases/download/1/jdk.tar.gz",
                "sha256": hashlib.sha256(body).hexdigest(), "unpack": "tar", "strip": 1}
    body = tar({"jdk-1/legal/java.base/LICENSE": "free"}, {"jdk-1/legal/jdk.jdeps/LICENSE": "../java.base/LICENSE"})
    _fake_web(monkeypatch, body)
    got = needs.fetch(need(body))
    assert (got / "legal" / "jdk.jdeps" / "LICENSE").is_symlink() and (got / "legal" / "jdk.jdeps" / "LICENSE").read_text() == "free"
    for links in ({"jdk-1/out": "../../.."}, {"jdk-1/out": "/etc"}, {"jdk-1/here": ".", "jdk-1/up": "here/.."},
                  {"jdk-1/a": "..", "jdk-1/a/planted": "x"}, {"jdk-1/legal/java.base/LICENSE": "x"}):
        body = tar({"jdk-1/legal/java.base/LICENSE": "free"}, links)
        _fake_web(monkeypatch, body)
        with pytest.raises(needs.NeedsError, match="link"):
            needs.fetch(need(body))
    assert sorted(p.name for p in (tmp_path / "cache").iterdir()) == [got.name]
    assert not (tmp_path / "planted").exists() and not (tmp_path / "cache" / "planted").exists()
