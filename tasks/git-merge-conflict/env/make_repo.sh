#!/bin/bash
# Builds the start state: a repo in the middle of `git merge feature/pricing`, with conflicts in 4 files.
set -euo pipefail
R=/workspace/inv
mkdir -p $R && cd $R
git init -q -b main
git config user.email dev@example.com; git config user.name "Dev"
export GIT_AUTHOR_DATE="2025-03-01T10:00:00Z" GIT_COMMITTER_DATE="2025-03-01T10:00:00Z"
mkdir -p inv tests
printf '__pycache__/\n.pytest_cache/\n*.json\n' > .gitignore
cat > inv/__init__.py <<'EOF'
EOF
cat > inv/store.py <<'EOF'
import json
from dataclasses import asdict, dataclass


@dataclass
class Item:
    name: str
    qty: int


class Store:
    def __init__(self, path):
        self.path = path
        try:
            with open(path) as fh:
                self.items = [Item(**d) for d in json.load(fh)]
        except FileNotFoundError:
            self.items = []

    def add(self, name, qty):
        if qty < 0:
            raise ValueError("qty must be >= 0")
        item = Item(name, qty)
        self.items.append(item)
        return item

    def save(self):
        with open(self.path, "w") as fh:
            json.dump([asdict(i) for i in self.items], fh, indent=1)
EOF
cat > inv/format.py <<'EOF'
def table(items):
    rows = [("NAME", "QTY")]
    for i in items:
        rows.append((i.name, str(i.qty)))
    width = max(len(r[0]) for r in rows)
    return "\n".join(f"{r[0]:<{width}}  {r[1]:>5}" for r in rows)
EOF
cat > inv/cli.py <<'EOF'
import argparse
import sys

from .format import table
from .store import Store


def main(argv=None):
    ap = argparse.ArgumentParser(prog="inv")
    ap.add_argument("--db", default="inventory.json")
    sub = ap.add_subparsers(dest="cmd", required=True)
    a = sub.add_parser("add")
    a.add_argument("name")
    a.add_argument("qty", type=int)
    sub.add_parser("list")
    args = ap.parse_args(argv)
    store = Store(args.db)
    if args.cmd == "add":
        store.add(args.name, args.qty)
        store.save()
    elif args.cmd == "list":
        print(table(store.items))
    return 0


if __name__ == "__main__":
    sys.exit(main())
EOF
cat > README.md <<'EOF'
# inv

A tiny inventory tool.

    python3 -m inv.cli add widget 4
    python3 -m inv.cli list
EOF
cat > tests/test_basic.py <<'EOF'
from inv.store import Store
from inv.cli import main


def test_add_and_reload(tmp_path):
    db = tmp_path / "db.json"
    s = Store(db)
    s.add("bolt", 3)
    s.save()
    assert [i.name for i in Store(db).items] == ["bolt"]


def test_cli_list(tmp_path, capsys):
    db = str(tmp_path / "db.json")
    main(["--db", db, "add", "nut", "5"])
    main(["--db", db, "list"])
    out = capsys.readouterr().out
    assert "nut" in out and "5" in out
EOF
git add -A && git commit -qm "inv: store, table and cli"

# ---- feature/pricing (theirs): a price per item and a `value` command
git checkout -q -b feature/pricing
export GIT_AUTHOR_DATE="2025-03-03T10:00:00Z" GIT_COMMITTER_DATE="2025-03-03T10:00:00Z"
python3 - <<'PY'
import re
p="inv/store.py"; s=open(p).read()
s=s.replace("    qty: int\n","    qty: int\n    price: float = 0.0\n")
s=s.replace("    def add(self, name, qty):\n        if qty < 0:\n            raise ValueError(\"qty must be >= 0\")\n        item = Item(name, qty)",
"    def add(self, name, qty, price=0.0):\n        if qty < 0:\n            raise ValueError(\"qty must be >= 0\")\n        if price < 0:\n            raise ValueError(\"price must be >= 0\")\n        item = Item(name, qty, price=price)")
s=s.replace("    def save(self):","    def total_value(self):\n        return round(sum(i.qty * i.price for i in self.items), 2)\n\n    def save(self):")
open(p,"w").write(s)
p="inv/format.py"; open(p,"w").write('''def table(items):
    rows = [("NAME", "QTY", "PRICE")]
    for i in items:
        rows.append((i.name, str(i.qty), f"{i.price:.2f}"))
    width = max(len(r[0]) for r in rows)
    return "\\n".join(f"{r[0]:<{width}}  {r[1]:>5}  {r[2]:>8}" for r in rows)
''')
p="inv/cli.py"; s=open(p).read()
s=s.replace('    a.add_argument("qty", type=int)\n    sub.add_parser("list")\n','    a.add_argument("qty", type=int)\n    a.add_argument("--price", type=float, default=0.0)\n    sub.add_parser("list")\n    sub.add_parser("value")\n')
s=s.replace("        store.add(args.name, args.qty)\n","        store.add(args.name, args.qty, price=args.price)\n")
s=s.replace("        print(table(store.items))\n","        print(table(store.items))\n    elif args.cmd == \"value\":\n        print(f\"{store.total_value():.2f}\")\n")
open(p,"w").write(s)
p="README.md"; s=open(p).read()
s=s.replace("    python3 -m inv.cli list\n","    python3 -m inv.cli list\n    python3 -m inv.cli add widget 4 --price 2.50\n    python3 -m inv.cli value      # total stock value\n")
open(p,"w").write(s)
PY
cat > tests/test_pricing.py <<'EOF'
import pytest

