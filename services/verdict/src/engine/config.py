"""EngineConfig: the frozen, validated form of config/verdict.yaml.

This module is pure: it converts an already-loaded mapping. Loading the YAML file happens in
src/main.py (load_config("verdict")) so that src/engine/ never performs I/O.
"""

from __future__ import annotations

import math
from collections.abc import Mapping
from dataclasses import dataclass
from types import MappingProxyType
from typing import Any

from contracts import DIMENSIONS

from .errors import EngineInputError

# Tolerance for every threshold comparison: 70.0 computed as 69.99999999999999 is still GO.
EPS = 1e-9
# Tolerance for "weights sum to 100".
WEIGHT_SUM_TOL = 1e-6


def check_weights(weights: Mapping[str, float], what: str = "weights") -> dict[str, float]:
    """Validate a weight set: exactly the six dimensions, finite, >= 0, sum 100 +- 1e-6."""
    keys = set(weights)
    expected = set(DIMENSIONS)
    if keys != expected:
        missing = sorted(expected - keys)
        extra = sorted(keys - expected)
        raise EngineInputError(f"{what} must have exactly {list(DIMENSIONS)}; "
                               f"missing={missing} unknown={extra}")
    out: dict[str, float] = {}
    for d in DIMENSIONS:
        try:
            w = float(weights[d])
        except (TypeError, ValueError) as e:
            raise EngineInputError(f"{what}.{d} is not a number") from e
        if not math.isfinite(w) or w < 0:
            raise EngineInputError(f"{what}.{d} must be a finite number >= 0, got {w}")
        out[d] = w
    total = math.fsum(out.values())
    if abs(total - 100.0) > WEIGHT_SUM_TOL:
        raise EngineInputError(f"{what} must sum to 100, got {total}")
    return out


@dataclass(frozen=True)
class EngineConfig:
    engine_version: str
    weights_version: str
    presets: Mapping[str, Mapping[str, float]]
    t_go: float
    t_no: float
    floor: float
    conf_min: float
    w_mean_conf: float
    w_sources: float
    sources_saturation: int
    min_sources: int
    min_platforms: int
    duplicate_min_differentiation: float
    penalty_per_objection: float
    max_penalty: float
    confidence_penalty: float
    weight_shift: float
    score_shift: float
    whatif_step: float
    max_suggestions: int
    scope_reductions: tuple[float, ...]

    @classmethod
    def from_dict(cls, data: Mapping[str, Any]) -> EngineConfig:
        try:
            presets_raw = data["presets"]
            thr = data["thresholds"]
            conf = data["confidence"]
            gates = data["gates"]
            chal = data["challenge"]
            sens = data["sensitivity"]
        except KeyError as e:
            raise EngineInputError(f"verdict config is missing section {e}") from e
        whatif = data.get("whatif") or {}

        presets: dict[str, Mapping[str, float]] = {}
        for goal, w in presets_raw.items():
            presets[str(goal)] = MappingProxyType(check_weights(w, f"presets.{goal}"))

        t_go = float(thr["T_go"])
        t_no = float(thr["T_no"])
        if not 0 <= t_no <= t_go <= 100:
            raise EngineInputError("thresholds must satisfy 0 <= T_no <= T_go <= 100")
        reductions = tuple(float(x) for x in whatif.get("scope_reductions",
                                                         [0.9, 0.8, 0.7, 0.6, 0.5]))
        if any(not 0 < r < 1 for r in reductions):
            raise EngineInputError("whatif.scope_reductions must be fractions in (0, 1)")
        cfg = cls(
            engine_version=str(data.get("engine_version", "m11@v1")),
            weights_version=str(data.get("weights_version", "w1")),
            presets=MappingProxyType(presets),
            t_go=t_go,
            t_no=t_no,
            floor=float(thr["floor"]),
            conf_min=float(conf["min"]),
            w_mean_conf=float(conf["w_mean_conf"]),
            w_sources=float(conf["w_sources"]),
            sources_saturation=int(conf["sources_saturation"]),
            min_sources=int(gates["min_sources"]),
            min_platforms=int(gates["min_platforms"]),
            duplicate_min_differentiation=float(gates["duplicate_min_differentiation"]),
            penalty_per_objection=float(chal["penalty_per_objection"]),
            max_penalty=float(chal["max_penalty"]),
            confidence_penalty=float(chal["confidence_penalty"]),
            weight_shift=float(sens["weight_shift"]),
            score_shift=float(sens["score_shift"]),
            whatif_step=float(whatif.get("step", 0.5)),
            max_suggestions=int(whatif.get("max_suggestions", 3)),
            scope_reductions=tuple(sorted(reductions, reverse=True)),
        )
        if cfg.sources_saturation <= 0:
            raise EngineInputError("confidence.sources_saturation must be > 0")
        if not 0 < cfg.weight_shift < 1:
            raise EngineInputError("sensitivity.weight_shift must be in (0, 1)")
        if cfg.whatif_step <= 0:
            raise EngineInputError("whatif.step must be > 0")
        return cfg

    def thresholds(self) -> dict[str, float]:
        return {"T_go": self.t_go, "T_no": self.t_no, "floor": self.floor}

    def to_dict(self) -> dict[str, Any]:
        """The config as plain JSON (GET /config); same shape as config/verdict.yaml."""
        return {
            "engine_version": self.engine_version,
            "weights_version": self.weights_version,
            "presets": {g: dict(w) for g, w in self.presets.items()},
            "thresholds": self.thresholds(),
            "confidence": {
                "min": self.conf_min,
                "w_mean_conf": self.w_mean_conf,
                "w_sources": self.w_sources,
                "sources_saturation": self.sources_saturation,
            },
            "gates": {
                "min_sources": self.min_sources,
                "min_platforms": self.min_platforms,
                "duplicate_min_differentiation": self.duplicate_min_differentiation,
            },
            "challenge": {
                "penalty_per_objection": self.penalty_per_objection,
                "max_penalty": self.max_penalty,
                "confidence_penalty": self.confidence_penalty,
            },
            "sensitivity": {"weight_shift": self.weight_shift, "score_shift": self.score_shift},
            "whatif": {
                "step": self.whatif_step,
                "max_suggestions": self.max_suggestions,
                "scope_reductions": list(self.scope_reductions),
            },
        }
