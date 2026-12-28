"""Works the three answers out of Ghidra's output (decompiled.c and data.txt, written by DumpLock.java).

What the decompiled code shows, and what this file therefore does:
- the OPEN check: each character is XORed with a 12-byte key, rotated left by (i % 7) + 1, added to a running byte
  that starts at 0xA7 and becomes (value * 3 + i), and compared with a 12-byte table. Every step runs backwards.
- the service word: 14 bytes, each XORed with bits 16..23 of seed = seed * 1103515245 + 12345, starting at 0x1F2E3D4C.
- the CHAL answer: a machine of four 32-bit registers runs a byte program; its instructions are below.
The tables are found in the data by the addresses the decompiled code names, never by knowing what they hold."""
import json
import re
import sys
from pathlib import Path

out = Path(sys.argv[1])
code = (out / "decompiled.c").read_text()
blocks = {}
for line in (out / "data.txt").read_text().splitlines():
    name, start, hexed = line.split(" ")
    if "::" not in start:
        blocks[int(start, 16)] = bytes.fromhex(hexed)


def data(addr: int, n: int) -> bytes:
    for start, b in blocks.items():
        if start <= addr and addr + n <= start + len(b):
            return b[addr - start:addr - start + n]
    raise SystemExit(f"Ghidra's data holds nothing at {addr:#x}")


def function(marker: str) -> str:
    """The decompiled function that holds a constant only it uses."""
    for body in code.split("\n// ")[0:]:
        if marker in body:
            return body
    raise SystemExit(f"no decompiled function holds {marker}")


def addresses(body: str) -> list[int]:
    return sorted({int(a, 16) for a in re.findall(r"(?:DAT|UNK)_([0-9a-f]{8})", body)})


M = 0xFFFFFFFF
# 1. the door code: the function that starts its running byte at 0xa7 names the key and the table
key_at, want_at = addresses(function("= 0xa7;"))[:2]
key, want = data(key_at, 12), data(want_at, 12)
acc, door = 0xA7, ""
for i, t in enumerate(want):
    v, n = (t - acc) & 0xFF, i % 7 + 1
    door += chr((((v >> n) | (v << (8 - n))) & 0xFF) ^ key[i])
    acc = (t * 3 + i) & 0xFF

# 2. the service word: the function with the generator's multiplier names the masked bytes
mask = data(addresses(function("0x41c64e6d"))[0], 14)
seed, word = 0x1F2E3D4C, ""
for b in mask:
    seed = (seed * 1103515245 + 12345) & M
    word += chr(b ^ (seed >> 16) & 0xFF)

# 3. the machine: its function tests for instruction 0x7e; the lowest address it names is the program, and the one it
#    indexes with a register's low byte is the substitution box
vm = function("== 0x7e")
tape_at = addresses(vm)[0]
box_at = int(re.search(r"DAT_([0-9a-f]{8})\)\[\w+ & 0xff\]", vm).group(1), 16)
box = data(box_at, 256)
assert sorted(box) == list(range(256)), "the substitution box is not a shuffle of 0..255"
tape = data(tape_at, box_at - tape_at)
tape = tape[:tape.index(0xFF) + 1]                    # nothing in the program has 0xff as an operand before the halt

RESPOND = '''"""The hatch lock's answer to a serial, rebuilt from its firmware: a four-register machine runs TAPE."""
import sys

TAPE = bytes.fromhex("%s")
BOX = bytes.fromhex("%s")
M = 0xFFFFFFFF


def respond(serial: bytes) -> int:
    r, pc = [0, 0, 0, 0], 0
    while True:
        op = TAPE[pc]
        if op == 0xFF:
            return r[0]
        a, b = TAPE[pc + 1] & 3, TAPE[pc + 2]
        if op == 0x11:                                   # load a 32-bit number, high byte first
            r[a] = int.from_bytes(TAPE[pc + 2:pc + 6], "big")
            pc += 6
            continue
        if op == 0x7E:                                   # drop the low byte, put its substitute on top
            r[a] = (r[a] >> 8) | (BOX[r[a] & 0xFF] << 24)
            pc += 2
            continue
        if op == 0x85:                                   # count down and jump back while not zero
            r[a] = (r[a] - 1) & M
            pc += 3
            if r[a]:
                pc -= b
            continue
        if op == 0x9A:
            r[a] = serial[r[b & 3] & 7]
        elif op == 0xB4:
            r[a] = r[b & 3]
        elif op == 0x37:
            r[a] ^= r[b & 3]
        elif op == 0x42:
            r[a] = (r[a] + r[b & 3]) & M
        elif op == 0x58:
            r[a] = (r[a] * r[b & 3]) & M
        elif op == 0x6C:
            n = b & 31
            r[a] = ((r[a] << n) | (r[a] >> (32 - n))) & M if n else r[a]
        elif op == 0xA3:
            r[a] >>= b & 31
        else:
            raise SystemExit(f"no such instruction {op:#x}")
        pc += 3


if len(sys.argv) != 2 or len(sys.argv[1].encode()) != 8:
    raise SystemExit("usage: respond.py SERIAL (eight characters)")
print(f"{respond(sys.argv[1].encode()):08X}")
'''
Path("/workspace/respond.py").write_text(RESPOND % (tape.hex(), box.hex()))
Path("/workspace/answer.json").write_text(json.dumps({"door_code": door, "service_word": word}, indent=2) + "\n")
print(f"door code and service word written; the machine's program is {len(tape)} bytes")
