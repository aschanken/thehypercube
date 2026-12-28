"""The example room examples/rooms/ghidra-foreign-lock: a firmware read with Ghidra, which the room lists under
`needs:`. Nothing here needs Docker, Ghidra or a compiler: the firmware in fixtures/ must hold the tables its model
gives, the truth the grader keeps must be the model's, and the folder must pass the paper gates and fit in a zip."""

import io
import json
import subprocess
import sys
import zipfile

from hypercube import needs, onefile, rooms
from hypercube import task as taskmod
from hypercube.config import REPO_ROOT

ROOM = REPO_ROOT / "examples" / "rooms" / "ghidra-foreign-lock"


def model():
    sys.path.insert(0, str(ROOM / "grader"))
    try:
        import lockmodel
        return lockmodel
    finally:
        sys.path.pop(0)


def test_the_room_matches_its_blueprint():
    r = subprocess.run([sys.executable, str(ROOM / "solution" / "blueprint.py"), "--check"], capture_output=True, text=True)
    assert r.returncode == 0, r.stdout + r.stderr


def test_the_secrets_are_one_answer_each_and_not_readable_in_the_firmware():
    m = model()
    blob = (ROOM / "fixtures" / "lock.elf").read_bytes()
    truth = json.loads((ROOM / "grader" / "truth.json").read_text())
    for secret in (truth["door_code"], truth["service_word"]):
        assert secret.encode() not in blob
    # the door code check runs backwards to exactly one code
    acc, code = m.CODE_SEED, ""
    for i, t in enumerate(m.code_table()):
        v, n = (t - acc) & 0xFF, i % 7 + 1
        code += chr((((v >> n) | (v << (8 - n))) & 0xFF) ^ m.CODE_KEY[i])
        acc = (t * 3 + i) & 0xFF
    assert code == truth["door_code"]
    assert bytes(a ^ b for a, b in zip(m.masked_word(), m.keystream(len(m.SERVICE_WORD)))).decode() == truth["service_word"]
    # the plate shows one pair, and none of the kept serials
    plate = (ROOM / "fixtures" / "plate.txt").read_text()
    (example, answer), = truth["example"].items()
    assert example in plate and answer in plate and m.respond(example) == answer
    assert len(truth["serials"]) >= 6 and not any(s in plate or a in plate for s, a in truth["serials"].items())
    assert all(m.respond(s) == a for s, a in truth["serials"].items())


def test_it_passes_on_paper_lists_pinned_needs_and_fits_in_a_zip():
    gates = rooms.paper(rooms.gather(ROOM, "added"))
    assert [(g.id, g.ok) for g in gates] == [(g, True) for g in rooms.PAPER], [(g.id, g.detail) for g in gates if not g.ok]
    task = taskmod.load(ROOM, origin="added")
    assert [n["id"] for n in task.needs] == ["ghidra", "jdk"]
    assert all(n["url"].startswith("https://github.com/") and needs.SHA.match(n["sha256"]) for n in task.needs)
    assert task.spec["env"] == {"JAVA_HOME": "/opt/needs/jdk", "GHIDRA_INSTALL_DIR": "/opt/needs/ghidra"}
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        for rel, p in rooms.walk(ROOM):
            z.write(p, f"ghidra-foreign-lock/{rel}")
    parsed = onefile.parse(onefile.from_zip(buf.getvalue()), "the zip")
    assert parsed["spec"]["id"] == "ghidra-foreign-lock"
    assert parsed["files"]["fixtures/lock.elf"][0] == (ROOM / "fixtures" / "lock.elf").read_bytes()
