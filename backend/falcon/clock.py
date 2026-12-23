"""US equity market calendar, computed from NYSE rules (no yearly table to forget to update)."""
from __future__ import annotations

from datetime import UTC, date, datetime, time, timedelta
from functools import lru_cache
from zoneinfo import ZoneInfo

NY = ZoneInfo("America/New_York")
RIYADH = ZoneInfo("Asia/Riyadh")


def _nth(y: int, m: int, weekday: int, n: int) -> date:
    d = date(y, m, 1)
    return d + timedelta(days=(weekday - d.weekday()) % 7 + 7 * (n - 1))


def _easter(y: int) -> date:
    a, b, c = y % 19, y // 100, y % 100
    d, e = divmod(b, 4)
    g = (8 * b + 13) // 25
    h = (19 * a + b - d - g + 15) % 30
    i, k = divmod(c, 4)
    j = (32 + 2 * e + 2 * i - h - k) % 7
    m = (a + 11 * h + 22 * j) // 451
    month, day = divmod(h + j - 7 * m + 114, 31)
    return date(y, month, day + 1)


def _observed(d: date) -> date | None:
    if d.weekday() == 6:
        return d + timedelta(days=1)
    if d.weekday() == 5:
        # NYSE rule 7.2: a Saturday New Year's Day is not moved back into the old year
        return None if (d.month, d.day) == (1, 1) else d - timedelta(days=1)
    return d


@lru_cache
def holidays(y: int) -> frozenset[date]:
    last_mon_may = date(y, 5, 31) - timedelta(days=date(y, 5, 31).weekday())
    days = [
        _observed(date(y, 1, 1)), _nth(y, 1, 0, 3), _nth(y, 2, 0, 3), _easter(y) - timedelta(days=2), last_mon_may,
        _observed(date(y, 6, 19)) if y >= 2022 else None, _observed(date(y, 7, 4)), _nth(y, 9, 0, 1),
        _nth(y, 11, 3, 4), _observed(date(y, 12, 25)),
    ]
    # One-off closures inside the supported history (national days of mourning)
    extra = [d for d in (date(2018, 12, 5), date(2025, 1, 9)) if d.year == y]
    return frozenset([d for d in days if d] + extra)


def is_trading_day(d: date) -> bool:
    return d.weekday() < 5 and d not in holidays(d.year)


def close_time(d: date) -> time:
    early = d == _nth(d.year, 11, 3, 4) + timedelta(days=1) or (d.month, d.day) in ((7, 3), (12, 24))
    return time(13, 0) if early else time(16, 0)


def session(d: date) -> tuple[datetime, datetime] | None:
    """(open, close) of the regular session as aware New York datetimes."""
    if not is_trading_day(d):
        return None
    return datetime.combine(d, time(9, 30), NY), datetime.combine(d, close_time(d), NY)


def phase(now: datetime) -> str:
    """closed | premarket | open | afterhours"""
    local = now.astimezone(NY)
    s = session(local.date())
    if not s:
        return "closed"
    if s[0] <= local < s[1]:
        return "open"
    if time(4, 0) <= local.time() < time(9, 30):
        return "premarket"
    if s[1] <= local and local.time() < (time(17, 0) if s[1].hour == 13 else time(20, 0)):
        return "afterhours"
    return "closed"


def minutes_from_open(ts: datetime) -> int:
    local = ts.astimezone(NY)
    return (local.hour * 60 + local.minute) - (9 * 60 + 30)


def session_minutes(d: date) -> int:
    s = session(d)
    return int((s[1] - s[0]).total_seconds() // 60) if s else 0


def previous_trading_day(d: date) -> date:
    d -= timedelta(days=1)
    while not is_trading_day(d):
        d -= timedelta(days=1)
    return d


def utcnow() -> datetime:
    return datetime.now(UTC)
