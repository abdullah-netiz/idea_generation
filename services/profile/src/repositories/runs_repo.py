from datetime import datetime
from typing import Any

from sqlalchemy import insert, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from contracts import RunStatus

from ..db.models import Run
from .errors import translate_integrity_error

UPDATABLE = frozenset({"state", "status", "result", "context"})


def _to_contract(row: Run) -> RunStatus:
    return RunStatus(
        run_id=row.id,
        user_id=row.user_id,
        kind=row.kind,  # type: ignore[arg-type]
        state=row.state,
        status=row.status,  # type: ignore[arg-type]
        result=row.result,
        context=row.context,
    )


class SqlRunsRepository:
    def __init__(self, session: AsyncSession) -> None:
        self.session = session

    async def create(self, run: RunStatus, now: datetime) -> RunStatus:
        stmt = insert(Run).values(
            id=run.run_id,
            user_id=run.user_id,
            kind=run.kind,
            state=run.state,
            status=run.status,
            result=run.result,
            context=run.context,
            created_at=now,
            updated_at=now,
        )
        try:
            await self.session.execute(stmt)
            await self.session.commit()
        except IntegrityError as e:
            await self.session.rollback()
            raise translate_integrity_error(e, f"run {run.run_id}") from e
        return run

    async def get(self, run_id: str) -> RunStatus | None:
        row = await self.session.get(Run, run_id, populate_existing=True)
        return _to_contract(row) if row else None

    async def update(self, run_id: str, changes: dict[str, Any], now: datetime) -> RunStatus | None:
        values = {k: v for k, v in changes.items() if k in UPDATABLE}
        values["updated_at"] = now
        row = await self.session.scalar(
            update(Run)
            .where(Run.id == run_id)
            .values(**values)
            .returning(Run)
            .execution_options(populate_existing=True)
        )
        await self.session.commit()
        return _to_contract(row) if row else None
