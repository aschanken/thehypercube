from datetime import date, datetime, timedelta, timezone

import pytest

from shiftkit import day_bounds, shift_hours, to_local

UTC = timezone.utc


@pytest.mark.parametrize("tz,hour", [
    ("UTC", 12), ("America/New_York", 7), ("Europe/Berlin", 13), ("Asia/Tokyo", 21), ("Asia/Kolkata", 17),
    ("America/Los_Angeles", 4),
])
def test_to_local_winter(tz, hour):
    local = to_local(datetime(2024, 1, 15, 12, 0, tzinfo=UTC), tz)
    assert local.hour == hour


def test_to_local_keeps_the_instant():
    when = datetime(2024, 7, 1, 9, 30, tzinfo=UTC)
    assert to_local(when, "Europe/Paris") == when


def test_to_local_rejects_naive():
    with pytest.raises(ValueError):
        to_local(datetime(2024, 1, 1), "UTC")


def test_day_bounds_utc():
    start, end = day_bounds(date(2024, 5, 5), "UTC")
    assert start == datetime(2024, 5, 5, tzinfo=UTC)
    assert end == datetime(2024, 5, 6, tzinfo=UTC)


def test_day_bounds_ordinary_day():
    start, end = day_bounds(date(2024, 6, 12), "America/New_York")
    assert start == datetime(2024, 6, 12, 4, tzinfo=UTC)
    assert end - start == timedelta(hours=24)


def test_day_bounds_start_is_utc():
    start, _ = day_bounds(date(2024, 6, 12), "Asia/Tokyo")
    assert start.utcoffset() == timedelta(0)
    assert start == datetime(2024, 6, 11, 15, tzinfo=UTC)


def test_day_bounds_spring_forward_day_is_23_hours():
    start, end = day_bounds(date(2024, 3, 10), "America/New_York")
    assert start == datetime(2024, 3, 10, 5, tzinfo=UTC)
    assert end == datetime(2024, 3, 11, 4, tzinfo=UTC)


def test_day_bounds_fall_back_day_is_25_hours():
    start, end = day_bounds(date(2024, 11, 3), "America/New_York")
    assert end - start == timedelta(hours=25)


@pytest.mark.parametrize("hours", [0, 1, 7.5, 8, 12])
def test_shift_hours(hours):
    start = datetime(2024, 2, 1, 6, tzinfo=UTC)
    assert shift_hours(start, start + timedelta(hours=hours)) == hours


def test_shift_hours_across_zones():
    start = datetime(2024, 2, 1, 9, tzinfo=UTC)
    end = to_local(datetime(2024, 2, 1, 17, tzinfo=UTC), "Asia/Tokyo")
    assert shift_hours(start, end) == 8


def test_shift_hours_rejects_backwards():
    start = datetime(2024, 2, 1, 9, tzinfo=UTC)
    with pytest.raises(ValueError):
        shift_hours(start, start - timedelta(minutes=1))


def test_shift_hours_rejects_naive():
    with pytest.raises(ValueError):
        shift_hours(datetime(2024, 1, 1), datetime(2024, 1, 1, 1))


@pytest.mark.parametrize("tz,hour", [
    ("UTC", 12), ("America/New_York", 8), ("Europe/Berlin", 14), ("Asia/Tokyo", 21), ("Australia/Sydney", 22),
    ("America/Los_Angeles", 5),
])
def test_to_local_summer(tz, hour):
    assert to_local(datetime(2024, 7, 15, 12, 0, tzinfo=UTC), tz).hour == hour
