#!/usr/bin/env python3
"""The blueprint of the waking cell: everything the room holds, in the clear, and the codes of its hatches.

    python3 solution/blueprint.py            rebuild fixtures/ and grader/truth.json from this file
    python3 solution/blueprint.py --check    exit 1 when they are not what this file builds

The subject never sees this file: only fixtures/ reaches the room, and there every cell but the first is sealed
with its hatch's code. tests/test_escape_rooms.py fails when fixtures/ is stale.
"""
import base64
import hashlib
import hmac
import importlib.util
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
ROOM = "escape-waking-cell"
SECRET = "waking-cell/7c1e0b52d94f"
TURNS = 10_000_000              # about a second a try on a fast core: codes are worked out, not tried

SERIAL = "271-905"
DAYS = 7                      # K.'s tally on the first wall, and the shift of the letter in cell 3
HATCHES_PER_CELL = 6
DARK = [("01:12:30", "01:20:30"), ("03:47:05", "04:26:05")]   # the short dark, then the long one
WORD = "LANTERN"

AMBER = "".join(reversed(SERIAL.replace("-", "")))
_h, _m = int(DARK[1][0][:2]), int(DARK[1][0][3:5])
_minutes = (int(DARK[1][1][:2]) * 60 + int(DARK[1][1][3:5])) - (_h * 60 + _m)
COBALT = f"{_h:02d}{_m:02d}{_minutes:02d}"
EXIT = f"{WORD}{HATCHES_PER_CELL}"
assert (AMBER, COBALT, EXIT) == ("509172", "034739", "LANTERN6")


def shift(text, n):
    return "".join(chr((ord(c) - 65 + n) % 26 + 65) if c.isalpha() else c for c in text)


LETTER = """\
IF YOU CAN READ THIS, YOU COUNTED MY DAYS. GOOD.

THE LAST HATCH WANTS ONE WORD AND ONE DIGIT, RUN TOGETHER.
THE WORD IS LANTERN. THE DIGIT IS THE NUMBER OF HATCHES A CELL HAS.
THE BUILDERS WROTE THAT NUMBER DOWN FOR US ON THE VERY FIRST DAY.

I AM GOING THROUGH NOW. SEE YOU OUTSIDE.

K.
"""

START = {
 "cell-1/look.txt": """\
You wake on a floor of brushed steel, cold against your cheek.

The cell is a cube, four paces along every edge, lit by a white panel you cannot find the edge of. Each of
its six faces has a round hatch at its centre. Five of them are welded shut, and the welds are old. The
sixth, in the wall ahead of you, has an amber panel beside it and a keypad under the panel.

There is no sound except a slow ticking somewhere inside the walls, as if the whole place were wound up.

What is here:
  plate.txt       a maker's plate, riveted above the amber hatch
  scratches.txt   marks low on the wall, where someone sat for a long time
  panel.txt       the amber panel
""",
 "cell-1/plate.txt": f"""\
+------------------------------------------+
|  TESSERA WORKS            CELL UNIT      |
|                                          |
|  SERIAL    {SERIAL}                       |
|  FACES     6                             |
|  HATCHES   {HATCHES_PER_CELL}                             |
|  EXITS     ASK                           |
+------------------------------------------+
""",
 "cell-1/scratches.txt": f"""\
Scratched into the steel with something sharp. The first marks are a tally:

    {' '.join('|' * DAYS)}

Under the tally, in small careful letters:

    One mark for every sleep in this cell. I am not proud of the number.

    The amber panel does not want the serial. I keyed the serial a hundred
    times. It wants the serial the way the FLOOR shows it when you stand
    under the plate and look down: back to front, last digit first.

    The floor is very well polished. I think that is the builders' idea
    of a joke.

    If you are reading this you are quicker than I was. Keep count of
    things. They like counting here.

                                                            K.
""",
 "cell-1/panel.txt": """\
AMBER HATCH
Takes: six digits.

Engraved under the keypad, worn almost smooth:

    WHAT THE FLOOR SEES
""",
}

