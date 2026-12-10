"""M3 Orchestrator API: Validate, Discover, Answer, Approve, What-If, and Challenge."""

from __future__ import annotations

import asyncio
import logging
import uuid
from contextlib import asynccontextmanager
from typing import Any

from common.app import create_app
from common.cache import get_redis
from contracts import DIMENSIONS, StudentProfile, Verdict, VerdictRequest, WhatIfRequest
from fastapi import APIRouter, HTTPException, Query
from pydantic import BaseModel, Field

from .fsm import EventEmitter, RunContext
from .workflows import Clients, build_discover_machine, build_validate_machine

log = logging.getLogger(__name__)

# In-process store mirrors M2 runs.context for fast tests & local fallback
_RUNS: dict[str, RunContext] = {}
_BG_TASKS: set[asyncio.Task[Any]] = set()


class ValidateRunRequest(BaseModel):
    run_id: str | None = None
    user_id: str = "eval_user"
    idea_id: str | None = None
    idea: str
    profile: StudentProfile | None = None
    skip_clarify: bool = False


class DiscoverRunRequest(BaseModel):
    run_id: str | None = None
    user_id: str = "anon"
    niche_hint: str | None = None
    profile: StudentProfile | None = None


class AnswerRequest(BaseModel):
    answers: dict[str, str] = Field(default_factory=dict)


class ApproveRequest(BaseModel):
    decision: str  # "approve" | "decline"


class WhatIfIn(BaseModel):
    change_index: int = 0
    user_id: str = "anon"


class ChallengeIn(BaseModel):
    claim: str
    user_id: str = "anon"
    # dimension whose claim is challenged; older clients send only the claim, which is then
    # matched against the stored reasons of the latest verdict
    dimension: str | None = None


def resolve_challenge_dimension(
    claim: str, dimension: str | None, scores: list[dict[str, Any]]
) -> str | None:
    """Dimension an accepted objection applies to (None if it cannot be told)."""
    if dimension in DIMENSIONS:
        return dimension
    want = " ".join(claim.lower().split())
    for sc in scores:
        reason = " ".join(str(sc.get("reason") or "").lower().split())
        if reason and (reason == want or want in reason or reason in want):
            return str(sc.get("dimension"))
    return None


async def _get_redis_safe() -> Any:
    try:
        r = get_redis()
        await r.ping()
        return r
    except Exception:
        return None


async def _persist_to_profile(clients: Clients, ctx: RunContext) -> None:
    _RUNS[ctx.run_id] = ctx
    payload = {
        "state": ctx.state,
        "status": ctx.status,
        "result": ctx.result,
        "context": ctx.model_dump(mode="json"),
    }
    try:
        await clients.profile.patch_json(f"/runs/{ctx.run_id}", payload)
    except Exception:
        try:
            await clients.profile.post_json(
                "/runs",
                {
                    "run_id": ctx.run_id,
                    "user_id": ctx.user_id,
                    "kind": ctx.kind,
                    **payload,
                },
            )
        except Exception as exc:
            log.debug("profile run persist skipped: %s", exc)


async def _load_profile(clients: Clients, user_id: str) -> StudentProfile:
    try:
        raw = await clients.profile.get_json(f"/profiles/{user_id}")
        return StudentProfile.model_validate(raw)
    except Exception:
        return StudentProfile(
            user_id=user_id,
            skills=["python"],
            hours_per_week=10,
            weeks_available=10,
            team_size=1,
            compute="laptop",
            goal="portfolio",
        )


async def _load_run_ctx(clients: Clients, run_id: str) -> RunContext:
    if run_id in _RUNS:
        return _RUNS[run_id]
    try:
        raw = await clients.profile.get_json(f"/runs/{run_id}")
        if isinstance(raw, dict) and raw.get("context"):
            return RunContext.model_validate(raw["context"])
    except Exception as exc:
        raise HTTPException(404, {"error": "run_not_found", "detail": str(exc)}) from exc
    raise HTTPException(404, {"error": "run_not_found", "detail": f"run {run_id} not found"})


async def _execute_ctx(ctx: RunContext) -> RunContext:
    redis_c = await _get_redis_safe()
    clients = Clients(redis_c)
    emitter = EventEmitter(redis_c)
    try:

        async def persist(c: RunContext) -> None:
            await _persist_to_profile(clients, c)

        machine = (
            build_discover_machine(clients, emitter, persist)
            if ctx.kind == "discover"
            else build_validate_machine(clients, emitter, persist)
        )
        return await machine.execute(ctx)
    finally:
        await clients.aclose()


def _spawn(ctx: RunContext) -> None:
    task = asyncio.create_task(_execute_ctx(ctx))
    _BG_TASKS.add(task)
    task.add_done_callback(_BG_TASKS.discard)


