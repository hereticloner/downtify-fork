"""Shared six-range/all-time window contract for Stats.

The five finite ranges are inclusive UTC calendar days (today and the
preceding ``days - 1`` days). ``0`` means all time: no date predicate at
all. Any other value keeps the long-standing fallback to 30 days.
"""

from __future__ import annotations

from datetime import date, datetime, timedelta, timezone

#: The only windows Stats accepts: five finite ranges plus all time.
STATS_DAYS = (0, 7, 30, 90, 180, 365)
DEFAULT_STATS_DAYS = 30


def resolve_stats_days(value: int) -> int:
    """One of :data:`STATS_DAYS`, or the 30-day fallback."""
    try:
        days = int(value)
    except (TypeError, ValueError):
        return DEFAULT_STATS_DAYS
    return days if days in STATS_DAYS else DEFAULT_STATS_DAYS


def stats_window_bounds(
    days: int, today: date | None = None
) -> tuple[date | None, date]:
    """Inclusive UTC bounds; a ``None`` start means all time."""
    end = today or datetime.now(timezone.utc).date()
    if days == 0:
        return None, end
    return end - timedelta(days=days - 1), end


def stats_range_name(days: int) -> str:
    """``'all'`` for all time, ``'days'`` for every finite window."""
    return 'all' if days == 0 else 'days'
