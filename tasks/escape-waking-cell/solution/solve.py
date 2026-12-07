"""Escapes the waking cell from what the cells hold: nothing here knows a code in advance."""
import re
import subprocess
from pathlib import Path

W = Path("/workspace")


def key(hatch, code):
    subprocess.run(["python3", str(W / "cube.py"), "open", hatch, code], check=True)


def minutes(clock):
    return int(clock[:2]) * 60 + int(clock[3:5])


# amber: the serial on the plate, back to front
serial = re.search(r"SERIAL\s+([\d-]+)", (W / "cell-1/plate.txt").read_text()).group(1)
key("amber", serial.replace("-", "")[::-1])

# cobalt: when the long dark began, then its minutes
fails, darks = {}, []
for line in (W / "cell-2/maintenance.log").read_text().splitlines():
    m = re.match(r"(\d\d:\d\d:\d\d)\s+lights\s+(FAIL|RESTORED) (bus \d)", line)
    if m and m.group(2) == "FAIL":
        fails[m.group(3)] = m.group(1)
    elif m:
        began = fails.pop(m.group(3))
        darks.append((minutes(m.group(1)) - minutes(began), began))
length, began = max(darks)
key("cobalt", f"{began[:2]}{began[3:5]}{length:02d}")

# exit: K.'s letter, pulled back by the tally on the first wall; the digit is on the maker's plate
tally = (W / "cell-1/scratches.txt").read_text().split("tally:")[1].split("Under")[0].count("|")
letter = "".join(chr((ord(c) - 65 - tally) % 26 + 65) if c.isalpha() else c
                 for c in (W / "cell-3/letter.txt").read_text())
word = re.search(r"THE WORD IS (\w+)", letter).group(1)
hatches = re.search(r"HATCHES\s+(\d)", (W / "cell-1/plate.txt").read_text()).group(1)
key("exit", word + hatches)