router = APIRouter()


@router.post("/runs/validate")
async def start_validate(
    req: ValidateRunRequest,
    sync: bool = Query(default=False),
) -> dict[str, Any]:
    run_id = req.run_id or f"run_{uuid.uuid4().hex[:10]}"
    redis_c = await _get_redis_safe()
    clients = Clients(redis_c)
    try:
        prof = req.profile or await _load_profile(clients, req.user_id)
        idea_id = req.idea_id or f"idea_{uuid.uuid4().hex[:8]}"
        ctx = RunContext(
            run_id=run_id,
            user_id=prof.user_id,
            kind="validate",
            profile=prof,
            idea_id=idea_id,
            version=1,
            idea_text=req.idea,
            state="intake",
            data={"skip_clarify": sync or req.skip_clarify},
        )
        await _persist_to_profile(clients, ctx)
    finally:
        await clients.aclose()

    if sync:
        done_ctx = await _execute_ctx(ctx)
        if done_ctx.result is None:
            raise HTTPException(502, {"error": "validate_failed", "detail": done_ctx.error})
        return done_ctx.result

    _spawn(ctx)
    return {"run_id": run_id, "idea_id": idea_id, "status": "running"}


@router.post("/runs/discover")
async def start_discover(
    req: DiscoverRunRequest,
    sync: bool = Query(default=False),
) -> dict[str, Any]:
    run_id = req.run_id or f"run_{uuid.uuid4().hex[:10]}"
    redis_c = await _get_redis_safe()
    clients = Clients(redis_c)
    try:
        prof = req.profile or await _load_profile(clients, req.user_id)
        ctx = RunContext(
            run_id=run_id,
            user_id=prof.user_id,
            kind="discover",
            profile=prof,
            niche_hint=req.niche_hint,
            state="niches",
        )
        await _persist_to_profile(clients, ctx)
    finally:
        await clients.aclose()

    if sync:
        done_ctx = await _execute_ctx(ctx)
        return {"run_id": run_id, "status": done_ctx.status, "result": done_ctx.result}

    _spawn(ctx)
    return {"run_id": run_id, "status": "running"}


@router.get("/runs/{run_id}")
async def get_run_status(run_id: str) -> dict[str, Any]:
    redis_c = await _get_redis_safe()
    clients = Clients(redis_c)
    try:
        ctx = await _load_run_ctx(clients, run_id)
        return {
            "run_id": ctx.run_id,
            "kind": ctx.kind,
            "state": ctx.state,
            "status": ctx.status,
            "questions": ctx.data.get("questions", []),
            "pending_approval": ctx.data.get("pending_approval"),
            "result": ctx.result,
            "error": ctx.error,
        }
    finally:
        await clients.aclose()


@router.post("/runs/{run_id}/answer")
async def answer_run(run_id: str, req: AnswerRequest) -> dict[str, Any]:
    redis_c = await _get_redis_safe()
    clients = Clients(redis_c)
    try:
        ctx = await _load_run_ctx(clients, run_id)
        ctx.answers.update(req.answers)
        ctx.status = "running"
        ctx.state = "clarify"
    finally:
        await clients.aclose()

    _spawn(ctx)
    return {"run_id": run_id, "status": "running"}


@router.post("/runs/{run_id}/approve")
async def approve_run(run_id: str, req: ApproveRequest) -> dict[str, Any]:
    redis_c = await _get_redis_safe()
    clients = Clients(redis_c)
    try:
        ctx = await _load_run_ctx(clients, run_id)
        decision = req.decision.strip().lower()
        approved = decision in {"approve", "approved", "yes"}
        ctx.approved = approved
        ctx.declined = not approved
        ctx.status = "running"
        ctx.state = "scorers" if ctx.kind == "validate" else "debate"
        try:
            await clients.profile.post_json(
                "/approvals",
                {
                    "run_id": run_id,
                    "action": (ctx.data.get("pending_approval") or {}).get("action", "step"),
                    "cost_estimate": float(
                        (ctx.data.get("pending_approval") or {}).get("estimate_usd", 0.0)
                    ),
                    "decision": "approved" if approved else "rejected",
                },
            )
        except Exception:
            pass
    finally:
        await clients.aclose()

    _spawn(ctx)
    return {"run_id": run_id, "status": "running"}


