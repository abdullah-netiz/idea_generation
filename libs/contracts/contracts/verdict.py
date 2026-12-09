from typing import Literal

from pydantic import Field

from ._base import Strict
from .profile import StudentProfile
from .score import DimensionScore

VerdictLabel = Literal["GO", "PIVOT", "NO-GO", "INSUFFICIENT_EVIDENCE"]
Stability = Literal["STABLE", "BORDERLINE"]
GateStatus = Literal["pass", "fail", "skipped"]


class GateResult(Strict):
    evidence: GateStatus
    feasibility: GateStatus
    risk: GateStatus
    duplicate: GateStatus
    detail: dict[str, str] = {}


class WhatIfChange(Strict):
    change: str
    dimension: str | None = None
    delta: float | None = None
    new_score: float | None = None
    new_verdict: VerdictLabel
    stable: bool


class Objection(Strict):
    """An objection already accepted by the critic (M12) as evidence-backed."""

    dimension: str
    claim: str
    evidence_ids: list[str] = Field(min_length=1)


class VerdictRequest(Strict):
    """Body of M11 POST /verdict (and the base of /whatif, /sensitivity)."""

    idea_id: str
    version: int = 1
    run_id: str
    profile: StudentProfile
    scores: list[DimensionScore]
    n_sources: int = Field(ge=0)
    n_platforms: int = Field(ge=0)
    accepted_objections: list[Objection] = []
    weights_override: dict[str, float] | None = None
    rubrics_version: str = "r1"


class Verdict(Strict):
    idea_id: str
    version: int
    run_id: str
    verdict: VerdictLabel
    stability: Stability | None = None
    score: float | None = None
    confidence: float
    gates: GateResult
    weights: dict[str, float]
    thresholds: dict[str, float]
    scores: list[DimensionScore]
    weakest_dimension: str | None = None
    reasons: list[str] = []
    flips: list[str] = []
    what_would_make_go: list[WhatIfChange] = []
    sensitivity: dict[str, int] = {}
    versions: dict[str, str] = {}
    n_sources: int
    n_platforms: int
    # True when M3 served this verdict from its Redis verdict cache (the UI shows a badge).
    cache_hit: bool = False


class WhatIfRequest(Strict):
    """Body of M11 POST /whatif: apply explicit changes, or search for the smallest change."""

    base: VerdictRequest
    score_changes: dict[str, float] = {}  # dimension -> new score
    estimated_hours: int | None = None
    profile_changes: dict[str, int] = {}  # e.g. {"hours_per_week": 15}
