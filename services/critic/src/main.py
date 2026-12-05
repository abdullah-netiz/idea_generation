"""M12 Critic and Guardrails service."""

from __future__ import annotations

from common.app import create_app
from fastapi import APIRouter, Header, Query
from pydantic import BaseModel, Field

from .claims import ClaimCheckResult, ClaimIn, verify_claims
from .guardrails import check_input_rail, evaluate_approval_policy, sanitize_text


class CheckRequest(BaseModel):
    claims: list[ClaimIn] = Field(default_factory=list)


class CheckResponse(BaseModel):
    results: list[ClaimCheckResult]


class SanitizeRequest(BaseModel):
    texts: list[str] = Field(default_factory=list)
    source: str = "evidence"


class SanitizeResponse(BaseModel):
    clean_texts: list[str]
    blocked_count: int
    flagged_indices: list[int]


class InputRailRequest(BaseModel):
    text: str
    max_length: int = 4000


class InputRailResponse(BaseModel):
    allowed: bool
    reason: str | None = None
    sanitized_text: str
    pii_masked: int


class ApprovalPolicyRequest(BaseModel):
    estimate_usd: float = Field(ge=0.0)
    spent_usd: float = Field(ge=0.0)
    approved: bool = False


class ApprovalPolicyResponse(BaseModel):
    decision: str
    reason: str
    remaining_hard_usd: float


router = APIRouter()


@router.post("/check", response_model=CheckResponse)
async def check_route(
    req: CheckRequest,
    x_run_id: str | None = Header(default=None),
    run_id: str | None = Query(default=None),
) -> CheckResponse:
    return CheckResponse(results=await verify_claims(req.claims, run_id=run_id or x_run_id))


@router.post("/sanitize-check", response_model=SanitizeResponse)
async def sanitize_check_route(req: SanitizeRequest) -> SanitizeResponse:
    clean_texts: list[str] = []
    blocked_total = 0
    flagged: list[int] = []
    for idx, txt in enumerate(req.texts):
        cleaned, n = sanitize_text(txt, source=req.source)
        clean_texts.append(cleaned)
        if n > 0:
            blocked_total += n
            flagged.append(idx)
    return SanitizeResponse(
        clean_texts=clean_texts, blocked_count=blocked_total, flagged_indices=flagged
    )


@router.post("/input-rail", response_model=InputRailResponse)
async def input_rail_route(req: InputRailRequest) -> InputRailResponse:
    allowed, reason, sanitized, pii = check_input_rail(req.text, max_length=req.max_length)
    return InputRailResponse(
        allowed=allowed, reason=reason, sanitized_text=sanitized, pii_masked=pii
    )


@router.post("/approval-policy", response_model=ApprovalPolicyResponse)
async def approval_policy_route(req: ApprovalPolicyRequest) -> ApprovalPolicyResponse:
    decision, reason, remaining = evaluate_approval_policy(
        estimate_usd=req.estimate_usd, spent_usd=req.spent_usd, approved=req.approved
    )
    return ApprovalPolicyResponse(
        decision=decision, reason=reason, remaining_hard_usd=remaining
    )


app = create_app("critic")
app.include_router(router)
