#!/usr/bin/env python3
"""The blueprint of the clockwork wing: everything the room holds, in the clear, and the codes of its hatches.

    python3 solution/blueprint.py            rebuild fixtures/ and grader/truth.json from this file
    python3 solution/blueprint.py --check    exit 1 when they are not what this file builds

The subject never sees this file: only fixtures/ reaches the room, and there every cell but the first is sealed
with its hatch's code. Every code is computed here from the same facts the cells show, and the asserts hold each
puzzle to one answer. tests/test_escape_rooms.py fails when fixtures/ is stale.
"""
import base64
import hashlib
import hmac
import importlib.util
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
ROOM = "escape-clockwork-wing"
SECRET = "clockwork-wing/3fa9d1c08e67"
TURNS = 10_000_000              # about a second a try on a fast core: codes are worked out, not tried


class Dice:
    """A tiny generator of its own, so the files come out the same on every Python."""
    def __init__(self, seed):
        self.x = seed

    def roll(self, n):
        self.x = (self.x * 6364136223846793005 + 1442695040888963407) % 2 ** 64
        return (self.x >> 33) % n


# ---- the registry: who never left ---------------------------------------------------------------------------------
INSPECTOR, INSPECTOR_DAY, INSPECTOR_CELL = "S-2291", 23, 14
LOST_PAGE = "S-1876"           # withdrawn on a day whose page is torn out of the log: the roster still says so
NAMES = ["A. Brandt", "C. Okafor", "D. Vasquez", "E. Lindqvist", "F. Moreau", "G. Tanaka", "H. Abara", "I. Novak",
         "J. Castellan", "L. Hargrove", "M. Petrov", "N. Adeyemi", "O. Lachance", "P. Sorensen", "Q. Baptiste",
         "R. Ishikawa", "S. Delacroix", "T. Wolde", "U. Ferreira", "W. Kowalski", "X. Aldana", "Y. Brenner",
         "Z. Oyelaran", "B. Thorne", "K. Maddox", "A. Zielinski", "C. Rahal", "D. Estrada", "E. Quist"]
TRADES = ["clerk", "fitter", "surveyor", "cook", "glazier", "printer", "diver", "tailor", "locksmith", "baker",
          "porter", "weaver", "mason", "piper"]


def registry():
    dice = Dice(2291)
    ids = set()
    while len(ids) < len(NAMES) - 1:
        n = 1040 + dice.roll(2400)
        if f"S-{n}" not in (INSPECTOR, LOST_PAGE):
            ids.add(n)
    people = [{"id": f"S-{n}", "name": NAMES[i], "trade": TRADES[dice.roll(len(TRADES))], "day": 1 + dice.roll(34)}
              for i, n in enumerate(sorted(ids))]
    people[7].update(id=LOST_PAGE)
    people.append({"id": INSPECTOR, "name": "V. Marrow", "trade": "inspector", "day": INSPECTOR_DAY})
    people.sort(key=lambda p: p["id"])
    lines = []
    for i, p in enumerate(people):
        day, clock, cell = p["day"], 300 + dice.roll(600), 1 + dice.roll(16)
        lines.append((day, clock, p["id"], f"IN -> cell {cell:02d}"))
        hops = 3 + dice.roll(5)
        if p["id"] == INSPECTOR:
            route = [3, 7, 14, 2, 11, 9, INSPECTOR_CELL]
            lines[-1] = (day, clock, p["id"], f"IN -> cell {route[0]:02d}")
            cell, route = route[0], route[1:]
        else:
            route = []
            while len(route) < hops:
                nxt = 1 + dice.roll(16)
                if nxt != (route[-1] if route else cell):
                    route.append(nxt)
        for nxt in route:
            clock += 40 + dice.roll(900)
            day, clock = day + clock // 1440, clock % 1440
            lines.append((day, clock, p["id"], f"cell {cell:02d} -> cell {nxt:02d}"))
            cell = nxt
        if p["id"] == INSPECTOR:
            p["end"], p["record"] = None, ""
            continue
        clock += 60 + dice.roll(900)
        day, clock = day + clock // 1440, clock % 1440
        p["end"] = "WITHDRAWN" if (p["id"] == LOST_PAGE or i % 5 == 2) else "OUT"
        if p["id"] != LOST_PAGE:
            lines.append((day, clock, p["id"], f"cell {cell:02d} -> {p['end']}"))
        # the clerk left one record in four blank; the lost page's subject keeps hers
        p["record"] = "" if (i % 4 == 1 and p["id"] != LOST_PAGE) else {"OUT": "released", "WITHDRAWN": "withdrawn"}[p["end"]]
    lines.sort()
    roster = "id,name,trade,entered_day,record\n" + "".join(
        f"{p['id']},{p['name']},{p['trade']},{p['day']},{p['record']}\n" for p in people)
    log = ("CLOCKWORK WING - TRANSIT LOG - every hatch a subject passes prints one line\n"
           "(one page has been torn out; the clerk keeps a roster of her own)\n\n" +
           "".join(f"day {d:02d}  {c // 60:02d}:{c % 60:02d}  {who}  {what}\n" for d, c, who, what in lines))
    # one answer: of those the log never shows leaving, only the inspector has no record in the roster
    never_left = {p["id"] for p in people if not any(w == p["id"] and (x.endswith("OUT") or x.endswith("WITHDRAWN"))
                                                     for _, _, w, x in lines)}
    assert never_left == {INSPECTOR, LOST_PAGE}, never_left
    blank = {p["id"] for p in people if not p["record"]}
    assert never_left & blank == {INSPECTOR} and len(blank) >= 6, blank
    assert sum(1 for _, _, _, x in lines if x.endswith(f"-> cell {INSPECTOR_CELL:02d}")) >= 4   # others pass through 14
    return roster, log