@router.post("/ideas/{idea_id}/whatif", response_model=Verdict)
async def whatif_idea(idea_id: str, req: WhatIfIn) -> Verdict:
    redis_c = await _get_redis_safe()
    clients = Clients(redis_c)
    run_id = f"run_{uuid.uuid4().hex[:10]}"
    try:
        verdicts = await clients.profile.get_json(f"/ideas/{idea_id}/verdicts")
        if not verdicts:
            raise HTTPException(404, {"error": "verdict_not_found"})
        latest = verdicts[-1]
        profile = await _load_profile(clients, req.user_id)
        changes = latest.get("what_would_make_go") or []
        selected = changes[req.change_index] if 0 <= req.change_index < len(changes) else None
        change_desc = selected["change"] if selected else "Narrow target scope"
        new_ver_num = int(latest.get("version", 1)) + 1
        try:
            await clients.profile.post_json(
                f"/ideas/{idea_id}/versions",
                {
                    "text": f"What-If v{new_ver_num}: {change_desc}",
                    "parent_version": new_ver_num - 1,
                },
            )
        except Exception:
            pass

        score_changes: dict[str, float] = {}
        if selected and selected.get("dimension") and selected.get("delta") is not None:
            dim = str(selected["dimension"])
            delta = float(selected["delta"])
            cur = next(
                (
                    float(s["score"])
                    for s in latest["scores"]
                    if s["dimension"] == dim and s.get("score") is not None
                ),
                0.0,
            )
            score_changes[dim] = round(min(5.0, max(0.0, cur + delta)), 2)

        base_req = VerdictRequest(
            idea_id=idea_id,
            version=new_ver_num,
            run_id=run_id,
            profile=profile,
            scores=latest["scores"],
            n_sources=latest["n_sources"],
            n_platforms=latest["n_platforms"],
            rubrics_version=str(latest.get("versions", {}).get("rubrics", "r2")),
        )
        wreq = WhatIfRequest(base=base_req, score_changes=score_changes).model_dump(mode="json")
        v_raw = await clients.verdict.post_json("/whatif", wreq)
        v_obj = Verdict.model_validate(v_raw)
        try:
            await clients.profile.post_json("/verdicts", v_obj.model_dump(mode="json"))
        except Exception:
            pass
        return v_obj
    finally:
        await clients.aclose()


@router.post("/ideas/{idea_id}/challenge", response_model=Verdict)
async def challenge_idea(idea_id: str, req: ChallengeIn) -> Verdict:
    redis_c = await _get_redis_safe()
    clients = Clients(redis_c)
    run_id = f"run_{uuid.uuid4().hex[:10]}"
    try:
        verdicts = await clients.profile.get_json(f"/ideas/{idea_id}/verdicts")
        if not verdicts:
            raise HTTPException(404, {"error": "verdict_not_found"})
        latest = verdicts[-1]
        dimension = resolve_challenge_dimension(
            req.claim, req.dimension, latest.get("scores") or []
        )
        if dimension is None:
            raise HTTPException(422, {"error": "dimension_required"})
        profile = await _load_profile(clients, req.user_id)
        # the Skeptic must see the idea itself, not only the challenged claim
        idea_text = req.claim
        try:
            rec = await clients.profile.get_json(f"/ideas/{idea_id}")
            idea_text = str((rec.get("version") or {}).get("text") or idea_text)
        except Exception as exc:  # the challenge still works on the claim alone
            log.info("idea text for challenge not loaded (%s)", exc)

        # Search KB for evidence about the claim, then let Skeptic + Critic evaluate
        search_res = await clients.kb.post_json(
            "/search", {"query": req.claim, "k": 5, "mode": "hybrid_rerank"}
        )
        ev_items = search_res.get("items") or []
        obj_res = await clients.ideation.post_json(
            "/challenge-objections",
            {"run_id": run_id, "idea": idea_text, "claim": req.claim, "evidence": ev_items},
        )
        accepted = obj_res.get("objections") or []
        # objections answer the challenged claim, so they apply to that claim's dimension
        mapped = [
            {
                "dimension": dimension,
                "claim": o["claim"],
                "evidence_ids": o.get("evidence_ids", []),
            }
            for o in accepted
        ]
        new_ver_num = int(latest.get("version", 1)) + 1
        v_raw = await clients.verdict.post_json(
            "/challenge-apply",
            {
                "idea_id": idea_id,
                "version": new_ver_num,
                "run_id": run_id,
                "profile": profile.model_dump(mode="json"),
                "scores": latest["scores"],
                "n_sources": latest["n_sources"],
                "n_platforms": latest["n_platforms"],
                "accepted_objections": mapped,
            },
        )
        v_obj = Verdict.model_validate(v_raw)
        try:
            await clients.profile.post_json("/verdicts", v_obj.model_dump(mode="json"))
        except Exception:
            pass
        return v_obj
    finally:
        await clients.aclose()


@asynccontextmanager
async def lifespan(_: Any) -> Any:
    yield
    for t in list(_BG_TASKS):
        t.cancel()


app = create_app("orchestrator", lifespan=lifespan)
app.include_router(router)
