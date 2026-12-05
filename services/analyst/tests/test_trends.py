"""Trend classification on synthetic monthly series."""

from datetime import date

import pytest
from src.trends import (
    classify,
    last_n_months,
    saturation_value,
    trend_slope,
    window_series,
)

SIZES = [10, 20, 30, 100]  # 75th percentile = 47.5


def test_last_n_months_wraps_year():
    assert last_n_months(date(2026, 2, 15)) == [
        date(2025, 9, 1),
        date(2025, 10, 1),
        date(2025, 11, 1),
        date(2025, 12, 1),
        date(2026, 1, 1),
        date(2026, 2, 1),
    ]


def test_window_series_fills_missing_months_with_zero():
    activity = {date(2026, 1, 1): 4, date(2026, 3, 1): 7, date(2025, 1, 1): 99}
    assert window_series(activity, date(2026, 3, 1)) == [0, 0, 0, 4, 0, 7]


def test_rising_series():
    s = trend_slope([1, 2, 3, 4, 5, 6])
    assert s == pytest.approx(1 / 3.5)
    assert classify(s, 10, SIZES) == "rising"
    assert classify(s, 100, SIZES) == "rising"  # rising wins over size


def test_falling_series_large_niche_is_saturated():
    s = trend_slope([6, 5, 4, 3, 2, 1])
    assert s == pytest.approx(-1 / 3.5)
    assert classify(s, 100, SIZES) == "saturated"
    assert classify(s, 10, SIZES) == "flat"


def test_constant_series():
    s = trend_slope([5, 5, 5, 5, 5, 5])
    assert s == pytest.approx(0.0)
    assert classify(s, 100, SIZES) == "saturated"  # big and not growing
    assert classify(s, 20, SIZES) == "flat"


def test_small_rise_is_flat():
    s = trend_slope([10, 10, 10, 10, 10, 11])
    assert 0 < s < 0.1
    assert classify(s, 100, SIZES) == "flat"


def test_threshold_is_strict():
    assert classify(0.1, 10, SIZES) == "flat"
    assert classify(0.1000001, 10, SIZES) == "rising"


def test_empty_and_zero_series():
    assert trend_slope([]) == 0.0
    assert trend_slope([3]) == 0.0
    assert trend_slope([0, 0, 0, 0, 0, 0]) == 0.0
    assert classify(0.0, 5, []) == "flat"


def test_slope_is_scale_free():
    assert trend_slope([1, 2, 3, 4, 5, 6]) == pytest.approx(trend_slope([10, 20, 30, 40, 50, 60]))


def test_saturation_values():
    assert saturation_value("saturated") == 1.0
    assert saturation_value("flat") == 0.5
    assert saturation_value("rising") == 0.0
    assert saturation_value(None) == 0.5