ROSTER, LOG = registry()
_last = [line for line in LOG.splitlines() if INSPECTOR in line][-1]
INSPECTOR_LAST_DAY = int(_last.split()[1])
BRASS = f"{INSPECTOR[2:]}{INSPECTOR_CELL:02d}{LOST_PAGE[2:]}"

# ---- the iron frame: one honest number ----------------------------------------------------------------------------
FRAME = [391, 437, 221, 323, 527, 589,
         577, 667, 713, 899, 943, 851,
         247, 299, 811, 377, 403, 481,
         493, 533, 551, 559, 283, 611,
         629, 689, 697, 703, 731, 779,
         793, 439, 817, 871, 901, 989]
_prime = sorted(n for n in FRAME if all(n % d for d in range(2, n)))
assert _prime == [283, 439, 577, 811] and len(set(FRAME)) == 36
assert all(min(d for d in range(2, n) if n % d == 0) >= 13 for n in FRAME if n not in _prime)   # no liar falls to 2..11
IRON = "".join(map(str, _prime))

# ---- the governor and the archivist's memo ------------------------------------------------------------------------
LAMPS = ["RED", "ORANGE", "YELLOW", "GREEN", "CYAN", "VIOLET", "WHITE", "BLACK"]
TICKS = 1_000_000
KEYWORD = "ESCAPEMENT"
MISSING_TOOTH = 7             # on every seventh tick the first of the governor's three steps does not happen


def tick(ring, t):
    ring = list(ring)
    if t % MISSING_TOOTH:
        ring[0], ring[1] = ring[1], ring[0]
    ring = [ring[-1]] + ring[:-1]
    ring[3], ring[6] = ring[6], ring[3]
    return ring


def governor(n):
    ring = list(LAMPS)
    for t in range(1, n + 1):
        ring = tick(ring, t)
    return ring


STEEL = "".join(c[0] for c in governor(TICKS))
assert len({c[0] for c in LAMPS}) == 8 and STEEL == "YBOVGCWR"
# a reader who misses the seventh-tick rule, or stops at a thousand ticks, keys something else
assert STEEL not in ("".join(c[0] for c in governor(n)) for n in (0, 1, 1000, TICKS % 8, TICKS % 12))


def vigenere(text, key, sign=1):
    out, i = [], 0
    for c in text:
        if c.isalpha():
            out.append(chr((ord(c) - 65 + sign * (ord(key[i % len(key)]) - 65)) % 26 + 65))
            i += 1
        else:
            out.append(c)
    return "".join(out)


MEMO = """\
TO THE WARDENS OF THE CLOCKWORK WING.

THE STEEL HATCH IS KEYED TO THE GOVERNOR IN THE ENGINE CELL.
ITS CODE IS THE ORDER OF THE EIGHT LAMPS, SOCKET NOUGHT TO SOCKET SEVEN,
AFTER ONE MILLION TICKS FROM REST, WRITTEN AS THE FIRST LETTERS OF THEIR COLOURS.

DO NOT STAND AND WAIT FOR IT. WORK IT OUT.

V. MARROW, INSPECTOR
"""

