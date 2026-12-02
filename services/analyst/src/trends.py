"""Trend of a niche: least-squares slope over the last 6 months of (launches + mentions),
normalised by the mean of that window.

    rising     slope > +0.1
    saturated  size in the top quartile of niche sizes and slope <= 0
    flat       otherwise
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from datetime import date

import numpy as np

RISING_SLOPE = 0.1
WINDOW_MONTHS = 6


def month_start(d: date) -> date:
    return d.replace(day=1)


def last_n_months(end: date, n: int = WINDOW_MONTHS) -> list[date]:
    """The n month starts ending with end's month, oldest first."""
    y, m = end.year, end.month
    out: list[date] = []
    for _ in range(n):
        out.append(date(y, m, 1))
        m -= 1
        if m == 0:
            y, m = y - 1, 12
    return out[::-1]


def window_series(
    activity: Mapping[date, float], end: date, n: int = WINDOW_MONTHS
) -> list[float]:
    """activity[month] (launches + mentions) for the n months ending at end; gaps are 0."""
    by_month: dict[date, float] = {}
    for d, v in activity.items():
        k = month_start(d)
        by_month[k] = by_month.get(k, 0.0) + float(v)
    return [by_month.get(m, 0.0) for m in last_n_months(end, n)]


def trend_slope(values: Sequence[float]) -> float:
    """Least-squares slope per month divided by the mean (0.0 for empty/all-zero series)."""
    y = np.asarray(values, dtype=float)
    if y.size < 2:
        return 0.0
    mean = float(y.mean())
    if mean <= 0:
        return 0.0
    x = np.arange(y.size, dtype=float)
    xc = x - x.mean()
    slope = float(np.dot(xc, y - mean) / np.dot(xc, xc))
    return slope / mean


def classify(slope: float, size: int, all_sizes: Sequence[int]) -> str:
    if slope > RISING_SLOPE:
        return "rising"
    if all_sizes:
        q3 = float(np.percentile(np.asarray(all_sizes, dtype=float), 75))
        if size >= q3 and slope <= 0:
            return "saturated"
    return "flat"


SATURATION = {"saturated": 1.0, "flat": 0.5, "rising": 0.0}


def saturation_value(status: str | None) -> float:
    """niche_saturation feature: 1.0 saturated, 0.5 flat (or unknown), 0.0 rising."""
    return SATURATION.get(status or "flat", 0.5)
