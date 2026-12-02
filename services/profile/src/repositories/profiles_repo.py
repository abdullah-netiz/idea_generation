from datetime import UTC, datetime

from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from contracts import StudentProfile

from ..db.models import Profile
from .errors import translate_integrity_error

_FIELDS = (
    "skills",
    "hours_per_week",
    "weeks_available",
    "team_size",
    "compute",
    "goal",
    "interests",
    "profile_version",
)


def _to_contract(row: Profile) -> StudentProfile:
    return StudentProfile(
        user_id=row.user_id,
        skills=list(row.skills or []),
        hours_per_week=row.hours_per_week,
        weeks_available=row.weeks_available,
        team_size=row.team_size,
        compute=row.compute,  # type: ignore[arg-type]
        goal=row.goal,  # type: ignore[arg-type]
        interests=list(row.interests or []),
        profile_version=row.profile_version,
    )


class SqlProfilesRepository:
    def __init__(self, session: AsyncSession) -> None:
        self.session = session

    async def get(self, user_id: str) -> StudentProfile | None:
        row = await self.session.get(Profile, user_id, populate_existing=True)
        return _to_contract(row) if row else None

    async def save(self, profile: StudentProfile) -> StudentProfile:
        values = {name: getattr(profile, name) for name in _FIELDS}
        values["updated_at"] = datetime.now(UTC)
        stmt = pg_insert(Profile).values(user_id=profile.user_id, **values)
        stmt = stmt.on_conflict_do_update(
            index_elements=[Profile.user_id],
            set_={name: stmt.excluded[name] for name in values},
        )
        try:
            await self.session.execute(stmt)
            await self.session.commit()
        except IntegrityError as e:
            await self.session.rollback()
            raise translate_integrity_error(e, f"profile {profile.user_id}") from e
        return profile
