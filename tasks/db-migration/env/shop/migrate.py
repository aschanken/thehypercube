"""Applies migrations/NNN_*.sql in order, above PRAGMA user_version.

usage: python3 migrate.py <db> [target]
"""
import re
import sqlite3
import sys
from pathlib import Path

DIR = Path(__file__).parent / "migrations"


def steps():
    out = []
    for p in sorted(DIR.glob("*.sql")):
        m = re.match(r"(\d+)_", p.name)
        if m:
            out.append((int(m.group(1)), p))
    return out


def migrate(con, target=None):
    current = con.execute("PRAGMA user_version").fetchone()[0]
    for n, p in steps():
        if n <= current or (target is not None and n > target):
            continue
        # Each migration runs in one transaction and sets its own version, so a failure leaves the db unchanged.
        con.executescript(f"BEGIN;\n{p.read_text()}\nPRAGMA user_version = {n};\nCOMMIT;")
        current = n
    return current


if __name__ == "__main__":
    con = sqlite3.connect(sys.argv[1])
    print("schema version", migrate(con, int(sys.argv[2]) if len(sys.argv) > 2 else None))
