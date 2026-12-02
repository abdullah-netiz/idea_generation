"""Internal, immutable decision inputs.

The engine converts a VerdictRequest once into `Inputs` (plain frozen dataclasses) so that the
many re-decisions of sensitivity analysis and what-if search are cheap and side-effect free.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, replace
from types import MappingProxyType

from contracts import DIMENSIONS, VerdictRequest

from .config import EngineConfig
from .errors import EngineInputError
from .scoring import resolve_weights


@dataclass(frozen=True)
class Dim:
    dimension: str
    score: float | None
    confidence: float
    abstained: bool = False
    estimated_hours: int | None = None
    risk_blocker: str | None = None
    duplicate_of: str | None = None

    @property
    def available(self) -> bool:
        """A usable, evidence-backed score."""
        return not self.abstained and self.score is not None


@dataclass(frozen=True)
class Inputs:
    dims: Mapping[str, Dim]
    weights: Mapping[str, float]  # full six-dimension weights (preset or override), sum 100
    hours_per_week: int
    weeks_available: int
    team_size: int
    n_sources: int
    n_platforms: int
    objections: Mapping[str, int]  # dimension -> number of accepted objections

    @property
    def available_hours(self) -> int:
        return self.hours_per_week * self.weeks_available * self.team_size

    def with_dim(self, dim: Dim) -> Inputs:
        dims = dict(self.dims)
        dims[dim.dimension] = dim
        return replace(self, dims=MappingProxyType(dims))

    def with_weights(self, weights: Mapping[str, float]) -> Inputs:
        return replace(self, weights=MappingProxyType(dict(weights)))


def inputs_from_request(req: VerdictRequest, cfg: EngineConfig) -> Inputs:
    dims: dict[str, Dim] = {}
    for s in req.scores:
        if s.dimension in dims:
            raise EngineInputError(f"dimension {s.dimension!r} appears more than once in scores")
        dims[s.dimension] = Dim(
            dimension=s.dimension,
            score=None if s.abstained else s.score,
            confidence=float(s.confidence),
            abstained=s.abstained or s.score is None,
            estimated_hours=s.estimated_hours,
            risk_blocker=s.risk_blocker,
            duplicate_of=s.duplicate_of,
        )
    objections: dict[str, int] = {}
    for o in req.accepted_objections:
        if o.dimension not in DIMENSIONS:
            raise EngineInputError(f"objection names unknown dimension {o.dimension!r}")
        objections[o.dimension] = objections.get(o.dimension, 0) + 1
    weights = resolve_weights(req.profile.goal, req.weights_override, cfg)
    return Inputs(
        dims=MappingProxyType(dims),
        weights=MappingProxyType(weights),
        hours_per_week=req.profile.hours_per_week,
        weeks_available=req.profile.weeks_available,
        team_size=req.profile.team_size,
        n_sources=req.n_sources,
        n_platforms=req.n_platforms,
        objections=MappingProxyType(objections),
    )