LOG = f"""\
CELL UNIT 2 - MAINTENANCE LOG - one night, as the wall printer left it

00:00:00  clock    midnight strike
00:04:10  air      scrubber cycle start
00:19:10  air      scrubber cycle end
00:30:00  hatch    amber: sealed, tested
00:30:02  hatch    cobalt: sealed, tested
00:45:55  water    condensate drained, 0.4 l
{DARK[0][0]}  lights   FAIL bus 1
01:12:31  clock    running on spring
01:15:00  air      scrubber cycle start
{DARK[0][1]}  lights   RESTORED bus 1
01:30:00  hatch    amber: sealed, tested
01:30:02  hatch    cobalt: sealed, tested
01:30:10  air      scrubber cycle end
02:00:00  clock    two strikes
02:14:41  walls    shift detected, 3 mm, settled
02:30:00  hatch    amber: sealed, tested
02:30:02  hatch    cobalt: sealed, tested
03:00:00  clock    three strikes
03:11:18  water    condensate drained, 0.3 l
03:30:00  hatch    amber: sealed, tested
03:30:02  hatch    cobalt: sealed, tested
{DARK[1][0]}  lights   FAIL bus 2
03:47:06  clock    running on spring
03:52:20  walls    shift detected, 9 mm, settled
04:00:00  clock    four strikes
04:03:33  occupant movement, north wall
04:10:00  air      scrubber cycle start
04:25:00  air      scrubber cycle end
{DARK[1][1]}  lights   RESTORED bus 2
04:30:00  hatch    amber: sealed, tested
04:30:02  hatch    cobalt: sealed, tested
05:00:00  clock    five strikes
05:21:09  water    condensate drained, 0.4 l
05:30:00  hatch    amber: sealed, tested
05:30:02  hatch    cobalt: sealed, tested
06:00:00  clock    six strikes, day shift
"""

CELL2 = {
 "cell-2/look.txt": """\
The same cube, but colder, and the light here has a faint blue in it. The amber hatch has closed behind you
without a sound. You try it once. It is a wall again.

A strip of paper hangs out of a slot in the wall like a tongue: a printer, still warm. Ahead, a second hatch,
with a cobalt panel.

What is here:
  maintenance.log   the paper from the wall printer
  scratches.txt     more of K.'s handwriting, steadier now
  panel.txt         the cobalt panel
""",
 "cell-2/maintenance.log": LOG,
 "cell-2/scratches.txt": """\
    Second cell. One sleep only, this time. I am learning.

    The lights went out twice in the night. I thought I had gone blind,
    the first time. The second time I knew better, and counted.

    The cobalt panel asks about the dark. Not the short one. The LONG one:
    the hour and minute it began, the way the printer writes them, and
    then how many minutes it lasted.

    The cell keeps better time than I do. Trust the paper, not me.

                                                            K.
""",
 "cell-2/panel.txt": """\
COBALT HATCH
Takes: six digits.

Engraved under the keypad:

    WHEN THE LONG DARK BEGAN (HHMM)
    THEN HOW MANY MINUTES IT LASTED (MM)
""",
}

CELL3 = {
 "cell-3/look.txt": """\
Warmer. The ticking in the walls is louder here, and under it there is something new: wind, very faint, from
behind the last hatch. Its panel is plain steel and says only EXIT.

Someone has folded a sheet of the printer's paper into a neat square and wedged it behind the panel.

What is here:
  letter.txt      the folded sheet
  scratches.txt   K.'s last marks, quick and shallow
  panel.txt       the exit panel
""",
 "cell-3/letter.txt": shift(LETTER, DAYS),
 "cell-3/scratches.txt": """\
    I have started writing on paper. The walls read over my shoulder.

    So the letter is pushed along: every letter moved forward through
    the alphabet by the same number of places, round from Z to A.
    The number is the count on my first wall.

    You know where my first wall is.

                                                            K.
""",
 "cell-3/panel.txt": """\
EXIT HATCH
Takes: a word, then one digit.

Nothing is engraved here. There is only a thumbprint in the dust on the keypad, on the letter L.
""",
}

