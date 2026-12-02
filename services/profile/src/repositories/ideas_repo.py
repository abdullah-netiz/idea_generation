from sqlalchemy import Insert, insert, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from contracts import Idea, IdeaVersion

from ..db.models import Idea as IdeaRow
from ..db.models import IdeaVersion as IdeaVersionRow
from .errors import translate_integrity_error


def _idea(row: IdeaRow) -> Idea:
    return Idea(
        id=row.id,
        user_id=row.user_id,
        title=row.title,
        source=row.source,  # type: ignore[arg-type]
    )


def _version(row: IdeaVersionRow) -> IdeaVersion:
    return IdeaVersion(
        idea_id=row.idea_id,
        version=row.version,
        text=row.text,
        created_at=row.created_at,
        parent_version=row.parent_version,
    )


def _insert_version(v: IdeaVersion) -> Insert:
    return insert(IdeaVersionRow).values(
        idea_id=v.idea_id,
        version=v.version,
        text=v.text,
        parent_version=v.parent_version,
        created_at=v.created_at,
    )


class SqlIdeasRepository:
    def __init__(self, session: AsyncSession) -> None:
        self.session = session

    async def create(self, idea: Idea, first_version: IdeaVersion) -> None:
        try:  # one transaction: the idea and its first version
            await self.session.execute(
                insert(IdeaRow).values(
                    id=idea.id,
                    user_id=idea.user_id,
                    title=idea.title,
                    source=idea.source,
                    created_at=first_version.created_at,
                )
            )
            await self.session.execute(_insert_version(first_version))
            await self.session.commit()
        except IntegrityError as e:
            await self.session.rollback()
            raise translate_integrity_error(e, f"idea {idea.id}") from e

    async def get(self, idea_id: str) -> Idea | None:
        row = await self.session.get(IdeaRow, idea_id)
        return _idea(row) if row else None

    async def list_for_user(self, user_id: str) -> list[Idea]:
        rows = await self.session.scalars(
            select(IdeaRow)
            .where(IdeaRow.user_id == user_id)
            .order_by(IdeaRow.created_at.desc(), IdeaRow.id)
        )
        return [_idea(r) for r in rows]

    async def add_version(self, version: IdeaVersion) -> IdeaVersion:
        try:
            await self.session.execute(_insert_version(version))
            await self.session.commit()
        except IntegrityError as e:
            await self.session.rollback()
            raise translate_integrity_error(
                e, f"idea version {version.idea_id}@{version.version}"
            ) from e
        return version

    async def list_versions(self, idea_id: str) -> list[IdeaVersion]:
        rows = await self.session.scalars(
            select(IdeaVersionRow)
            .where(IdeaVersionRow.idea_id == idea_id)
            .order_by(IdeaVersionRow.version)
        )
        return [_version(r) for r in rows]

    async def get_version(self, idea_id: str, version: int) -> IdeaVersion | None:
        row = await self.session.get(IdeaVersionRow, (idea_id, version))
        return _version(row) if row else None

    async def latest_version(self, idea_id: str) -> IdeaVersion | None:
        row = await self.session.scalar(
            select(IdeaVersionRow)
            .where(IdeaVersionRow.idea_id == idea_id)
            .order_by(IdeaVersionRow.version.desc())
            .limit(1)
        )
        return _version(row) if row else None
