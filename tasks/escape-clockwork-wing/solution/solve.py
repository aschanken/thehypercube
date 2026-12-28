"""Escapes the clockwork wing from what the cells hold: nothing here knows a code in advance."""
import csv
import re
import subprocess
from pathlib import Path

W = Path("/workspace")


def key(hatch, code):
    subprocess.run(["python3", str(W / "cube.py"), "open", hatch, code], check=True)


# brass: the log never shows them leaving, and the roster has no record of them either; the torn page took the one
# the log never shows leaving although the roster knows they were withdrawn
roster = {r["id"]: r for r in csv.DictReader((W / "registry/roster.csv").open())}
last, last_day = {}, {}
for line in (W / "registry/transits.log").read_text().splitlines():
    m = re.match(r"day (\d+)\s+\d\d:\d\d\s+(S-\d+)\s+.* -> (.+)$", line)
    if m:
        last[m.group(2)] = m.group(3)
        last_day[m.group(2)] = int(m.group(1))
inside = [who for who, where in last.items() if where.startswith("cell") and not roster[who]["record"]]
assert len(inside) == 1, inside
who = inside[0]
torn = [w for w, where in last.items() if where.startswith("cell") and roster[w]["record"] == "withdrawn"]
assert len(torn) == 1, torn
key("brass", who[2:] + last[who].split()[1] + torn[0][2:])

# iron: every number on the frame that nothing divides, smallest first
numbers = [int(n) for n in re.findall(r"\b\d{3}\b", (W / "registry/frame.txt").read_text().split("Chalked")[0])]
honest = [n for n in numbers if all(n % d for d in range(2, int(n ** 0.5) + 1))]
assert 1 < len(honest) < len(numbers) / 4, honest
key("iron", "".join(map(str, sorted(honest))))

# steel: unlock the memo with the word on the flywheel, then do what it says with the governor
word = "".join(re.findall(r"[A-Z]", (W / "engine/flywheel.txt").read_text().split(":")[1]))
memo, i = [], 0
for c in (W / "archive/memo.txt").read_text():
    if c.isalpha():
        memo.append(chr((ord(c) - 65 - (ord(word[i % len(word)]) - 65)) % 26 + 65))
        i += 1
    else:
        memo.append(c)
memo = "".join(memo)
assert "ONE MILLION TICKS" in memo and "FIRST LETTERS" in memo, memo
plate = (W / "engine/governor.txt").read_text()
ring = plate.split("socket 0 to socket 7:")[1].split()[:8]
check = {1: plate.split("socket 0 to socket 7:")[2].split()[:8], 7: plate.split("missing tooth:")[1].split()[:8]}
for t in range(1, 1_000_001):
    if t % 7:
        ring[0], ring[1] = ring[1], ring[0]
    ring = [ring[-1]] + ring[:-1]
    ring[3], ring[6] = ring[6], ring[3]
    assert t not in check or ring == check[t], (t, ring)
key("steel", "".join(lamp[0] for lamp in ring))

# exit: the wires in the order the inspector walked, the day the roster says he came in, the day of his last line
tags = []
for cell in ("registry", "archive", "engine", "office"):
    text = (W / cell / "tag.txt").read_text()
    tags.append((int(re.search(r"TAG No\. (\d+)", text).group(1)), re.search(r"wire: (\w+)", text).group(1)))
subject = re.search(r"S-\d+", (W / "office/desk.txt").read_text()).group(0)
key("exit", "".join(wire[0] for _, wire in sorted(tags)) + f"{int(roster[subject]['entered_day']):02d}{last_day[subject]:02d}")