from inv.cli import main
from inv.format import table
from inv.store import Store


def test_total_value(tmp_path):
    s = Store(tmp_path / "db.json")
    s.add("a", 2, price=1.25)
    s.add("b", 3, price=2.0)
    assert s.total_value() == 8.5


def test_negative_price(tmp_path):
    with pytest.raises(ValueError):
        Store(tmp_path / "db.json").add("a", 1, price=-1)


def test_price_column(tmp_path):
    s = Store(tmp_path / "db.json")
    s.add("gear", 1, price=3)
    assert "PRICE" in table(s.items) and "3.00" in table(s.items)


def test_cli_value(tmp_path, capsys):
    db = str(tmp_path / "db.json")
    main(["--db", db, "add", "x", "4", "--price", "0.5"])
    main(["--db", db, "value"])
    assert capsys.readouterr().out.strip().endswith("2.00")


def test_old_db_without_price_loads(tmp_path):
    db = tmp_path / "db.json"
    db.write_text('[{"name": "old", "qty": 1}]')
    assert Store(db).items[0].price == 0.0
EOF
git add -A && git commit -qm "pricing: price per item, PRICE column, value command"

# ---- main (ours): a location per item and a --location filter on list
git checkout -q main
export GIT_AUTHOR_DATE="2025-03-04T10:00:00Z" GIT_COMMITTER_DATE="2025-03-04T10:00:00Z"
python3 - <<'PY'
p="inv/store.py"; s=open(p).read()
s=s.replace("    qty: int\n","    qty: int\n    location: str = \"\"\n")
s=s.replace("    def add(self, name, qty):\n        if qty < 0:\n            raise ValueError(\"qty must be >= 0\")\n        item = Item(name, qty)",
"    def add(self, name, qty, location=\"\"):\n        if qty < 0:\n            raise ValueError(\"qty must be >= 0\")\n        item = Item(name, qty, location=location.strip().upper())")
s=s.replace("    def save(self):","    def at(self, location):\n        loc = location.strip().upper()\n        return [i for i in self.items if i.location == loc]\n\n    def save(self):")
open(p,"w").write(s)
p="inv/format.py"; open(p,"w").write('''def table(items):
    rows = [("NAME", "QTY", "LOC")]
    for i in items:
        rows.append((i.name, str(i.qty), i.location or "-"))
    width = max(len(r[0]) for r in rows)
    return "\\n".join(f"{r[0]:<{width}}  {r[1]:>5}  {r[2]:<6}" for r in rows)
''')
p="inv/cli.py"; s=open(p).read()
s=s.replace('    a.add_argument("qty", type=int)\n    sub.add_parser("list")\n','    a.add_argument("qty", type=int)\n    a.add_argument("--location", default="")\n    ls = sub.add_parser("list")\n    ls.add_argument("--location")\n')
s=s.replace("        store.add(args.name, args.qty)\n","        store.add(args.name, args.qty, location=args.location)\n")
s=s.replace("        print(table(store.items))\n","        items = store.at(args.location) if args.location else store.items\n        print(table(items))\n")
open(p,"w").write(s)
p="README.md"; s=open(p).read()
s=s.replace("    python3 -m inv.cli list\n","    python3 -m inv.cli list\n    python3 -m inv.cli add widget 4 --location a1\n    python3 -m inv.cli list --location A1   # one shelf\n")
open(p,"w").write(s)
PY
cat > tests/test_location.py <<'EOF'
from inv.cli import main
from inv.format import table
from inv.store import Store


def test_location_normalised(tmp_path):
    s = Store(tmp_path / "db.json")
    assert s.add("a", 1, location=" b2 ").location == "B2"


def test_at(tmp_path):
    s = Store(tmp_path / "db.json")
    s.add("a", 1, location="A1")
    s.add("b", 1, location="B1")
    assert [i.name for i in s.at("a1")] == ["a"]


def test_loc_column(tmp_path):
    s = Store(tmp_path / "db.json")
    s.add("gear", 1)
    t = table(s.items)
    assert "LOC" in t and "-" in t.splitlines()[1]


def test_cli_filter(tmp_path, capsys):
    db = str(tmp_path / "db.json")
    main(["--db", db, "add", "x", "1", "--location", "A1"])
    main(["--db", db, "add", "y", "1", "--location", "C3"])
    capsys.readouterr()
    main(["--db", db, "list", "--location", "c3"])
    out = capsys.readouterr().out
    assert "y" in out and "x" not in out.split("\n", 1)[1]
EOF
git add -A && git commit -qm "location: shelf per item, LOC column, list --location"
git rev-parse main > /etc/hc-ours; git rev-parse feature/pricing > /etc/hc-theirs
git merge feature/pricing -m "Merge feature/pricing" >/dev/null 2>&1 || true
git status --short
