"""The shared six-range/all-time Stats window contract."""

from __future__ import annotations

from datetime import date, timedelta

import pytest

from downtify.stats_window import (
    resolve_stats_days,
    stats_range_name,
    stats_window_bounds,
)


@pytest.mark.parametrize('days', [0, 7, 30, 90, 180, 365])
def test_resolve_stats_days_accepts_the_six_ranges(days):
    assert resolve_stats_days(days) == days


@pytest.mark.parametrize('days', [-1, 1, 14, 45, 366, 999, 'nope', None])
def test_resolve_stats_days_falls_back_to_30(days):
    assert resolve_stats_days(days) == 30


@pytest.mark.parametrize('days', [7, 30, 90, 180, 365])
def test_stats_window_bounds_are_inclusive_finite_days(days):
    today = date(2026, 11, 30)
    start, end = stats_window_bounds(days, today)
    assert start == today - timedelta(days=days - 1)
    assert end == today


def test_stats_window_bounds_all_time_has_no_start():
    today = date(2026, 11, 30)
    assert stats_window_bounds(0, today) == (None, today)


def test_stats_window_bounds_defaults_to_today():
    _start, end = stats_window_bounds(7)
    assert isinstance(end, date)


@pytest.mark.parametrize(
    ('days', 'name'),
    [
        (0, 'all'),
        (7, 'days'),
        (30, 'days'),
        (90, 'days'),
        (180, 'days'),
        (365, 'days'),
    ],
)
def test_stats_range_name(days, name):
    assert stats_range_name(days) == name
