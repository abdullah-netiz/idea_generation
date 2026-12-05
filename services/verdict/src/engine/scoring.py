"""Weighted score: sum(w * s) / 5 with weights summing to 100 and scores in 0..5 -> 0..100."""

from __future__ import annotations

import math
from collections.abc import Iterable, Mapping

from contracts import DIMENSIONS

from .config import EngineConfig, check_weights
from .errors import EngineInputError


def resolve_weights(
    goal: str, weights_override: Mapping[str, float] | None, cfg: EngineConfig
) -> dict[str, float]:
    """weights_override (validated) if given, else the preset for the profile goal."""
    if weights_override is not None:
        return check_weights(weights_override, "weights_override")
    if goal not in cfg.presets:
        raise EngineInputError(f"no weight preset for goal {goal!r}")
    return dict(cfg.presets[goal])


def renormalise(weights: Mapping[str, float], available: Iterable[str]) -> dict[str, float]:
    """Scale the weights of the available dimensions back to 100; the others get weight 0."""
    avail = set(available)
    total = math.fsum(weights[d] for d in DIMENSIONS if d in avail)
    if total <= 0:
        return {d: 0.0 for d in DIMENSIONS}
    return {d: (weights[d] * 100.0 / total if d in avail else 0.0) for d in DIMENSIONS}


def weighted_score(scores: Mapping[str, float], weights: Mapping[str, float]) -> float:
    """sum(w * s) / 5 over the dimensions with non-zero weight (fixed order, exact summation)."""
    terms = []
    for d in DIMENSIONS:
        w = weights.get(d, 0.0)
        if w == 0:
            continue
        if d not in scores:
            raise EngineInputError(f"no score for weighted dimension {d!r}")
        terms.append(w * scores[d])
    return math.fsum(terms) / 5.0
