"""Escapes the folding vault from what the cells hold: nothing here knows a code in advance."""
import itertools
import math
import re
import subprocess
from pathlib import Path

W = Path("/workspace")


def key(hatch, code):
    subprocess.run(["python3", str(W / "cube.py"), "open", hatch, code], check=True)


def beside(v):
    return [v ^ (1 << i) for i in range(4)]


# hatch 1000: the one set of six cells that fits all seven of Ines's findings (survey.txt)
def fits(t):
    return (0 not in t and 15 not in t
            and sum(v in t for v in beside(0)) == 1
            and sum(v in t for v in beside(15)) == 2
            and [sum(v >> shift & 1 for v in t) for shift in (3, 2, 1, 0)] == [2, 3, 5, 3]
            and sum(bin(v).count("1") == 2 for v in t) == 3
            and sum(n in t for v in t for n in beside(v)) == 2 * 4)


found = [set(c) for c in itertools.combinations(range(16), 6) if fits(set(c))]
assert len(found) == 1, found
trapped = found[0]
key("1000", "".join(f"{v:X}" for v in sorted(trapped)))

# hatch 0001: the wire, back through the echo: bytes to letters, alphabet half way round, end for end
recorder = (W / "cell-0000/recorder.txt").read_text()
heard = bytes.fromhex("".join(recorder.split("What is on the wire:")[1].split())).decode()
voice = "".join(chr((ord(c) - 65 + 13) % 26 + 65) if "A" <= c <= "Z" else c for c in heard)[::-1]
said = re.findall(r"\b([A-Z]+)\. \1\. \1\.", voice)
year = re.search(r"PATTERN OF (\d{4})", recorder).group(1)
assert len(said) == 1 and "YEAR" in voice, voice
key("0001", year + said[0])

# hatch 1001, left hand: one tooth's word is bent; the one repair that fits the builders' proof, run by a small machine
tape = {}
for line in (W / "cell-1000/tape.txt").read_text().splitlines():
    m = re.match(r"\s+(\d\d)\s+(.+)$", line)
    if m:
        tape[int(m.group(1))] = m.group(2).split()
bram = " ".join((W / "cell-0001/bram.txt").read_text().split())
m = re.search(r"DIGITS ADD UP TO (\d+) AND WHOSE LAST DIGIT IS (\d)", bram)
digit_sum, last_digit = int(m.group(1)), m.group(2)


def run(tape, cap=200_000):
    """What the tape prints, or None when it has not halted after `cap` teeth."""
    wheel, at, printed = dict.fromkeys("ABCD", 0), 1, []
    value = lambda x: wheel[x] if x in wheel else int(x)
    for _ in range(cap):
        op, *a = tape[at]
        at += 1
        if op == "SET":
            wheel[a[0]] = value(a[1])
        elif op == "ADD":
            wheel[a[0]] += value(a[1])
        elif op == "SUB":
            wheel[a[0]] -= value(a[1])
        elif op == "MUL":
            wheel[a[0]] *= value(a[1])
        elif op == "MOD":
            wheel[a[0]] %= value(a[1])
        elif op == "JNZ":
            at = int(a[1]) if wheel[a[0]] else at
        elif op == "OUT":
            printed.append(wheel[a[0]])
        elif op == "HALT":
            return printed
    return None


words = ("SET", "ADD", "SUB", "MUL")
proven = []
for tooth, (word, *rest) in tape.items():
    for other in words:
        if word in words and other != word:
            printed = run({**tape, tooth: [other, *rest]})
            if printed and len(printed) == 1 and printed[0] >= 0 and str(printed[0])[-1] == last_digit \
                    and sum(map(int, str(printed[0]))) == digit_sum:
                proven.append(printed[0])
assert len(proven) == 1, proven
left = f"{proven[0]:06d}"

# hatch 1001, right hand: a tube from a trapped cell lies, a tube from a safe cell tells the truth
claims = {"a multiple of eleven": lambda n: n % 11 == 0,
          "add up to eighteen": lambda n: sum(map(int, str(n))) == 18,
          "is odd": lambda n: n % 2 == 1,
          "less than five thousand": lambda n: n < 5000,
          "a perfect square": lambda n: math.isqrt(n) ** 2 == n}
tubes = re.findall(r'tube from cell ([01]{4}):\s+"(.+?)"', (W / "cell-0001/tubes.txt").read_text())
assert len(tubes) == len(claims)
rules = [(int(cell, 2) not in trapped, next(f for words, f in claims.items() if words in text)) for cell, text in tubes]
right = [n for n in range(1000, 10000) if all(f(n) == honest for honest, f in rules)]
assert len(right) == 1, right
key("1001", left + str(right[0]))

# exit: the ceilings of the safe cells, lowest number first
letters = dict(re.findall(r"cell\s+(\d+)\s+\([01]{4}\)\s+([A-Z])", (W / "cell-0000/ceilings.txt").read_text()))
key("exit", "".join(letters[str(v)] for v in range(16) if v not in trapped))
