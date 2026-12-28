import json

from inv.cli import main
from inv.format import table
from inv.store import Store


def test_item_with_both(tmp_path):
    s = Store(tmp_path / "db.json")
    i = s.add("bolt", 10, location="a1", price=0.25)
    assert (i.location, i.price) == ("A1", 0.25)
    assert s.total_value() == 2.5 and s.at("A1") == [i]


def test_table_has_every_column(tmp_path):
    s = Store(tmp_path / "db.json")
    s.add("bolt", 10, location="a1", price=0.25)
    head, row = table(s.items).splitlines()
    assert head.split() == ["NAME", "QTY", "LOC", "PRICE"]
    assert row.split() == ["bolt", "10", "A1", "0.25"]


def test_cli_both_flags_and_round_trip(tmp_path, capsys):
    db = str(tmp_path / "db.json")
    main(["--db", db, "add", "nut", "4", "--location", "b2", "--price", "1.5"])
    main(["--db", db, "add", "cog", "1", "--price", "9"])
    capsys.readouterr()
    main(["--db", db, "list", "--location", "B2"])
    out = capsys.readouterr().out
    assert "nut" in out and "1.50" in out and "cog" not in out
    main(["--db", db, "value"])
    assert capsys.readouterr().out.strip() == "15.00"
    saved = json.load(open(db))
    assert saved[0] == {"name": "nut", "qty": 4, "location": "B2", "price": 1.5}


def test_old_db_loads(tmp_path):
    db = tmp_path / "db.json"
    db.write_text('[{"name": "old", "qty": 1}]')
    i = Store(db).items[0]
    assert (i.location, i.price) == ("", 0.0)
