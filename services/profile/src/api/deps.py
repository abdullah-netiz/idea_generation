"""Dependency wiring: request session -> SQL repositories -> services.

Route tests override the get_*_service functions with fakes (app.dependency_overrides).
"""

from functools import lru_cache

from fastapi import Depends
from sqlalchemy.ext.asyncio import AsyncSession

from common.cache import get_redis as _shared_redis

from ..db.session import get_session
from ..repositories.ideas_repo import SqlIdeasRepository
from ..repositories.misc_repo import (
    SqlApprovalsRepository,
    SqlConversationsRepository,
    SqlTracesIndexRepository,
)
from ..repositories.profiles_repo import SqlProfilesRepository
from ..repositories.runs_repo import SqlRunsRepository
from ..repositories.users_repo import SqlUsersRepository
from ..repositories.verdicts_repo import SqlVerdictsRepository
from ..services.cache_service import CacheStatsService
from ..services.ideas_service import IdeasService
from ..services.misc_service import ApprovalsService, ConversationsService, TracesIndexService
from ..services.profiles_service import ProfilesService
from ..services.runs_service import RunsService
from ..services.users_service import PasswordHasher, UsersService
from ..services.verdicts_service import VerdictsService


@lru_cache
def get_hasher() -> PasswordHasher:
    return PasswordHasher()


def get_redis():  # type: ignore[no-untyped-def]
    return _shared_redis()


def get_users_service(session: AsyncSession = Depends(get_session)) -> UsersService:
    return UsersService(SqlUsersRepository(session), get_hasher())


def get_profiles_service(session: AsyncSession = Depends(get_session)) -> ProfilesService:
    return ProfilesService(SqlProfilesRepository(session), SqlUsersRepository(session))


def get_ideas_service(session: AsyncSession = Depends(get_session)) -> IdeasService:
    return IdeasService(SqlIdeasRepository(session), SqlUsersRepository(session))


def get_verdicts_service(session: AsyncSession = Depends(get_session)) -> VerdictsService:
    return VerdictsService(SqlVerdictsRepository(session), SqlIdeasRepository(session))


def get_runs_service(session: AsyncSession = Depends(get_session)) -> RunsService:
    return RunsService(SqlRunsRepository(session))


def get_approvals_service(session: AsyncSession = Depends(get_session)) -> ApprovalsService:
    return ApprovalsService(SqlApprovalsRepository(session))


def get_traces_service(session: AsyncSession = Depends(get_session)) -> TracesIndexService:
    return TracesIndexService(SqlTracesIndexRepository(session))


def get_conversations_service(
    session: AsyncSession = Depends(get_session),
) -> ConversationsService:
    return ConversationsService(SqlConversationsRepository(session))


def get_cache_service(
    redis=Depends(get_redis),  # type: ignore[no-untyped-def]
) -> CacheStatsService:
    return CacheStatsService(redis)
