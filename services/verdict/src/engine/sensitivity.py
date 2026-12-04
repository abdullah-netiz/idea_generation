"""Sensitivity analysis: 14 re-decisions.

12 weight runs: each of the six weights x(1 + shift) and x(1 - shift); the difference is shared
proportionally among the other five weights so the total stays 100.
2 score runs: the least-confident non-abstained score +-score_shift, clamped to [0, 5].
Each run is re-decided without sensitivity/what-if; runs whose label differs are "flips".
"""

from __future__ import annotations

import math
from collections.abc import Mapping
from dataclasses import dataclass, replace

from contracts import DIMENSIONS

from .challenge import apply_challenge
from .config import EngineConfig
from .core import DIM_INDEX, Outcome, evaluate
from .inputs import Inputs


@dataclass(frozen=True)
class SensitivityRun:
    description: str
    label: str
    score: float | None
    flipped: bool


@dataclass(frozen=True)
class SensitivityResult:
    runs: int
    flipped: int
    flips: tuple[str, ...]
    details: tuple[SensitivityRun, ...]

    @property
    def stability(self) -> str:
        return "STABLE" if self.flipped == 0 else "BORDERLINE"


def shift_weight(weights: Mapping[str, float], dim: str, factor: float) -> dict[str, float]:
    """Multiply weights[dim] by factor and take/give the difference proportionally from/to the
    other dimensions, so the sum is unchanged. The new weight is capped at the total."""
    old = weights[dim]
    rest = math.fsum(weights[d] for d in DIMENSIONS if d != dim)
    new = min(old * factor, old + rest)
    diff = new - old
    if rest <= 0:  # nothing to share with: the set cannot change
        return {d: float(weights[d]) for d in DIMENSIONS}
    return {d: (new if d == dim else weights[d] - diff * weights[d] / rest) for d in DIMENSIONS}


def _pct(shift: float) -> str:
    return f"{round(shift * 100):d}%"


def weight_variants(weights: Mapping[str, float], cfg: EngineConfig) -> list[tuple[str, dict]]:
    out: list[tuple[str, dict]] = []
    for d in DIMENSIONS:
        out.append(
            (
                f"{d} weight +{_pct(cfg.weight_shift)}",
                shift_weight(weights, d, 1 + cfg.weight_shift),
            )
        )
        out.append(
            (
                f"{d} weight −{_pct(cfg.weight_shift)}",
                shift_weight(weights, d, 1 - cfg.weight_shift),
            )
        )
    return out


def least_confident(inp: Inputs, cfg: EngineConfig) -> str | None:
    """Least-confident non-abstained dimension (after challenge); ties -> dimension order."""
    eff, _ = apply_challenge(inp.dims, inp.objections, cfg)
    cands = [d for d in DIMENSIONS if d in eff and eff[d].available]
    if not cands:
        return None
    return min(cands, key=lambda d: (eff[d].confidence, DIM_INDEX[d]))


def _num(x: float) -> str:
    s = f"{x:.2f}"
    return s[:-1] if s.endswith("0") else s


def variants(inp: Inputs, cfg: EngineConfig) -> list[tuple[str, Inputs]]:
    out = [(desc, inp.with_weights(w)) for desc, w in weight_variants(inp.weights, cfg)]
    target = least_confident(inp, cfg)
    if target is not None:
        d = inp.dims[target]
        assert d.score is not None
        for sign, sym in ((+1, "+"), (-1, "−")):
            new = min(5.0, max(0.0, d.score + sign * cfg.score_shift))
            desc = f"{target} score {sym}{cfg.score_shift:g} ({_num(d.score)}→{_num(new)})"
            out.append((desc, inp.with_dim(replace(d, score=new))))
    return out


def run_sensitivity(
    inp: Inputs, cfg: EngineConfig, base: Outcome | None = None
) -> SensitivityResult:
    base = base or evaluate(inp, cfg)
    details: list[SensitivityRun] = []
    flips: list[str] = []
    for desc, v in variants(inp, cfg):
        o = evaluate(v, cfg)
        flipped = o.label != base.label
        details.append(SensitivityRun(desc, o.label, o.score, flipped))
        if flipped:
            shown = f" ({o.score:.1f})" if o.score is not None else ""
            flips.append(f"{desc} → {o.label}{shown}")
    return SensitivityResult(len(details), len(flips), tuple(flips), tuple(details))
