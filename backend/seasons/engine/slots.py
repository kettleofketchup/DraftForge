from datetime import UTC, date, datetime, time, timedelta
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError


def _zone(tz: str) -> ZoneInfo:
    try:
        return ZoneInfo(tz)
    except (ZoneInfoNotFoundError, ValueError, TypeError):
        return ZoneInfo("UTC")


def _at(day: date, match_time: time, zone: ZoneInfo) -> datetime:
    local = datetime.combine(day, match_time.replace(tzinfo=None, fold=0), tzinfo=zone)
    return local.astimezone(UTC)


def _first_slot_date(
    not_before: datetime, weekday_sun0: int, match_time: time, zone: ZoneInfo
) -> date:
    if not_before.tzinfo is None:
        raise ValueError("not_before must be timezone-aware")
    if not 0 <= weekday_sun0 <= 6:
        raise ValueError("weekday_sun0 must be 0-6 (Sunday=0)")
    target = (weekday_sun0 - 1) % 7
    day = not_before.astimezone(zone).date()
    day += timedelta(days=(target - day.weekday()) % 7)
    if _at(day, match_time, zone) < not_before.astimezone(UTC):
        day += timedelta(days=7)
    return day


def default_slot(
    season_starts_at: datetime,
    round_n: int,
    weekday_sun0: int,
    match_time: time,
    tz: str,
) -> datetime:
    if round_n < 1:
        raise ValueError("round_n must be >= 1")
    zone = _zone(tz)
    first = _first_slot_date(season_starts_at, weekday_sun0, match_time, zone)
    return _at(first + timedelta(days=7 * (round_n - 1)), match_time, zone)


def next_weekly_slot_after(
    now: datetime, weekday_sun0: int, match_time: time, tz: str
) -> datetime:
    return default_slot(now, 1, weekday_sun0, match_time, tz)
