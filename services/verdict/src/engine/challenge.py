"""Apply objections accepted by the critic (M12).

Per dimension: score -0.5 per objection, capped at -1.0 in total, floored at 0;
confidence -0.1 per objection, floored at 0.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, replace

from contracts import DIMENSIONS

from .config import EngineConfig
from .inputs import Dim


@dataclass(frozen=True)
class AppliedChange:
    dimension: str
    objections: int
    score_before: float | None
    score_after: float | None
    confidence_before: float
    confidence_after: float

    def describe(self) -> str:
        if self.score_before is None or self.score_after is None:
            score = "score n/a"
        else:
            score = f"score {self.score_before:.2f}→{self.score_after:.2f}"
        return (
            f"challenge: {self.dimension} {score}, confidence "
            f"{self.confidence_before:.2f}→{self.confidence_after:.2f} "
            f"({self.objections} accepted objection{'s' if self.objections != 1 else ''})"
        )


def apply_challenge(
    dims: Mapping[str, Dim], objections: Mapping[str, int], cfg: EngineConfig
) -> tuple[dict[str, Dim], list[AppliedChange]]:
    """Return the challenged dimension scores and the list of applied changes."""
    out = dict(dims)
    changes: list[AppliedChange] = []
    for name in DIMENSIONS:
        n = objections.get(name, 0)
        if n <= 0 or name not in dims:
            continue
        d = dims[name]
        penalty = min(cfg.max_penalty, cfg.penalty_per_objection * n)
        new_score = None if d.score is None else max(0.0, d.score - penalty)
        new_conf = max(0.0, d.confidence - cfg.confidence_penalty * n)
        out[name] = replace(d, score=new_score, confidence=new_conf)
        changes.append(AppliedChange(name, n, d.score, new_score, d.confidence, new_conf))
    return out, changes
