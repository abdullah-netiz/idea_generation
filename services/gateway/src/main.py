"""M1 API Gateway: public REST + SSE surface with auth, rate limits, and input rail."""

from __future__ import annotations

import json
import logging
from collections.abc import AsyncIterator
from typing import Any

from common.app import create_app
from common.cache import events_channel, events_list_key, get_redis
from common.http import ServiceClient, ServiceError
from common.settings import get_settings
from contracts import ProfileUpdate
from contracts.score import Dimension
from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, ConfigDict, Field, model_validator

from .auth import current_user_id, enforce_rate_limit

log = logging.getLogger(__name__)


class StrictIn(BaseModel):
    model_config = ConfigDict(extra="forbid")


class AuthIn(StrictIn):
    email: str = Field(min_length=3, max_length=254)
    password: str = Field(min_length=1, max_length=128)


class DiscoverIn(StrictIn):
    niche_hint: str | None = Field(default=None, max_length=200)


class ValidateIn(StrictIn):
    title: str | None = Field(default=None, max_length=200)
    text: str | None = Field(default=None, max_length=4000)
    idea: str | None = Field(default=None, max_length=4000)
    skip_clarify: bool = False

    @model_validator(mode="after")
    def _has_idea(self) -> ValidateIn:
        combined = self.idea or (
            f"{self.title}: {self.text}" if self.title and self.text else self.text or self.title
        )
        if not combined or len(combined.strip()) < 5:
            raise ValueError("idea text (or title + text) is required")
        return self

    def full_text(self) -> str:
        if self.idea:
            return self.idea.strip()
        if self.title and self.text:
            return f"{self.title.strip()}: {self.text.strip()}"
        return (self.text or self.title or "").strip()


class AnswerIn(StrictIn):
    answers: dict[str, str] = Field(default_factory=dict)


class ApproveIn(StrictIn):
    decision: str = Field(pattern="^(approve|decline)$")


class ChallengeIn(StrictIn):
    claim: str = Field(min_length=5, max_length=1000)
    dimension: Dimension | None = None


class WhatIfIn(StrictIn):
    change_index: int = Field(default=0, ge=0, le=10)


async def _redis_safe() -> Any:
    try:
        r = get_redis()
        await r.ping()
        return r
    except Exception:
        return None


def _raise_upstream(exc: ServiceError) -> None:
    status = exc.status or 502
    if status < 400:
        status = 502
    raise HTTPException(status, {"error": "upstream_error", "detail": exc.detail}) from exc


async def _check_input_rail(text: str) -> str:
    s = get_settings()
    critic = ServiceClient(s.critic_url, name="critic", timeout=10.0)
    try:
        res = await critic.post_json("/input-rail", {"text": text})
    except ServiceError as exc:
        _raise_upstream(exc)
    finally:
        await critic.aclose()
    if not res.get("allowed", True):
        raise HTTPException(
            422,
            {"error": "input_rejected", "detail": res.get("reason", "rejected by input rail")},
        )
    return str(res.get("sanitized_text", text))


router = APIRouter()


@router.post("/auth/register", status_code=201)
async def register(body: AuthIn) -> dict[str, Any]:
    s = get_settings()
    r = await _redis_safe()
    await enforce_rate_limit(r, bucket="general", subject=body.email, limit=30)
    prof = ServiceClient(s.profile_url, name="profile", timeout=10.0)
    try:
        user = await prof.post_json("/users", body.model_dump())
    except ServiceError as exc:
        _raise_upstream(exc)
    finally:
        await prof.aclose()
    from .auth import issue_token

    token = issue_token(user["user_id"], user["email"])
    return {
        "access_token": token,
        "token_type": "bearer",
        "user_id": user["user_id"],
        "email": user["email"],
    }


@router.post("/auth/login")
async def login(body: AuthIn) -> dict[str, Any]:
    s = get_settings()
    r = await _redis_safe()
    await enforce_rate_limit(r, bucket="general", subject=body.email, limit=30)
    prof = ServiceClient(s.profile_url, name="profile", timeout=10.0)
    try:
        ver = await prof.post_json("/users/verify", body.model_dump())
    except ServiceError as exc:
        if exc.status == 401:
            raise HTTPException(401, {"error": "invalid_credentials"}) from exc
        _raise_upstream(exc)
    finally:
        await prof.aclose()
    from .auth import issue_token

    token = issue_token(ver["user_id"], body.email)
    return {"access_token": token, "token_type": "bearer", "user_id": ver["user_id"]}


@router.get("/profile")
async def get_profile(user_id: str = Depends(current_user_id)) -> Any:
    s = get_settings()
    r = await _redis_safe()
    await enforce_rate_limit(r, bucket="general", subject=user_id, limit=30)
    prof = ServiceClient(s.profile_url, name="profile", timeout=10.0)
    try:
        return await prof.get_json(f"/profiles/{user_id}")
    except ServiceError as exc:
        _raise_upstream(exc)
    finally:
        await prof.aclose()


