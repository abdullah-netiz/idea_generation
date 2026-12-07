"""M8 Idea Generator Agents service: Ideator, Gap Analyst, Skeptic debate."""

from __future__ import annotations

from typing import Any

from common.app import create_app
from contracts import EvidenceItem, StudentProfile
from fastapi import APIRouter, Header
from pydantic import BaseModel, Field

from .debate import run_debate, skeptic_object_for_idea


class DebateRequest(BaseModel):
    run_id: str | None = None
    profile: StudentProfile
    niches: list[dict[str, Any]] = Field(default_factory=list)
    gaps: list[dict[str, Any]] = Field(default_factory=list)
    rounds_max: int = 3
    niche_hint: str | None = None


class ChallengeObjectRequest(BaseModel):
    run_id: str | None = None
    idea: str
    claim: str | None = None
    evidence: list[EvidenceItem] = Field(default_factory=list)


router = APIRouter()


@router.post("/debate")
async def debate_route(
    req: DebateRequest,
    x_run_id: str | None = Header(default=None),
) -> dict[str, Any]:
    return await run_debate(
        run_id=req.run_id or x_run_id,
        profile=req.profile,
        niches=req.niches,
        gaps=req.gaps,
        rounds_max=req.rounds_max,
        niche_hint=req.niche_hint,
    )


@router.post("/challenge-objections")
async def challenge_objections_route(
    req: ChallengeObjectRequest,
    x_run_id: str | None = Header(default=None),
) -> dict[str, Any]:
    objs = await skeptic_object_for_idea(
        run_id=req.run_id or x_run_id,
        idea=req.idea,
        claim=req.claim,
        evidence=req.evidence,
    )
    return {"objections": objs}


app = create_app("ideation")
app.include_router(router)
