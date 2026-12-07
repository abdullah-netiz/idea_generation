from typing import Literal

from pydantic import Field, model_validator

from ._base import Strict
from .evidence import EvidenceItem
from .profile import StudentProfile

Dimension = Literal[
    "demand_pain", "competition", "differentiation", "feasibility", "risk", "learning"
]
DIMENSIONS: tuple[str, ...] = (
    "demand_pain",
    "competition",
    "differentiation",
    "feasibility",
    "risk",
    "learning",
)
# floor and abstention rules apply to these (Project §5.3: "first five dimensions")
GATED_DIMENSIONS: tuple[str, ...] = DIMENSIONS[:5]


class DimensionScore(Strict):
    dimension: Dimension
    score: float | None = Field(default=None, ge=0, le=5)
    confidence: float = Field(ge=0, le=1)
    evidence_ids: list[str] = []
    features: dict[str, float] = {}
    reason: str = ""
    rubric_version: str
    model: str
    abstained: bool = False
    # gate inputs produced by specific scorers
    estimated_hours: int | None = None  # feasibility scorer
    risk_blocker: str | None = None  # risk scorer
    duplicate_of: str | None = None  # competition scorer

    @model_validator(mode="after")
    def _evidence_rule(self) -> "DimensionScore":
        if self.abstained:
            if self.score is not None:
                raise ValueError("an abstained score must have score=None")
            return self
        if self.score is None:
            raise ValueError("score is required unless abstained=True")
        if not self.evidence_ids:
            raise ValueError("a score must cite at least one evidence id (or abstain)")
        return self


class ScoreRequest(Strict):
    """Body of M10 POST /score."""

    rubric_id: str  # "demand_pain@v1"
    idea: str
    profile: StudentProfile | None = None
    evidence: list[EvidenceItem]
    features: dict[str, float] = {}
