from datetime import UTC, datetime

from sqlalchemy import insert, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from ..db.models import User
from ..schemas import UserRecord
from .errors import translate_integrity_error


def _to_record(row: User) -> UserRecord:
    return UserRecord(
        id=row.id, email=row.email, password_hash=row.password_hash, created_at=row.created_at
    )


class SqlUsersRepository:
    def __init__(self, session: AsyncSession) -> None:
        self.session = session

    async def add(self, user: UserRecord) -> UserRecord:
        stmt = insert(User).values(
            id=user.id,
            email=user.email,
            password_hash=user.password_hash,
            created_at=user.created_at or datetime.now(UTC),
        )
        try:
            await self.session.execute(stmt)
            await self.session.commit()
        except IntegrityError as e:
            await self.session.rollback()
            raise translate_integrity_error(e, f"user {user.email}") from e
        return user

    async def get_by_email(self, email: str) -> UserRecord | None:
        row = await self.session.scalar(select(User).where(User.email == email))
        return _to_record(row) if row else None

    async def get_by_id(self, user_id: str) -> UserRecord | None:
        row = await self.session.get(User, user_id)
        return _to_record(row) if row else None
