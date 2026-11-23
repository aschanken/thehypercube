from datetime import date, datetime, timedelta, timezone

import pytest

from shiftkit import Roster, day_bounds, paginate

UTC = timezone.utc


@pytest.mark.parametrize("page,per,expected", [(1, 3, [0, 1, 2]), (2, 3, [3, 4, 5]), (3, 4, [8, 9]), (1, 100, list(range(10))), (2, 100, [])])
def test_paginate(page, per, expected):
    assert paginate(list(range(10)), page, per) == expected


def test_pages_cover_every_item_once():
    items = list(range(37))
    seen = [x for p in range(1, 6) for x in paginate(items, p, 8)]
    assert seen == items


@pytest.mark.parametrize("tz,day,hours", [
    ("Europe/London", date(2024, 3, 31), 23), ("Europe/London", date(2024, 10, 27), 25),
    ("Australia/Sydney", date(2024, 4, 7), 25), ("Australia/Sydney", date(2024, 10, 6), 23),
    ("Asia/Tokyo", date(2024, 3, 31), 24), ("America/Chicago", date(2025, 3, 9), 23),
])
def test_day_lengths(tz, day, hours):
    start, end = day_bounds(day, tz)
    assert end - start == timedelta(hours=hours)


def test_consecutive_days_touch():
    day = date(2024, 10, 20)
    for _ in range(20):
        _, end = day_bounds(day, "America/New_York")
        day += timedelta(days=1)
        assert end == day_bounds(day, "America/New_York")[0]


def test_bounds_are_utc():
    start, end = day_bounds(date(2024, 3, 31), "Europe/London")
    assert start.utcoffset() == timedelta(0) and end.utcoffset() == timedelta(0)
    assert end == datetime(2024, 3, 31, 23, tzinfo=UTC)


def test_rosters_never_share_members():
    rs = [Roster(f"s{i}") for i in range(3)]
    rs[0].add("A")
    rs[2].add("C")
    assert [len(r) for r in rs] == [1, 0, 1]


def test_roster_does_not_alias_the_callers_list():
    names = ["Ana"]
    r = Roster("day", names)
    r.add("Bo")
    assert names == ["Ana"]
