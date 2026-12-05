"""Shared schemas. Every service validates its inputs and outputs with these models."""

from .card import IdeaCard
from .evidence import EvidenceItem, SearchRequest, SearchResponse
from .idea import Idea, IdeaCreate, IdeaVersion, IdeaVersionCreate
from .profile import ProfileUpdate, StudentProfile
from .run import RunEvent, RunStatus
from .score import DIMENSIONS, GATED_DIMENSIONS, DimensionScore, ScoreRequest
from .trace import TraceBatch, TraceRecord
from .verdict import (
    GateResult,
    Objection,
    Verdict,
    VerdictRequest,
    WhatIfChange,
    WhatIfRequest,
)

__all__ = [
    "DIMENSIONS",
    "GATED_DIMENSIONS",
    "DimensionScore",
    "EvidenceItem",
    "GateResult",
    "Idea",
    "IdeaCard",
    "IdeaCreate",
    "IdeaVersion",
    "IdeaVersionCreate",
    "Objection",
    "ProfileUpdate",
    "RunEvent",
    "RunStatus",
    "ScoreRequest",
    "SearchRequest",
    "SearchResponse",
    "StudentProfile",
    "TraceBatch",
    "TraceRecord",
    "Verdict",
    "VerdictRequest",
    "WhatIfChange",
    "WhatIfRequest",
]