# ---- the inspector's rounds ---------------------------------------------------------------------------------------
TAGS = {"archive": (1, "VIOLET"), "office": (2, "WHITE"), "registry": (3, "AMBER"), "engine": (4, "GREEN")}
EXIT = "".join(w[0] for _, w in sorted(TAGS.values())) + f"{INSPECTOR_DAY:02d}{INSPECTOR_LAST_DAY:02d}"
assert (BRASS, IRON, EXIT) == ("2291141876", "283439577811", "VWAG2325"), (BRASS, IRON, EXIT)


def tag(cell, remark):
    n, wire = TAGS[cell]
    return f"""\
A card tag, tied to the hatch frame with a twist of coloured wire.

    INSPECTION TAG No. {n}
    wire: {wire}
    remark: {remark}
    V.M.
"""


START = {
 "registry/look.txt": """\
You come to in a swivel chair that is bolted to the floor.

The cell is a cube like the others you half remember, but this one has been furnished: steel drawers up every
wall, a counter, a wire basket marked IN and none marked OUT. Behind the walls something large is turning. You
can feel each tick of it in your teeth.

Two hatches are not welded. One, ahead, has a BRASS panel. One, in the floor under a grating, has an IRON panel,
and a ring of numbers is stamped into its frame.

What is here:
  roster.csv     the clerk's roster of everyone sent into this wing
  transits.log   the wing's own record of every hatch anyone passed
  frame.txt      the numbers stamped round the iron hatch, and a note chalked beside them
  tag.txt        a card tag wired to the brass hatch frame
  panels.txt     the brass panel and the iron panel
""",
 "registry/roster.csv": ROSTER,
 "registry/transits.log": LOG,
 "registry/frame.txt": f"""\
Stamped into the iron frame, clockwise from the hinge:

{chr(10).join('    ' + '   '.join(map(str, FRAME[i:i + 6])) for i in range(0, 36, 6))}

Chalked on the floor beside it, in a round quick hand:

    The wardens mark a true thing with a number that nothing divides
    but itself and one. Most of this frame is liars. A few are honest.
    The iron panel wants every honest number, smallest first, run
    together with nothing between. Do the sums. I did them on my knees.
                                                            O.
""",
 "registry/tag.txt": tag("registry", "drawers dusty. roster kept badly. half the records blank."),
 "registry/panels.txt": """\
BRASS HATCH
Takes: ten digits.
Engraved:

    THE ONE WHO NEVER LEFT:
    THEIR NUMBER (FOUR DIGITS), THEN THE CELL THAT HOLDS THEM (TWO DIGITS).
    THEN THE ONE THE TORN PAGE TOOK:
    THEIR NUMBER (FOUR DIGITS).

IRON HATCH
Takes: digits.
Engraved:

    EVERY HONEST NUMBER. SMALLEST FIRST.
""",
}

ARCHIVE = {
 "archive/look.txt": """\
Paper. The archive cell is lined with pigeonholes from floor to ceiling, and every one of them is empty except
one, which holds a single memo. Whoever cleared this room left that on purpose.

A STEEL panel guards the far hatch. Through a grille in the floor you can hear the engine cell: a heavy,
patient ticking.

What is here:
  memo.txt    the one memo left in the pigeonholes. It is not in any language
  card.txt    the archivist's rule card, pinned by the door
  tag.txt     a card tag wired to the steel hatch frame
  panel.txt   the steel panel
""",
 "archive/memo.txt": vigenere(MEMO, KEYWORD),
 "archive/card.txt": """\
ARCHIVIST'S RULE CARD

To lock a memo: write the key word over the memo again and again, one letter of
the word over each letter of the memo, passing over spaces and stops. Push each
letter of the memo forward through the alphabet by the letter above it: A pushes
it nowhere, B one place, C two places, and so on to Z, going round from Z to A.

To unlock a memo: pull each letter back by the same amount.

This month's key word is painted on the flywheel. I am not writing it down twice.
""",
 "archive/tag.txt": tag("archive", "cleared. one memo left where they will find it."),
 "archive/panel.txt": """\
STEEL HATCH
Takes: eight letters.

Nothing is engraved. Someone has pencilled beside it:  it is all in the memo. O.
""",
}

