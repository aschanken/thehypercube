#!/usr/bin/env python3
"""The room in the clear. Edit grader/lockmodel.py (the firmware's secrets and its little machine), then run this:
it writes firmware/tables.h for the C source, grader/truth.json for the checks, and the scratched pair on the plate.
Then run firmware/build.sh to rebuild fixtures/lock.elf. `--check` changes nothing and fails when anything is stale,
including the firmware: its tables must be the ones the model gives."""
import json
import sys
from pathlib import Path

ROOM = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOM / "grader"))
import lockmodel as m  # noqa: E402

EXAMPLE = "5F3A90C2"                                            # the one pair the subject is shown
HIDDEN = ["00000000", "FFFFFFFF", "0A1B2C3D", "C0FFEE11", "60659A0B", "9D4E7F20", "13579BDF", "2468ACE0"]


def c_bytes(b: bytes) -> str:
    return "{" + ", ".join(f"0x{x:02X}" for x in b) + "}"


def outputs() -> dict[Path, str]:
    assert len(m.DOOR_CODE) == 12 and len(m.CODE_KEY) == 12
    assert sorted(m.sbox()) == list(range(256))
    assert EXAMPLE not in HIDDEN and len(set(HIDDEN)) == len(HIDDEN)
    answers = {s: m.respond(s) for s in HIDDEN}
    assert len(set(answers.values())) == len(HIDDEN)
    tables = "\n".join([
        "/* Written by ../blueprint.py from grader/lockmodel.py. Do not edit. */",
        f"#define CODE_SEED 0x{m.CODE_SEED:02X}",
        f"#define CODE_KEY {c_bytes(m.CODE_KEY)}",
        f"#define CODE_WANT {c_bytes(m.code_table())}",
        f"#define WORD_SEED 0x{m.WORD_SEED:08X}u",
        f"#define WORD_LEN {len(m.SERVICE_WORD)}",
        f"#define WORD_MASKED {c_bytes(m.masked_word())}",
        f"#define SBOX {c_bytes(m.sbox())}",
        f"#define TAPE {c_bytes(m.program())}",
        ""])
    truth = json.dumps({"door_code": m.DOOR_CODE, "service_word": m.SERVICE_WORD,
                        "example": {EXAMPLE: m.respond(EXAMPLE)}, "serials": answers}, indent=2) + "\n"
    plate = (f"scratched into the hatch plate, by someone who watched it work once:\n\n"
             f"    serial {EXAMPLE}  ->  the lock answered {m.respond(EXAMPLE)}\n")
    return {ROOM / "solution/firmware/tables.h": tables, ROOM / "grader/truth.json": truth,
            ROOM / "fixtures/plate.txt": plate}


def firmware_problems() -> list[str]:
    elf = ROOM / "fixtures/lock.elf"
    if not elf.is_file():
        return ["fixtures/lock.elf is missing: run solution/firmware/build.sh"]
    blob = elf.read_bytes()
    out = [f"fixtures/lock.elf does not hold the model's {name}: run solution/firmware/build.sh"
           for name, want in (("door-code table", m.code_table()), ("door-code key", m.CODE_KEY),
                              ("masked service word", m.masked_word()), ("substitution box", m.sbox()),
                              ("machine program", m.program())) if want not in blob]
    if blob[:6] != b"\x7fELF\x01\x02" or blob[18:20] != b"\x00\x08":
        out.append("fixtures/lock.elf is not a 32-bit big-endian MIPS ELF")
    for secret in (m.DOOR_CODE, m.SERVICE_WORD):
        if secret.encode() in blob:
            out.append(f"fixtures/lock.elf holds {secret!r} in the clear")
    return out


def main() -> int:
    check = "--check" in sys.argv
    stale = []
    for path, text in outputs().items():
        if not path.is_file() or path.read_text() != text:
            stale.append(f"{path.relative_to(ROOM)} is stale: run solution/blueprint.py")
            if not check:
                path.write_text(text)
    problems = (stale if check else []) + firmware_problems()
    for p in problems:
        print(p)
    if not problems:
        print("the room matches its blueprint")
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main())
