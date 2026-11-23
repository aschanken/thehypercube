"""Builds shop.db at schema v3 with seeded, deterministic data (20,000 users, 30,000 orders).

usage: python3 make_v3_db.py <path>
"""
import random
import sqlite3
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
from migrate import migrate  # noqa: E402

FIRST = ["Ana", "Bo", "Cyrus", "Dee", "Eli", "Fay", "Gus", "Hana", "Ivo", "Jun", "Kai", "Lena", "Mo", "Nia", "Oskar",
         "Priya", "Quinn", "Rosa", "Sven", "Tomás", "Uma", "Vik", "Wren", "Xia", "Yusuf", "Zoë"]
LAST = ["Abe", "Brandt", "Cho", "Diaz", "Eze", "Fischer", "García", "Haddad", "Ito", "Jensen", "Kowalski", "Lund",
        "Moreau", "Nakamura", "Okafor", "Petrov", "Quist", "Rossi", "Silva", "Tanaka", "Ueda", "Vance", "Weiss", "Yilmaz"]


def name(rng):
    r = rng.random()
    if r < 0.04:
        return rng.choice(FIRST)  # a single name
    if r < 0.10:
        return f"{rng.choice(FIRST)} {rng.choice(FIRST)} {rng.choice(LAST)}"  # a middle name
    if r < 0.13:
        return f"  {rng.choice(FIRST)}   {rng.choice(LAST)} "  # stray whitespace from an old import
    if r < 0.15:
        return f"{rng.choice(FIRST)} van der {rng.choice(LAST)}"
    return f"{rng.choice(FIRST)} {rng.choice(LAST)}"


def main(path, seed=3):
    rng = random.Random(seed)
    Path(path).unlink(missing_ok=True)
    con = sqlite3.connect(path)
    migrate(con, target=3)
    users = [(i, name(rng), f"user{i}@example.test", f"2023-{rng.randint(1, 12):02d}-{rng.randint(1, 28):02d}")
             for i in range(1, 20001)]
    con.executemany("INSERT INTO users (id, name, email, created) VALUES (?, ?, ?, ?)", users)
    orders = []
    for i in range(1, 30001):
        uid = rng.randint(1, 20000) if rng.random() > 0.0015 else rng.randint(20001, 20100)  # a few orphans
        orders.append((i, uid, rng.randint(100, 50000), rng.choice(["paid", "paid", "paid", "refunded", "open"])))
    con.executemany("INSERT INTO orders (id, user_id, amount_cents, status) VALUES (?, ?, ?, ?)", orders)
    con.commit()
    con.close()


if __name__ == "__main__":
    main(sys.argv[1])