@router.put("/profile")
async def put_profile(body: ProfileUpdate, user_id: str = Depends(current_user_id)) -> Any:
    s = get_settings()
    r = await _redis_safe()
    await enforce_rate_limit(r, bucket="general", subject=user_id, limit=30)
    prof = ServiceClient(s.profile_url, name="profile", timeout=10.0)
    try:
        return await prof.put_json(f"/profiles/{user_id}", body.model_dump(mode="json"))
    except ServiceError as exc:
        _raise_upstream(exc)
    finally:
        await prof.aclose()


@router.post("/discover")
async def start_discover(body: DiscoverIn, user_id: str = Depends(current_user_id)) -> Any:
    s = get_settings()
    r = await _redis_safe()
    await enforce_rate_limit(r, bucket="runs", subject=user_id, limit=5)
    hint = await _check_input_rail(body.niche_hint) if body.niche_hint else None

    orch = ServiceClient(s.orchestrator_url, name="orchestrator", timeout=30.0)
    try:
        res = await orch.post_json("/runs/discover", {"user_id": user_id, "niche_hint": hint})
    except ServiceError as exc:
        _raise_upstream(exc)
    finally:
        await orch.aclose()
    if r is not None and isinstance(res, dict) and res.get("run_id"):
        await r.set(f"run_owner:{res['run_id']}", user_id, ex=86400)
    return res


@router.post("/validate")
async def start_validate(body: ValidateIn, user_id: str = Depends(current_user_id)) -> Any:
    s = get_settings()
    r = await _redis_safe()
    await enforce_rate_limit(r, bucket="runs", subject=user_id, limit=5)
    clean_idea = await _check_input_rail(body.full_text())
    title = (body.title or clean_idea[:80]).strip()

    prof = ServiceClient(s.profile_url, name="profile", timeout=10.0)
    idea_id: str | None = None
    try:
        created = await prof.post_json(
            "/ideas", {"user_id": user_id, "title": title, "text": clean_idea, "source": "own"}
        )
        idea_id = created["idea"]["id"]
    except ServiceError:
        idea_id = None
    finally:
        await prof.aclose()

    orch = ServiceClient(s.orchestrator_url, name="orchestrator", timeout=30.0)
    try:
        res = await orch.post_json(
            "/runs/validate",
            {
                "user_id": user_id,
                "idea_id": idea_id,
                "idea": clean_idea,
                "skip_clarify": body.skip_clarify,
            },
        )
    except ServiceError as exc:
        _raise_upstream(exc)
    finally:
        await orch.aclose()
    if r is not None and isinstance(res, dict) and res.get("run_id"):
        await r.set(f"run_owner:{res['run_id']}", user_id, ex=86400)
    return res


@router.get("/runs/{run_id}")
async def get_run(run_id: str, user_id: str = Depends(current_user_id)) -> Any:
    s = get_settings()
    orch = ServiceClient(s.orchestrator_url, name="orchestrator", timeout=15.0)
    try:
        return await orch.get_json(f"/runs/{run_id}")
    except ServiceError:
        prof = ServiceClient(s.profile_url, name="profile", timeout=10.0)
        try:
            return await prof.get_json(f"/runs/{run_id}")
        except ServiceError as exc:
            _raise_upstream(exc)
        finally:
            await prof.aclose()
    finally:
        await orch.aclose()


@router.get("/runs/{run_id}/events")
async def run_events_sse(run_id: str, user_id: str = Depends(current_user_id)) -> StreamingResponse:
    r = await _redis_safe()
    if r is not None:
        owner = await r.get(f"run_owner:{run_id}")
        if owner is not None and owner != user_id:
            raise HTTPException(403, {"error": "forbidden_run"})

    async def _stream() -> AsyncIterator[str]:
        if r is None:
            yield f"data: {json.dumps({'type': 'error', 'message': 'redis unavailable'})}\n\n"
            return

        sent_seqs: set[int] = set()
        history = await r.lrange(events_list_key(run_id), 0, -1)
        terminal = False
        for raw in history:
            try:
                ev = json.loads(raw)
                sent_seqs.add(int(ev.get("seq", -1)))
                if ev.get("type") in ("result", "error", "budget"):
                    terminal = True
            except Exception:
                pass
            yield f"data: {raw}\n\n"

        if terminal:
            return

        pubsub = r.pubsub()
        await pubsub.subscribe(events_channel(run_id))
        try:
            while True:
                msg = await pubsub.get_message(ignore_subscribe_messages=True, timeout=15.0)
                if msg is None:
                    yield ": ping\n\n"
                    continue
                raw = msg.get("data")
                if not isinstance(raw, str):
                    continue
                try:
                    ev = json.loads(raw)
                    seq = int(ev.get("seq", -1))
                    if seq in sent_seqs:
                        continue
                    sent_seqs.add(seq)
                    yield f"data: {raw}\n\n"
                    if ev.get("type") in ("result", "error", "budget"):
                        break
                except Exception:
                    yield f"data: {raw}\n\n"
        finally:
            await pubsub.unsubscribe(events_channel(run_id))
            await pubsub.aclose()

    return StreamingResponse(_stream(), media_type="text/event-stream")


