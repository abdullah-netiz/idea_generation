from datetime import datetime

from sqlalchemy import insert, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from contracts import Verdict

from ..db.models import DimensionScore as DimensionScoreRow
from ..db.models import Verdict as VerdictRow
from .errors import translate_integrity_error


class SqlVerdictsRepository:
    def __init__(self, session: AsyncSession) -> None:
        self.session = session

    async def save(self, verdict_id: str, verdict: Verdict, created_at: datetime) -> str:
        # (verdict_id, dimension) is the primary key: keep the first score per dimension
        dims: dict[str, dict[str, object]] = {}
        for s in verdict.scores:
            dims.setdefault(
                s.dimension,
                {
                    "verdict_id": verdict_id,
                    "dimension": s.dimension,
                    "score": s.score,
                    "confidence": s.confidence,
                    "evidence": list(s.evidence_ids),
                },
            )
        try:  # one transaction: the verdict row, then its dimension scores (FK)
            await self.session.execute(
                insert(VerdictRow).values(
                    id=verdict_id,
                    idea_id=verdict.idea_id,
                    version=verdict.version,
                    run_id=verdict.run_id,
                    verdict=verdict.verdict,
                    stability=verdict.stability,
                    score=verdict.score,
                    confidence=verdict.confidence,
                    payload=verdict.model_dump(mode="json"),
                    created_at=created_at,
                )
            )
            if dims:
                await self.session.execute(insert(DimensionScoreRow), list(dims.values()))
            await self.session.commit()
        except IntegrityError as e:
            await self.session.rollback()
            raise translate_integrity_error(e, f"verdict {verdict_id}") from e
        return verdict_id

    async def latest_for_version(self, idea_id: str, version: int) -> Verdict | None:
        row = await self.session.scalar(
            select(VerdictRow)
            .where(VerdictRow.idea_id == idea_id, VerdictRow.version == version)
            .order_by(VerdictRow.created_at.desc(), VerdictRow.id.desc())
            .limit(1)
        )
        return Verdict.model_validate(row.payload) if row else None

    async def latest_for_idea(self, idea_id: str) -> Verdict | None:
        row = await self.session.scalar(
            select(VerdictRow)
            .where(VerdictRow.idea_id == idea_id)
            .order_by(VerdictRow.created_at.desc(), VerdictRow.id.desc())
            .limit(1)
        )
        return Verdict.model_validate(row.payload) if row else None

    async def list_for_idea(self, idea_id: str) -> list[Verdict]:
        rows = await self.session.scalars(
            select(VerdictRow)
            .where(VerdictRow.idea_id == idea_id)
            .order_by(VerdictRow.created_at, VerdictRow.id)
        )
        return [Verdict.model_validate(r.payload) for r in rows]