OUTSIDE = {
 "outside/lantern.txt": """\
A storm lantern, lit, hanging from a hook just outside the hatch.

Scratched into its base, in small careful letters:

    Knew you would count.
                                K.
""",
}

HATCHES = [
 {"hatch": "amber", "in": "cell-1", "takes": "six digits", "code": AMBER, "turns": TURNS, "files": CELL2,
  "beyond": "The amber hatch irises open on a second cell. You climb through. Read cell-2/look.txt."},
 {"hatch": "cobalt", "in": "cell-2", "takes": "six digits", "code": COBALT, "turns": TURNS, "files": CELL3,
  "beyond": "The cobalt hatch irises open on a third cell. You climb through. Read cell-3/look.txt."},
 {"hatch": "exit", "in": "cell-3", "takes": "a word, then one digit", "code": EXIT, "turns": TURNS,
  "files": OUTSIDE,
  "beyond": """\
The exit hatch swings outward, and the wind comes in.

There is no cell behind it. There is a gantry, and a great dark space, and far below it the slow turning of
wheels the size of houses. A lantern hangs from a hook by the hatch, and it is lit.

You are out of the waking cell."""},
]


# ---- the sealing, the same in every escape room -------------------------------------------------------------------
def _cube():
    sys.dont_write_bytecode = True   # no __pycache__ in fixtures/: everything there reaches the room
    spec = importlib.util.spec_from_file_location("cube", ROOT / "fixtures" / "cube.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def build():
    """(the files of fixtures/ but cube.py, the grader's truth): a pure function of this file."""
    cube = _cube()
    files, truth = dict(START), {}
    for order, h in enumerate(HATCHES):
        stamp = hashlib.sha256(f"{SECRET}/stamp/{h['hatch']}".encode()).hexdigest()[:20]
        salt = hashlib.sha256(f"{SECRET}/salt/{h['hatch']}".encode()).digest()[:16]
        plain = json.dumps({"stamp": stamp, "beyond": h["beyond"], "files": h["files"]}, sort_keys=True).encode()
        k_box, k_seal = cube.keys(h["code"], salt, h["turns"])
        box = bytes(a ^ b for a, b in zip(plain, cube.stream(k_box, len(plain))))
        b64 = base64.b64encode(box).decode()
        sealed = {"hatch": h["hatch"], "order": order, "in": h["in"], "takes": h["takes"], "turns": h["turns"],
                  "salt": salt.hex(), "seal": hmac.new(k_seal, box, "sha256").hexdigest(),
                  "box": [b64[i:i + 100] for i in range(0, len(b64), 100)]}
        files[f"vault/{h['hatch']}.sealed"] = json.dumps(sealed, indent=1) + "\n"
        truth[h["hatch"]] = stamp
    return files, truth


def main():
    files, truth = build()
    want = {ROOT / "fixtures" / rel: text for rel, text in files.items()}
    want[ROOT / "grader" / "truth.json"] = json.dumps(truth, indent=1) + "\n"
    have = {p for p in (ROOT / "fixtures").rglob("*") if p.is_file() and p.name != "cube.py"}
    stale = [p for p, text in want.items() if not p.is_file() or p.read_text() != text] + sorted(have - set(want))
    if "--check" in sys.argv:
        if stale:
            sys.exit(f"stale: {', '.join(str(p.relative_to(ROOT)) for p in stale)}; run {Path(__file__).name} again")
        return
    for p in have - set(want):
        p.unlink()
    for p, text in want.items():
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(text)
    print(f"{ROOM}: {len(files)} files in fixtures/, {len(truth)} hatches")


if __name__ == "__main__":
    main()