@router.post("/runs/{run_id}/answer")
async def answer_run(run_id: str, body: AnswerIn, user_id: str = Depends(current_user_id)) -> Any:
    s = get_settings()
    orch = ServiceClient(s.orchestrator_url, name="orchestrator", timeout=60.0)
    try:
        return await orch.post_json(f"/runs/{run_id}/answer", body.model_dump())
    except ServiceError as exc:
        _raise_upstream(exc)
    finally:
        await orch.aclose()


@router.post("/runs/{run_id}/approve")
async def approve_run(run_id: str, body: ApproveIn, user_id: str = Depends(current_user_id)) -> Any:
    s = get_settings()
    orch = ServiceClient(s.orchestrator_url, name="orchestrator", timeout=60.0)
    try:
        return await orch.post_json(f"/runs/{run_id}/approve", body.model_dump())
    except ServiceError as exc:
        _raise_upstream(exc)
    finally:
        await orch.aclose()


@router.post("/ideas/{idea_id}/challenge")
async def challenge_idea(
    idea_id: str, body: ChallengeIn, user_id: str = Depends(current_user_id)
) -> Any:
    s = get_settings()
    clean_claim = await _check_input_rail(body.claim)
    orch = ServiceClient(s.orchestrator_url, name="orchestrator", timeout=60.0)
    try:
        return await orch.post_json(
            f"/ideas/{idea_id}/challenge",
            {"claim": clean_claim, "user_id": user_id, "dimension": body.dimension},
        )
    except ServiceError as exc:
        _raise_upstream(exc)
    finally:
        await orch.aclose()


@router.post("/ideas/{idea_id}/whatif")
async def whatif_idea(idea_id: str, body: WhatIfIn, user_id: str = Depends(current_user_id)) -> Any:
    s = get_settings()
    orch = ServiceClient(s.orchestrator_url, name="orchestrator", timeout=60.0)
    try:
        return await orch.post_json(
            f"/ideas/{idea_id}/whatif", {"change_index": body.change_index, "user_id": user_id}
        )
    except ServiceError as exc:
        _raise_upstream(exc)
    finally:
        await orch.aclose()


@router.get("/ideas")
async def list_ideas(user_id: str = Depends(current_user_id)) -> Any:
    s = get_settings()
    prof = ServiceClient(s.profile_url, name="profile", timeout=10.0)
    try:
        return await prof.get_json(f"/ideas?user_id={user_id}")
    except ServiceError as exc:
        _raise_upstream(exc)
    finally:
        await prof.aclose()


@router.get("/ideas/{idea_id}/versions")
async def list_idea_versions(idea_id: str, user_id: str = Depends(current_user_id)) -> Any:
    s = get_settings()
    prof = ServiceClient(s.profile_url, name="profile", timeout=10.0)
    try:
        versions = await prof.get_json(f"/ideas/{idea_id}/versions")
        verdicts = await prof.get_json(f"/ideas/{idea_id}/verdicts")
        return {"versions": versions, "verdicts": verdicts}
    except ServiceError as exc:
        _raise_upstream(exc)
    finally:
        await prof.aclose()


@router.get("/compare")
async def compare_ideas(
    a: str = Query(min_length=1),
    b: str = Query(min_length=1),
    user_id: str = Depends(current_user_id),
) -> Any:
    s = get_settings()
    prof = ServiceClient(s.profile_url, name="profile", timeout=10.0)
    try:
        return await prof.get_json(f"/compare?a={a}&b={b}")
    except ServiceError as exc:
        _raise_upstream(exc)
    finally:
        await prof.aclose()


@router.get("/runs/{run_id}/trace")
async def get_run_trace(run_id: str, user_id: str = Depends(current_user_id)) -> Any:
    s = get_settings()
    agentops = ServiceClient(s.agentops_url, name="agentops", timeout=10.0)
    try:
        return await agentops.get_json(f"/runs/{run_id}/trace")
    except ServiceError as exc:
        _raise_upstream(exc)
    finally:
        await agentops.aclose()


app = create_app("gateway")
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)
app.include_router(router)
