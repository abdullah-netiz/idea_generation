"""Approvals (U4 budget prompts), the traces index (written by M13) and critic conversations."""

from typing import Any

from common.metrics import APPROVALS

from ..repositories.interfaces import (
    ApprovalsRepository,
    ConversationsRepository,
    TracesIndexRepository,
)
from ..schemas import ApprovalCreate, ApprovalOut, TraceIndexOut, TraceIndexUpdate
from .errors import NotFoundError
from .ids import utcnow

PENDING = "pending"
KNOWN_DECISIONS = frozenset({PENDING, "approved", "rejected"})  # metric label values


class ApprovalsService:
    def __init__(self, approvals: ApprovalsRepository) -> None:
        self.approvals = approvals

    async def record(self, body: ApprovalCreate) -> ApprovalOut:
        decision = body.decision.strip().lower()
        decided_at = None if decision == PENDING else utcnow()
        out = await self.approvals.add(
            body.run_id, body.action, body.cost_estimate, decision, decided_at
        )
        APPROVALS.labels(decision if decision in KNOWN_DECISIONS else "other").inc()
        return out

    async def for_run(self, run_id: str) -> list[ApprovalOut]:
        return await self.approvals.list_for_run(run_id)


class TracesIndexService:
    def __init__(self, traces: TracesIndexRepository) -> None:
        self.traces = traces

    async def upsert(self, run_id: str, body: TraceIndexUpdate) -> TraceIndexOut:
        return await self.traces.upsert(run_id, body, utcnow())

    async def get(self, run_id: str) -> TraceIndexOut:
        found = await self.traces.get(run_id)
        if found is None:
            raise NotFoundError(f"no trace index for run {run_id}")
        return found

    async def recent(self, limit: int) -> list[TraceIndexOut]:
        return await self.traces.list_recent(limit)


class ConversationsService:
    def __init__(self, conversations: ConversationsRepository) -> None:
        self.conversations = conversations

    async def get(self, idea_id: str) -> list[dict[str, Any]]:
        turns = await self.conversations.get(idea_id)
        return turns if turns is not None else []

    async def save(self, idea_id: str, turns: list[dict[str, Any]]) -> list[dict[str, Any]]:
        return await self.conversations.save(idea_id, turns)
