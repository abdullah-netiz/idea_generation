"""Overall confidence = 0.7 * mean(confidence of non-abstained dims) + 0.3 * min(1, n/5)."""

from __future__ import annotations

import math
from collections.abc import Iterable

from .config import EngineConfig


def overall_confidence(confidences: Iterable[float], n_sources: int, cfg: EngineConfig) -> float:
    vals = list(confidences)
    mean = math.fsum(vals) / len(vals) if vals else 0.0
    coverage = min(1.0, n_sources / cfg.sources_saturation)
    return cfg.w_mean_conf * mean + cfg.w_sources * coverage
