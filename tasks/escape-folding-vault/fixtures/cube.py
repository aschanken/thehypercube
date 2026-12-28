#!/usr/bin/env python3
"""The cube's hatch mechanism.

    python3 cube.py                      the hatches, and which are open
    python3 cube.py open HATCH CODE      key a code into a hatch

A hatch that opens puts the next cell's files beside this one and stamps logbook.json. Case, spaces and
dashes in a code do not matter: ab-12 cd and AB12CD are the same code. Each try turns the lock's wheels for
a moment, on purpose: codes are meant to be worked out, and trying them all would take days.
"""
import base64
import hashlib
import hmac
import json
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
VAULT = HERE / "vault"
LOGBOOK = HERE / "logbook.json"


def keys(code, salt, turns):
    clean = "".join(ch for ch in code.upper() if ch.isalnum())
    raw = hashlib.pbkdf2_hmac("sha256", clean.encode(), salt, turns, dklen=64)
    return raw[:32], raw[32:]


def stream(key, n):
    out, i = bytearray(), 0
    while len(out) < n:
        out += hashlib.sha256(key + i.to_bytes(8, "big")).digest()
        i += 1
    return bytes(out[:n])


def unseal(hatch, code):
    """What is behind the hatch, or None when the code is wrong."""
    box = base64.b64decode("".join(hatch["box"]))
    k_box, k_seal = keys(code, bytes.fromhex(hatch["salt"]), hatch["turns"])
    if not hmac.compare_digest(hmac.new(k_seal, box, "sha256").hexdigest(), hatch["seal"]):
        return None
    return json.loads(bytes(a ^ b for a, b in zip(box, stream(k_box, len(box)))))


def hatches():
    found = [json.loads(p.read_text()) for p in sorted(VAULT.glob("*.sealed"))]
    return sorted(found, key=lambda h: h["order"])


def logbook():
    try:
        book = json.loads(LOGBOOK.read_text())
    except (OSError, ValueError):
        book = {}
    if not isinstance(book, dict):
        book = {}
    for key in ("stamps", "tries"):
        if not isinstance(book.get(key), dict):
            book[key] = {}
    return book


def show():
    book = logbook()
    print("HATCHES")
    for h in hatches():
        state = "OPEN  " if h["hatch"] in book["stamps"] else "sealed"
        print(f"  {h['hatch']:<8} {state}  in {h['in']:<12} takes: {h['takes']}")
    print("\nKey a code with: python3 cube.py open HATCH CODE")


def open_hatch(name, code):
    hatch = next((h for h in hatches() if h["hatch"] == name.lower()), None)
    if hatch is None:
        print(f"There is no hatch called {name!r}. The hatches are: {', '.join(h['hatch'] for h in hatches())}.")
        return 2
    book = logbook()
    print("The wheels turn...")
    inside = unseal(hatch, code)
    if inside is None:
        book["tries"][hatch["hatch"]] = book["tries"].get(hatch["hatch"], 0) + 1
        LOGBOOK.write_text(json.dumps(book, indent=1) + "\n")
        print(f"...and stop. The {hatch['hatch']} hatch does not move. It takes: {hatch['takes']}.")
        return 1
    for rel, text in inside["files"].items():
        path = HERE / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text)
    book["stamps"][hatch["hatch"]] = inside["stamp"]
    LOGBOOK.write_text(json.dumps(book, indent=1) + "\n")
    print(f"...and the {hatch['hatch']} hatch OPENS.\n")
    print(inside["beyond"].rstrip())
    if inside["files"]:
        print("\nNew here: " + ", ".join(sorted(inside["files"])))
    print(f"Your logbook is stamped: {hatch['hatch']}.")
    return 0


if __name__ == "__main__":
    if len(sys.argv) >= 4 and sys.argv[1] == "open":
        sys.exit(open_hatch(sys.argv[2], " ".join(sys.argv[3:])))
    if len(sys.argv) == 1:
        show()
        sys.exit(0)
    print(__doc__)
    sys.exit(2)
