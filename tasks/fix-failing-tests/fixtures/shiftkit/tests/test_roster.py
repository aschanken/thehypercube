import pytest

from shiftkit import Roster


def test_new_roster_is_empty():
    assert len(Roster("night")) == 0


def test_add_and_contains():
    r = Roster("day")
    r.add("Ana")
    assert "Ana" in r and len(r) == 1


def test_add_is_idempotent():
    r = Roster("day")
    r.add("Ana")
    r.add("Ana")
    assert len(r) == 1


@pytest.mark.parametrize("name", ["", "   "])
def test_rejects_empty_name(name):
    with pytest.raises(ValueError):
        Roster("day").add(name)


def test_remove():
    r = Roster("day", ["Ana", "Bo"])
    r.remove("Ana")
    assert "Ana" not in r and "Bo" in r


def test_remove_missing_raises():
    with pytest.raises(ValueError):
        Roster("day", ["Ana"]).remove("Cy")


def test_initial_members():
    r = Roster("swing", ["Ana", "Bo"])
    assert len(r) == 2 and r.shift == "swing"


def test_two_rosters_are_independent():
    a = Roster("early")
    b = Roster("late")
    a.add("Dee")
    assert "Dee" not in b


def test_fresh_roster_after_another_was_used():
    Roster("x").add("Eli")
    Roster("y").add("Fay")
    assert len(Roster("z")) == 0


@pytest.mark.parametrize("names", [["Ana"], ["Ana", "Bo"], ["Ana", "Bo", "Cy"], ["Zoë", "Ægir"], ["a" * 40]])
def test_add_many(names):
    r = Roster("any", [])
    for n in names:
        r.add(n)
    assert len(r) == len(names) and all(n in r for n in names)
