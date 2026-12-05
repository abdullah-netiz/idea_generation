"""Approvals, traces index and conversation storage."""

from datetime import datetime
from typing import Any

from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncSession

from ..db.models import Approval, Conversation, TraceIndex
from ..schemas import ApprovalOut, TraceIndexOut, TraceIndexUpdate


def _approval(row: Approval) -> ApprovalOut:
    return ApprovalOut(
        id=row.id,
        run_id=row.run_id,
        action=row.action,
        cost_estimate=row.cost_estimate,
        decision=row.decision,
        decided_at=row.decided_at,
    )


def _trace(row: TraceIndex) -> TraceIndexOut:
    return TraceIndexOut(
        run_id=row.run_id,
        total_cost=row.total_cost,
        total_latency_ms=row.total_latency_ms,
        steps=row.steps,
        status=row.status,
        updated_at=row.updated_at,
    )


class SqlApprovalsRepository:
    def __init__(self, session: AsyncSession) -> None:
        self.session = session

    async def add(
        self,
        run_id: str,
        action: str,
        cost_estimate: float,
        decision: str,
        decided_at: datetime | None,
    ) -> ApprovalOut:
        row = Approval(
            run_id=run_id,
            action=action,
            cost_estimate=cost_estimate,
            decision=decision,
            decided_at=decided_at,
        )
        self.session.add(row)
        await self.session.flush()  # assigns the serial id
        out = _approval(row)
        await self.session.commit()
        return out

    async def list_for_run(self, run_id: str) -> list[ApprovalOut]:
        rows = await self.session.scalars(
            select(Approval).where(Approval.run_id == run_id).order_by(Approval.id)
        )
        return [_approval(r) for r in rows]


class SqlTracesIndexRepository:
    def __init__(self, session: AsyncSession) -> None:
        self.session = session

    async def upsert(self, run_id: str, update: TraceIndexUpdate, now: datetime) -> TraceIndexOut:
        values = {**update.model_dump(), "updated_at": now}
        stmt = pg_insert(TraceIndex).values(run_id=run_id, **values)
        stmt = stmt.on_conflict_do_update(
            index_elements=[TraceIndex.run_id],
            set_={name: stmt.excluded[name] for name in values},
        )
        await self.session.execute(stmt)
        await self.session.commit()
        return TraceIndexOut(run_id=run_id, **values)

    async def get(self, run_id: str) -> TraceIndexOut | None:
        row = await self.session.get(TraceIndex, run_id, populate_existing=True)
        return _trace(row) if row else None

    async def list_recent(self, limit: int) -> list[TraceIndexOut]:
        rows = await self.session.scalars(
            select(TraceIndex).order_by(TraceIndex.updated_at.desc()).limit(limit)
        )
        return [_trace(r) for r in rows]


class SqlConversationsRepository:
    def __init__(self, session: AsyncSession) -> None:
        self.session = session

    async def get(self, idea_id: str) -> list[dict[str, Any]] | None:
        row = await self.session.get(Conversation, idea_id, populate_existing=True)
        return list(row.turns) if row else None

    async def save(self, idea_id: str, turns: list[dict[str, Any]]) -> list[dict[str, Any]]:
        stmt = pg_insert(Conversation).values(idea_id=idea_id, turns=turns)
        stmt = stmt.on_conflict_do_update(
            index_elements=[Conversation.idea_id], set_={"turns": stmt.excluded.turns}
        )
        await self.session.execute(stmt)
        await self.session.commit()
        return turns
