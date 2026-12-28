"""All stored times are aware UTC datetimes; the UI works in the site's local zone."""

from datetime import date, datetime, time, timedelta, timezone
from zoneinfo import ZoneInfo


def to_local(when: datetime, tz: str) -> datetime:
    if when.tzinfo is None:
        raise ValueError("naive datetime")
    return when.astimezone(ZoneInfo(tz))


def day_bounds(day: date, tz: str) -> tuple[datetime, datetime]:
    """The UTC instants at which a local calendar day starts and ends (end exclusive)."""
    zone = ZoneInfo(tz)
    start = datetime.combine(day, time(0), tzinfo=zone)
    # A local day is not always 24 hours: compute the next midnight in the zone, not start + 24h.
    end = datetime.combine(day + timedelta(days=1), time(0), tzinfo=zone)
    return start.astimezone(timezone.utc), end.astimezone(timezone.utc)


def shift_hours(start: datetime, end: datetime) -> float:
    """Elapsed hours between two aware datetimes."""
    if start.tzinfo is None or end.tzinfo is None:
        raise ValueError("naive datetime")
    if end < start:
        raise ValueError("shift ends before it starts")
    return (end - start).total_seconds() / 3600
