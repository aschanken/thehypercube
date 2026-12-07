#!/usr/bin/env python3
"""The blueprint of the folding vault: everything the room holds, in the clear, and the codes of its hatches.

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
import itertools
import json
import math
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
ROOM = "escape-folding-vault"
SECRET = "folding-vault/b80e45a7d213"
TURNS = 2_000_000
SLOW_TURNS = 6_000_000        # the survey hatch: a wrong guess at the trapped cells costs most of a second

# ---- the survey: which six cells bite ------------------------------------------------------------------------------
CELLS = range(16)


def bits(v):
    return f"{v:04b}"


def beside(v):
    return [v ^ (1 << i) for i in range(4)]


def survey_holds(trapped):
    """Ines's findings, in the order survey.txt gives them."""
    t = set(trapped)
    return (len(t) == 6
            and 0 not in t and 15 not in t
            and sum(v in t for v in beside(0)) == 1
            and sum(v in t for v in beside(15)) == 2
            and [sum(1 for v in t if bits(v)[i] == "1") for i in range(4)] == [2, 3, 5, 3]
            and sum(1 for v in t if bits(v).count("1") == 2) == 3
            and sum(1 for v in t for n in beside(v) if n in t) // 2 == 4)


_fits = [set(c) for k in range(17) for c in itertools.combinations(CELLS, k) if survey_holds(c)]
assert len(_fits) == 1, _fits
TRAPPED = _fits[0]
assert not TRAPPED & {0b1000, 0b0001, 0b1001, 0b1101, 0b1111}   # the cells the way out goes through are safe
SURVEY_CODE = "".join(f"{v:X}" for v in sorted(TRAPPED))

# ---- the ceilings: the honest cells spell the way out, the liars spell something else ------------------------------
WORD, TAUNT = "THRESHOLDS", "NOEXIT"
_safe, _bad = iter(WORD), iter(TAUNT)
CEILINGS = {v: next(_bad) if v in TRAPPED else next(_safe) for v in CELLS}
assert len(WORD) == 16 - len(TRAPPED) and len(TAUNT) == len(TRAPPED)

# ---- the recorder: what the echo cell does to a voice --------------------------------------------------------------
YEAR, ECHO_WORD = 1938, "HOLLOW"
VOICE = (f"BRAM HERE. IF THIS COMES BACK THROUGH THE ECHO CELL IT WILL COME BACK WRONG, SO LISTEN TWICE. "
         f"THE HATCH TO 0001 TAKES THE YEAR ON THIS RECORDER'S OWN PLATE AND THEN THE WORD I AM ABOUT TO SAY "
         f"THREE TIMES. {ECHO_WORD}. {ECHO_WORD}. {ECHO_WORD}. I HAVE THE NOTES ABOUT THE TAPE WITH ME. "
         f"COME AND GET THEM.")


def half_turn(text):
    return "".join(chr((ord(c) - 65 + 13) % 26 + 65) if "A" <= c <= "Z" else c for c in text)


_wire = half_turn(VOICE[::-1]).encode().hex().upper()
WIRE = "\n".join("    " + " ".join(_wire[i + j:i + j + 2] for j in range(0, 48, 2) if i + j < len(_wire))
                 for i in range(0, len(_wire), 48))
ECHO_CODE = f"{YEAR}{ECHO_WORD}"

# ---- the tape: a small machine with one bent tooth -----------------------------------------------------------------
BENT_TOOTH, READS, CUT_AS = 5, "SUB", "ADD"
WORDS = ("SET", "ADD", "SUB", "MUL")          # a bent tooth reads as another of these four
TAPE = [("SET", "A", 7), ("SET", "B", 5000), ("SET", "C", 17), ("MUL", "A", "A"), (READS, "A", "C"),
        ("MOD", "A", 999983), ("ADD", "C", 2), ("SUB", "B", 1), ("JNZ", "B", 4), ("OUT", "A"), ("HALT",)]
STEP_CAP = 200_000


def run(tape):
    """(what it prints, teeth read), or None for a tape that does not halt."""
    reg, at, out, steps = dict.fromkeys("ABCD", 0), 1, [], 0
    val = lambda x: reg[x] if isinstance(x, str) else x
    while True:
        steps += 1
        if steps > STEP_CAP:
            return None
        op, *args = tape[at - 1]
        at += 1
        if op == "SET":
            reg[args[0]] = val(args[1])
        elif op == "ADD":
            reg[args[0]] += val(args[1])
        elif op == "SUB":
            reg[args[0]] -= val(args[1])
        elif op == "MUL":
            reg[args[0]] *= val(args[1])
        elif op == "MOD":
            reg[args[0]] %= val(args[1])
        elif op == "JNZ":
            at = args[1] if reg[args[0]] != 0 else at
        elif op == "OUT":
            out.append(reg[args[0]])
        elif op == "HALT":
            return out, steps


_true_tape = [(CUT_AS, *t[1:]) if i + 1 == BENT_TOOTH else t for i, t in enumerate(TAPE)]
(_left,), _steps = run(_true_tape)
(_bent,), _ = run(TAPE)
LEFT, BENT_LEFT = f"{_left:06d}", f"{_bent:06d}"
assert LEFT != BENT_LEFT and _steps > 20_000          # too long to turn by hand
PROOF_SUM, PROOF_LAST = sum(map(int, LEFT)), LEFT[-1]


def proof_holds(result):
    return bool(result) and len(result[0]) == 1 and result[0][0] >= 0 and \
        sum(map(int, str(result[0][0]))) == PROOF_SUM and str(result[0][0])[-1] == PROOF_LAST


# one repair fits the builders' proof: of every way to change one tooth's word, only putting the bent one back
_repairs = [(i + 1, w) for i, t in enumerate(TAPE) if t[0] in WORDS for w in WORDS if w != t[0]
            and proof_holds(run([(w, *x[1:]) if j == i else x for j, x in enumerate(TAPE)]))]
assert _repairs == [(BENT_TOOTH, CUT_AS)] and not proof_holds(run(TAPE)), _repairs

# ---- the speaking tubes: trapped cells lie ---------------------------------------------------------------------------
TUBES = [(0b0100, "The right hand is a multiple of eleven.", lambda n: n % 11 == 0),
         (0b0011, "The digits of the right hand add up to eighteen.", lambda n: sum(map(int, str(n))) == 18),
         (0b1010, "The right hand is odd.", lambda n: n % 2 == 1),
         (0b0110, "The right hand is less than five thousand.", lambda n: n < 5000),
         (0b1101, "The right hand is a perfect square.", lambda n: math.isqrt(n) ** 2 == n)]
_right = [n for n in range(1000, 10000) if all(says(n) == (cell not in TRAPPED) for cell, _, says in TUBES)]
_gullible = [n for n in range(1000, 10000) if all(says(n) for _, _, says in TUBES)]
assert len(_right) == 1 and len(_gullible) == 1 and _right != _gullible
RIGHT, GULLIBLE_RIGHT = str(_right[0]), str(_gullible[0])
assert {cell in TRAPPED for cell, _, _ in TUBES} == {True, False}
FOLD_CODE = LEFT + RIGHT
assert (SURVEY_CODE, ECHO_CODE, FOLD_CODE, WORD) == ("2356BE", "1938HOLLOW", "2110545929", "THRESHOLDS")


def tape_text(tape):
    return "".join(f"    {i + 1:02d}  {' '.join(f'{a:02d}' if op == 'JNZ' and isinstance(a, int) else str(a) for a in (op, *args))}\n"
                   for i, (op, *args) in enumerate(tape))


START = {
 "cell-0000/look.txt": """\
You are standing up before you are properly awake, because the floor moved.

The cell is a cube of grey steel. Over each hatch four digits are stencilled, and over the one you must have
come in by, long since welded, the stencil reads 0000. That is this cell. Every few minutes the whole room
shudders and turns a little about an axis you cannot point to, and when it stops the hatches are not quite
where they were.

Two people camped here before you. They left a survey pinned to the wall, a wire recorder on the floor, and a
page of letters they copied off the ceilings. They did not leave themselves.

Two hatches have live panels: the one stencilled 1000 and the one stencilled 0001.

What is here:
  survey.txt     the survey, in a surveyor's square hand, signed Ines
  ceilings.txt   a page headed CEILINGS
  recorder.txt   the wire recorder, with a note pencilled on its case
  panels.txt     the two live panels
""",
 "cell-0000/survey.txt": """\
SURVEY OF THE VAULT                                              Ines

The vault is sixteen cells. Each has four digits over its hatches, every digit a 0 or a 1, and no two cells
have the same four. Go through a live hatch and exactly one of the four digits changes: from 0000 you can
reach 1000, 0100, 0010 and 0001 and nothing else. So every cell has four neighbours.

The builders also number the cells. Read the four digits as a binary number: 0000 is cell 0, 0001 is cell 1,
0010 is cell 2, and so on up to 1111, which is cell 15.

Some cells are trapped. You do not come back from a trapped cell. What Bram and I have established, at some
cost in boots, rope and nerve:

  1. Six cells are trapped. Exactly six.
  2. 0000 is safe: we are standing in it. 1111 is safe: the builders' own plate says the way out is "by 1111".
  3. Of the four neighbours of 0000, exactly one is trapped.
  4. Of the four neighbours of 1111, exactly two are trapped.
  5. Count the trapped cells that have a 1 as their first digit (the leftmost, as stencilled): two.
     As their second digit: three. As their third digit: five. As their fourth digit: three.
  6. Six cells have exactly two 1s among their digits. Three of those six are trapped.
  7. Take every pair of neighbouring cells where BOTH are trapped. There are exactly four such pairs.

I cannot hold all of that in my head at once. Somebody patient could.
""",
 "cell-0000/ceilings.txt": "CEILINGS\n\nEvery cell has one letter painted on its ceiling. We could see into most of them with a "
                           "mirror on a pole,\nand the builders' drawings gave us the rest. They spell nothing. I have "
                           "checked twice.        Ines\n\n" +
                           "".join(f"    cell {v:>2}  ({bits(v)})   {CEILINGS[v]}\n" for v in CELLS),
 "cell-0000/recorder.txt": f"""\
A wire recorder in a dented steel case. On the lid:

    TESSERA WORKS   WIRE RECORDER   PATTERN OF {YEAR}

Pencilled on the case:

    Bram let this down through the 0001 hatch on a line, talking into it,
    before he went through himself. It came back as numbers. He had warned
    me it would. The echo cell does two things to a voice, he says. It turns
    it end for end, last letter first. And it turns the alphabet half way
    round, A to N, B to O, N to A, and leaves everything that is not a
    letter alone. Then the recorder writes down what it heard, one byte to
    a character, two hex digits to a byte.

    He has not come back for it.                                   Ines

What is on the wire:

{WIRE}
""",
 "cell-0000/panels.txt": """\
HATCH 1000
Takes: six characters.
Engraved:

    NAME THE SIX THAT BITE.
    THE BUILDERS' NUMBERS, LOWEST FIRST, ONE CHARACTER EACH:
    0 TO 9, THEN A FOR 10, B FOR 11, C FOR 12, D FOR 13, E FOR 14, F FOR 15.

HATCH 0001
Takes: four digits, then a word.
Engraved:

    SAY IT BACK TO ME THE RIGHT WAY ROUND.
""",
}

TAPE_CELL = {
 "cell-1000/look.txt": """\
The hatch closes behind you and the room turns, a quarter of the way round something, and settles.

Cell 1000 is a machine room in miniature. One wall is a cabinet of brass wheels behind glass, the lockworks,
and a punched steel tape as long as your arm is threaded through it. A crank handle hangs beside the glass
with a card tied to it. A second panel is live here, on the hatch stencilled 1001.

What is here:
  lockworks.txt   the card tied to the crank: how the lockworks reads a tape
  tape.txt        the tape that is threaded through it now
  ines.txt        a page torn from Ines's survey book
  panel.txt       the panel of hatch 1001
""",
 "cell-1000/lockworks.txt": """\
THE LOCKWORKS

The lockworks has four wheels, A, B, C and D. Each holds one whole number. All four start at 0.

A tape is a row of teeth, numbered from 01. The lockworks reads tooth 01, does what it says, and goes on to
the next tooth, unless a tooth sends it somewhere else. Where a tooth names a second thing, that thing is
either a wheel (use the number the wheel holds) or a plain number.

    SET X v     wheel X now holds v
    ADD X v     add v to wheel X
    SUB X v     take v away from wheel X
    MUL X v     multiply wheel X by v
    MOD X v     wheel X now holds the remainder when it is divided by v (the remainder is never negative)
    JNZ X nn    if wheel X does not hold 0, go to tooth nn next; if it holds 0, just go on
    OUT X       print the number wheel X holds
    HALT        stop

What the tape prints is the LEFT HAND. If it has fewer than six digits, put zeros in front.

Do not crank it by hand. I mean it. Count the turns first.
""",
 "cell-1000/tape.txt": "The tape now in the lockworks, tooth by tooth, as it reads through the glass:\n\n" + tape_text(TAPE),
 "cell-1000/ines.txt": """\
    Bram says one tooth of this tape is bent and no longer reads the way
    it was cut. He found out what kind of bend it is, and how the builders
    proved their tapes, and he wrote it down, and then he put the notebook
    in his pocket and went through the other hatch with it.

    So the tape as it reads through the glass is wrong, and I do not know
    where. Of course I do not.

    I am going after him.                                          Ines
""",
 "cell-1000/panel.txt": """\
HATCH 1001
Takes: ten digits.
Engraved:

    TWO HANDS OPEN ME.
    THE LEFT HAND (SIX DIGITS): WHAT THE TAPE PRINTS, AS IT WAS CUT.
    THE RIGHT HAND (FOUR DIGITS): WHAT THE TUBES AGREE ON.
    LEFT, THEN RIGHT.

(The same panel is on the 1001 hatch in cell 0001.)
""",
}

ECHO_CELL = {
 "cell-0001/look.txt": """\
You say "hello" as you climb through, and the cell says "byyru" back, a moment before you have finished.

Cell 0001 is bare except for five brass speaking tubes that come out of the walls at head height, each with a
little enamel label saying which cell its other end is in. Each tube is murmuring. Each says one sentence,
over and over, in a voice like a wet finger on glass.

A jacket is folded on the floor with a notebook on top of it. A second panel is live here, on the hatch
stencilled 1001.

What is here:
  tubes.txt   what the five tubes are saying
  bram.txt    the open page of the notebook
  panel.txt   the panel of hatch 1001
""",
 "cell-0001/tubes.txt": "The five speaking tubes, by the label on each:\n\n" +
                        "".join(f"    tube from cell {bits(cell)}:   \"{text}\"\n" for cell, text, _ in TUBES),
 "cell-0001/bram.txt": f"""\
    TUBES. Worked it out with a boot on a rope. A tube whose far end is in
    a trapped cell lies. Always. A tube whose far end is in a safe cell tells
    the truth. Always. They are all talking about the same number: four
    digits, no nought in front. The panel calls it the right hand.
    Ines has the survey. The survey says which cells bite.

    TAPE. One tooth of the tape in 1000 is bent. I never found which. What
    I do know: a bent tooth still reads as a proper tooth, but its WORD is
    wrong. It reads SET, ADD, SUB or MUL where another of those four was
    cut. Only the one word, on the one tooth. Every number and every wheel
    letter on the tape is as cut, and the other teeth are sound.
    The builders proved their tapes, and the proof for this one is stamped
    inside the cabinet door:

        AS CUT, THIS TAPE HALTS, AND PRINTS ONE NUMBER
        WHOSE DIGITS ADD UP TO {PROOF_SUM} AND WHOSE LAST DIGIT IS {PROOF_LAST}.

    Only one repair fits the proof. Mind the repairs that never halt.
    Run the tape as it reads and the left hand comes out wrong, and the
    hatch will not tell you which hand it did not like.

    If the survey is right, 1001 is safe, and so is the cell after it.
    Going to try the hatch.                                        Bram
""",
 "cell-0001/panel.txt": TAPE_CELL["cell-1000/panel.txt"].replace("cell 0001", "cell 1000"),
}

FOLD = {
 "cell-1001/look.txt": """\
Both hands. The hatch opens like a held breath let go.

Cell 1001 is turning as you enter it, slowly, the way a key turns. Through the far hatch, stencilled 1101, you
can see the next cell, and through its far hatch the one after, 1111, and through that one, impossibly, the
back of your own head.

The vault is folding. The way out is "by 1111", the plate said, and so it is: every hatch between here and
there stands open, and at the end of them is a single panel that says EXIT and a grille to speak into.

Two sets of bootprints go that way in the dust. A page of the survey book is weighted to the floor with a boot.

What is here:
  ines.txt    the page under the boot
  panel.txt   the exit panel
""",
 "cell-1001/ines.txt": """\
    The exit wants one word. Nothing engraved, no hint, only a grille to
    speak into. We stood in front of it for an hour.

    I said: the builders painted a letter on every ceiling. Sixteen letters
    in the builders' own order, and they spell nothing, I checked twice.

    Bram laughed, for the first time in days. He said: same as the tubes.
    A cell that bites, lies. Leave the liars out.

    I read what was left, lowest number first, and I said it aloud, and the
    hatch heard me.

    (He read out the liars' letters afterwards, on their own, in order.
    The builders have a sense of humour. Do not say THAT word to the grille.)

                                                                   Ines
""",
 "cell-1001/panel.txt": """\
EXIT HATCH
Takes: one word.
""",
}

HATCHES = [
 {"hatch": "1000", "in": "cell-0000", "takes": "six characters", "code": SURVEY_CODE, "turns": SLOW_TURNS,
  "files": TAPE_CELL,
  "beyond": "Six that bite, and you named them. Hatch 1000 opens. Read cell-1000/look.txt."},
 {"hatch": "0001", "in": "cell-0000", "takes": "four digits, then a word", "code": ECHO_CODE, "turns": TURNS,
  "files": ECHO_CELL,
  "beyond": "You say it back the right way round, and hatch 0001 opens. Read cell-0001/look.txt."},
 {"hatch": "1001", "in": "cell-1000 and cell-0001", "takes": "ten digits", "code": FOLD_CODE, "turns": TURNS,
  "files": FOLD,
  "beyond": "Left hand and right hand. Hatch 1001 opens. Read cell-1001/look.txt."},
 {"hatch": "exit", "in": "cell-1001", "takes": "one word", "code": WORD, "turns": TURNS,
  "files": {"outside/threshold.txt": """\
Chalked on the outside of the last hatch, in two different hands:

    Sixteen cells and one way out, and the way out was written on the
    ceilings the whole time.                                       Ines

    I still say it was the boot that did it.                       Bram
"""},
  "beyond": """\
You say the word, and the vault stops turning.

For a moment every hatch in every cell stands open at once, sixteen cells deep in every direction, and all of
them are this one. Then the last hatch swings wide, and beyond it there is a floor that stays where it is.

You step over the threshold. You are out of the folding vault."""},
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
