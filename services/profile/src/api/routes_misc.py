"""Approvals, traces index, critic conversations and cache statistics."""

from typing import Any

from fastapi import APIRouter, Depends, Query, status

from ..schemas import (
    ApprovalCreate,
    ApprovalOut,
    ConversationIn,
    ConversationOut,
    TraceIndexOut,
    TraceIndexUpdate,
)
from ..services.cache_service import CacheStatsService
from ..services.misc_service import ApprovalsService, ConversationsService, TracesIndexService
from .deps import (
    get_approvals_service,
    get_cache_service,
    get_conversations_service,
    get_traces_service,
)

router = APIRouter(tags=["misc"])


@router.post("/approvals", response_model=ApprovalOut, status_code=status.HTTP_201_CREATED)
async def record_approval(
    body: ApprovalCreate, svc: ApprovalsService = Depends(get_approvals_service)
) -> ApprovalOut:
    return await svc.record(body)


@router.get("/approvals", response_model=list[ApprovalOut])
async def list_approvals(
    run_id: str = Query(min_length=1), svc: ApprovalsService = Depends(get_approvals_service)
) -> list[ApprovalOut]:
    return await svc.for_run(run_id)


@router.put("/traces-index/{run_id}", response_model=TraceIndexOut)
async def put_trace_index(
    run_id: str, body: TraceIndexUpdate, svc: TracesIndexService = Depends(get_traces_service)
) -> TraceIndexOut:
    return await svc.upsert(run_id, body)


@router.get("/traces-index", response_model=list[TraceIndexOut])
async def list_trace_index(
    limit: int = Query(default=50, ge=1, le=500),
    svc: TracesIndexService = Depends(get_traces_service),
) -> list[TraceIndexOut]:
    return await svc.recent(limit)


@router.get("/traces-index/{run_id}", response_model=TraceIndexOut)
async def get_trace_index(
    run_id: str, svc: TracesIndexService = Depends(get_traces_service)
) -> TraceIndexOut:
    return await svc.get(run_id)


@router.get("/conversations/{idea_id}", response_model=ConversationOut)
async def get_conversation(
    idea_id: str, svc: ConversationsService = Depends(get_conversations_service)
) -> ConversationOut:
    return ConversationOut(idea_id=idea_id, turns=await svc.get(idea_id))


@router.put("/conversations/{idea_id}", response_model=ConversationOut)
async def put_conversation(
    idea_id: str,
    body: ConversationIn,
    svc: ConversationsService = Depends(get_conversations_service),
) -> ConversationOut:
    return ConversationOut(idea_id=idea_id, turns=await svc.save(idea_id, body.turns))


@router.get("/cache/stats")
async def cache_stats(svc: CacheStatsService = Depends(get_cache_service)) -> dict[str, Any]:
    return await svc.stats()
