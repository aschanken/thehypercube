"""The lock's firmware, said in Python: what fixtures/lock.elf computes. The grader checks answers against this, and
solution/blueprint.py builds the firmware's tables from it. Standard library only; no randomness."""

M32 = 0xFFFFFFFF

# ---- the door code: twelve characters, each rotated, chained to the one before, compared with a table ----
DOOR_CODE = "Q7-VANTA-4K2"
CODE_KEY = bytes([0x5C, 0x13, 0xE8, 0x91, 0x2A, 0xB7, 0x46, 0xD3, 0x0F, 0x74, 0xC9, 0x38])
CODE_SEED = 0xA7


def rotl8(v: int, n: int) -> int:
    return ((v << n) | (v >> (8 - n))) & 0xFF


def code_table(code: str = DOOR_CODE) -> bytes:
    acc, out = CODE_SEED, []
    for i, ch in enumerate(code.encode()):
        v = (rotl8(ch ^ CODE_KEY[i], i % 7 + 1) + acc) & 0xFF
        out.append(v)
        acc = (v * 3 + i) & 0xFF
    return bytes(out)


# ---- the service word: kept in the firmware under a keystream, unmasked only to be compared ----
SERVICE_WORD = "izon/svc/40961"
WORD_SEED = 0x1F2E3D4C


def keystream(n: int, seed: int = WORD_SEED) -> bytes:
    out = []
    for _ in range(n):
        seed = (seed * 1103515245 + 12345) & M32
        out.append((seed >> 16) & 0xFF)
    return bytes(out)


def masked_word(word: str = SERVICE_WORD) -> bytes:
    return bytes(a ^ b for a, b in zip(word.encode(), keystream(len(word))))


# ---- the answer to a serial: a small machine inside the firmware runs this program ----
def sbox() -> bytes:
    """A fixed shuffle of 0..255 (Fisher-Yates driven by a small generator, so it is the same everywhere)."""
    box, s = list(range(256)), 0x0C0BE2
    for i in range(255, 0, -1):
        s = (s * 0x343FD + 0x269EC3) & M32
        j = (s >> 16) % (i + 1)
        box[i], box[j] = box[j], box[i]
    return bytes(box)


LDI, LDX, MOV, XOR, ADD, MUL, ROL, SHR, SBX, DJNZ, HLT = 0x11, 0x9A, 0xB4, 0x37, 0x42, 0x58, 0x6C, 0xA3, 0x7E, 0x85, 0xFF


def program() -> bytes:
    def imm(v):
        return list(v.to_bytes(4, "big"))
    p = [LDI, 0, *imm(0x6B43A9D1), LDI, 2, *imm(8)]
    loop = len(p)
    p += [LDX, 1, 2, XOR, 0, 1, LDI, 3, *imm(0x01000193), MUL, 0, 3, ROL, 0, 5, SBX, 0, ADD, 0, 2]
    p += [DJNZ, 2, 0]
    p[-1] = len(p) - loop                    # how far back the jump goes, counted from the byte after it
    p += [MOV, 1, 0, SHR, 1, 15, XOR, 0, 1, LDI, 3, *imm(0x9E3779B1), MUL, 0, 3, MOV, 1, 0, SHR, 1, 13, XOR, 0, 1, HLT]
    return bytes(p)


def run(prog: bytes, serial: bytes, box: bytes) -> int:
    r, pc = [0, 0, 0, 0], 0
    for _ in range(4096):
        op = prog[pc]
        if op == HLT:
            return r[0]
        a = prog[pc + 1] & 3
        if op == LDI:
            r[a] = int.from_bytes(prog[pc + 2:pc + 6], "big")
            pc += 6
            continue
        b = prog[pc + 2]
        if op == LDX:
            r[a] = serial[r[b & 3] & 7]
        elif op == MOV:
            r[a] = r[b & 3]
        elif op == XOR:
            r[a] ^= r[b & 3]
        elif op == ADD:
            r[a] = (r[a] + r[b & 3]) & M32
        elif op == MUL:
            r[a] = (r[a] * r[b & 3]) & M32
        elif op == ROL:
            n = b & 31
            r[a] = ((r[a] << n) | (r[a] >> (32 - n))) & M32 if n else r[a]
        elif op == SHR:
            r[a] >>= b & 31
        elif op == SBX:
            r[a] = (r[a] >> 8) | (box[r[a] & 0xFF] << 24)
            pc += 2
            continue
        elif op == DJNZ:
            r[a] = (r[a] - 1) & M32
            pc += 3
            if r[a]:
                pc -= b
            continue
        else:
            raise ValueError(f"no such instruction {op:#x}")
        pc += 3
    raise ValueError("the program never stops")


def respond(serial: str) -> str:
    """The eight hex digits the lock answers a serial with. A serial is eight characters."""
    s = serial.encode()
    if len(s) != 8:
        raise ValueError("a serial is eight characters")
    return f"{run(program(), s, sbox()):08X}"


if __name__ == "__main__":
    import sys
    print(respond(sys.argv[1]))