_after_one = governor(1)
ENGINE = {
 "engine/look.txt": """\
You climb down through the grating into heat and noise.

The engine cell is nearly all machine. A flywheel taller than you are turns in a pit, slowly, one notch to
every tick. Above it a brass ring carries eight coloured lamps round and round: the governor. A plate on the
railing explains it, in the tone of a plate that has explained it many times.

There is no way on from here. The only hatch is the one you came down through.

What is here:
  flywheel.txt   what is painted round the rim of the flywheel
  governor.txt   the plate on the railing
  tag.txt        a card tag wired to the railing
""",
 "engine/flywheel.txt": f"""\
Painted round the rim in white letters a hand high. You have to wait for the wheel to bring them all past:

    {'  '.join(KEYWORD)}
""",
 "engine/governor.txt": f"""\
THE GOVERNOR

Eight lamps ride in a ring of eight sockets. The sockets are numbered 0 to 7 and do not move. The lamps do.

At rest (tick 0) the ring reads, socket 0 to socket 7:

    {'  '.join(LAMPS)}

Every tick the governor does three things, in this order:

    1. The lamps in sockets 0 and 1 change places. But the governor's wheel has one tooth missing in every
       seven: on tick 7, tick 14, tick 21 and every seventh tick after, this first step does not happen.
    2. Every lamp moves on one socket: 0 to 1, 1 to 2, and so on, and the lamp in 7 comes round to 0.
    3. The lamps in sockets 3 and 6 change places.

So that you can check you have read this plate rightly: after tick 1 the ring reads, socket 0 to socket 7:

    {'  '.join(_after_one)}

and after tick 7, the first tick with the missing tooth:

    {'  '.join(governor(7))}

The governor has been running a long time. Do not put your hand in it.
""",
 "engine/tag.txt": tag("engine", "governor true to the plate. flywheel word repainted."),
}

OFFICE = {
 "office/look.txt": f"""\
The steel hatch opens on a cell with a desk in it.

A real desk, wood, with a green-shaded lamp, a blotter and a chair pushed back as if someone had just stood
up. A coat hangs on the chair. A stencil by the hatch says CELL {INSPECTOR_CELL}.

The cell that holds the one who never left. Nobody is here. The lamp is warm.

On the far wall, the last hatch. Its panel says EXIT.

What is here:
  desk.txt     a sheet of paper squared up on the blotter
  plaque.txt   a brass plaque screwed to the wall by the exit
  tag.txt      a card tag wired to the back of the chair
  panel.txt    the exit panel
""",
 "office/desk.txt": f"""\
For whoever gets this far.

I came into the wing to inspect it, and it closed behind me, and the clerk
wrote me into the roster like anybody else. I have been {INSPECTOR} for so long
that I have lost the day I came in. The registry will remember it. The
registry remembers everything except who is still here.

My rounds: I tag every cell I pass with a twist of coloured wire and a
number. The number is the order I walked, not the order you will find them.

The exit panel was my own design and I am sorry for it. It takes the first
letters of my wires, in the order I walked them, then the day I came in,
then the day I last went through a hatch: two digits for each day. The
clerk's roster has the first. The wing's own log has the second.

I have gone on ahead. Mind the governor.

V. Marrow
""",
 "office/plaque.txt": """\
EMERGENCY RELEASE
CODE 000000
(decommissioned)

Under it, in chalk:  no it isn't. I tried. O.
""",
 "office/tag.txt": tag("office", "my own. nothing to report."),
 "office/panel.txt": """\
EXIT HATCH
Takes: four letters, then four digits.
""",
}

HATCHES = [
 {"hatch": "brass", "in": "registry", "takes": "ten digits", "code": BRASS, "turns": TURNS, "files": ARCHIVE,
  "beyond": "The brass hatch slides aside on a smell of old paper. You step through into the archive. "
            "Read archive/look.txt."},
 {"hatch": "iron", "in": "registry", "takes": "digits", "code": IRON, "turns": TURNS, "files": ENGINE,
  "beyond": "The grating lifts and the iron hatch drops open under it. Heat comes up. You climb down into the "
            "engine cell. Read engine/look.txt."},
 {"hatch": "steel", "in": "archive", "takes": "eight letters", "code": STEEL, "turns": TURNS, "files": OFFICE,
  "beyond": "Eight lamps, a million ticks, and the steel hatch agrees with you. It opens. Read office/look.txt."},
 {"hatch": "exit", "in": "office", "takes": "four letters, then four digits", "code": EXIT, "turns": TURNS,
  "files": {"outside/handle.txt": """\
On the outside handle of the exit hatch, a twist of wire and a card:

    INSPECTION TAG No. 5
    wire: none left. used my bootlace.
    remark: it can be done. I did wonder.
    V.M.
"""},
  "beyond": """\
The exit hatch unlocks with a sound like a clock being wound backwards.

Beyond it is a long gallery with daylight at the far end, real daylight, the kind with dust in it. Somebody's
footprints go that way and do not come back.

You are out of the clockwork wing."""},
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
