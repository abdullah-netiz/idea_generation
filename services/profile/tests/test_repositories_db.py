"""SQL repositories against a real Postgres (CI sets TEST_DATABASE_URL)."""

import os
from datetime import UTC, datetime

import pytest
from sqlalchemy import func, select, text
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from contracts import (
    Idea,
    IdeaCreate,
    IdeaVersion,
    IdeaVersionCreate,
    ProfileUpdate,
    RunStatus,
    StudentProfile,
)
from fakes import make_verdict
from src.db.models import DimensionScore
from src.db.session import normalise_url
from src.repositories.errors import DuplicateKeyError, MissingReferenceError
from src.repositories.ideas_repo import SqlIdeasRepository
from src.repositories.misc_repo import (
    SqlApprovalsRepository,
    SqlConversationsRepository,
    SqlTracesIndexRepository,
)
from src.repositories.profiles_repo import SqlProfilesRepository
from src.repositories.runs_repo import SqlRunsRepository
from src.repositories.users_repo import SqlUsersRepository
from src.repositories.verdicts_repo import SqlVerdictsRepository
from src.schemas import TraceIndexUpdate, UserRecord
from src.services.ideas_service import IdeasService
from src.services.profiles_service import ProfilesService
from src.services.users_service import PasswordHasher, UsersService

TEST_URL = os.environ.get("TEST_DATABASE_URL")
pytestmark = [
    pytest.mark.db,
    pytest.mark.skipif(not TEST_URL, reason="TEST_DATABASE_URL not set"),
]

ALL_TABLES = (
    "users, profiles, ideas, idea_versions, verdicts, dimension_scores, runs, approvals, "
    "traces_index, conversations"
)
TEXT = "A note-taking app that turns lecture recordings into flashcards for students."


def now() -> datetime:
    return datetime.now(UTC)


@pytest.fixture(scope="module")
def migrated():
    from alembic import command

    from test_migrations_db import alembic_config

    command.upgrade(alembic_config(normalise_url(TEST_URL or "")), "head")


@pytest.fixture
async def session(migrated):
    engine = create_async_engine(normalise_url(TEST_URL or ""))
    async with engine.begin() as conn:
        await conn.execute(text(f"TRUNCATE {ALL_TABLES} RESTART IDENTITY CASCADE"))
    maker = async_sessionmaker(engine, expire_on_commit=False)
    async with maker() as s:
        yield s
    await engine.dispose()


async def _user(session, uid: str = "u_000000000001", email: str = "a@example.com") -> str:
    await SqlUsersRepository(session).add(UserRecord(uid, email, "hash", now()))
    return uid


async def test_users(session):
    repo = SqlUsersRepository(session)
    await _user(session)
    assert (await repo.get_by_email("a@example.com")).id == "u_000000000001"
    assert (await repo.get_by_id("u_000000000001")).email == "a@example.com"
    assert await repo.get_by_email("b@example.com") is None
    with pytest.raises(DuplicateKeyError):
        await repo.add(UserRecord("u_000000000002", "a@example.com", "hash", now()))
    assert await repo.get_by_id("u_000000000002") is None  # session usable after rollback


async def test_profiles_upsert(session):
    uid = await _user(session)
    repo = SqlProfilesRepository(session)
    p = StudentProfile(user_id=uid, skills=["python"], hours_per_week=10, weeks_available=4)
    await repo.save(p)
    await repo.save(p.model_copy(update={"profile_version": 2, "goal": "startup"}))
    got = await repo.get(uid)
    assert got is not None and got.profile_version == 2 and got.goal == "startup"
    assert got.skills == ["python"]
    with pytest.raises(MissingReferenceError):
        await repo.save(p.model_copy(update={"user_id": "u_nobody"}))


async def test_profiles_service_over_sql(session):
    users = SqlUsersRepository(session)
    svc_users = UsersService(users, PasswordHasher(rounds=4))
    uid = (await svc_users.register("c@example.com", "password123")).user_id
    assert await svc_users.verify("c@example.com", "password123") == uid
    svc = ProfilesService(SqlProfilesRepository(session), users)
    body = ProfileUpdate(hours_per_week=5, weeks_available=5)
    assert (await svc.update(uid, body)).profile_version == 1
    assert (await svc.update(uid, body)).profile_version == 2


async def test_ideas_and_versions(session):
    uid = await _user(session)
    repo = SqlIdeasRepository(session)
    idea = Idea(id="idea_1", user_id=uid, title="Flashcards", source="own")
    await repo.create(idea, IdeaVersion(idea_id="idea_1", version=1, text=TEXT, created_at=now()))
    v2 = IdeaVersion(idea_id="idea_1", version=2, text=TEXT, created_at=now(), parent_version=1)
    await repo.add_version(v2)
    with pytest.raises(DuplicateKeyError):
        await repo.add_version(v2)
    assert [v.version for v in await repo.list_versions("idea_1")] == [1, 2]
    assert (await repo.latest_version("idea_1")).version == 2
    assert (await repo.get_version("idea_1", 1)).parent_version is None
    assert [i.id for i in await repo.list_for_user(uid)] == ["idea_1"]
    with pytest.raises(MissingReferenceError):
        await repo.create(
            Idea(id="idea_2", user_id="u_nobody", title="Orphan", source="own"),
            IdeaVersion(idea_id="idea_2", version=1, text=TEXT, created_at=now()),
        )
    assert await repo.get("idea_2") is None


async def test_ideas_service_over_sql(session):
    uid = await _user(session)
    svc = IdeasService(SqlIdeasRepository(session), SqlUsersRepository(session))
    created = await svc.create(IdeaCreate(user_id=uid, title="Flashcards", text=TEXT))
    v2 = await svc.add_version(created.idea.id, IdeaVersionCreate(text=TEXT + " v2"))
    assert v2.version == 2 and v2.parent_version == 1


async def test_verdicts(session):
    repo = SqlVerdictsRepository(session)
    v1 = make_verdict("idea_9", version=1, label="PIVOT")
    v1b = make_verdict("idea_9", version=1, label="GO", scores={"risk": 2.0})
    await repo.save("v_1", v1, datetime(2026, 1, 1, tzinfo=UTC))
    await repo.save("v_2", v1b, datetime(2026, 1, 2, tzinfo=UTC))
    assert (await repo.latest_for_version("idea_9", 1)).verdict == "GO"
    assert (await repo.latest_for_idea("idea_9")).verdict == "GO"
    assert [v.verdict for v in await repo.list_for_idea("idea_9")] == ["PIVOT", "GO"]
    assert await repo.latest_for_version("idea_9", 3) is None
    n = await session.scalar(
        select(func.count()).select_from(DimensionScore).where(DimensionScore.verdict_id == "v_1")
    )
    assert n == 2
    with pytest.raises(DuplicateKeyError):
        await repo.save("v_1", v1, now())


async def test_runs(session):
    repo = SqlRunsRepository(session)
    run = RunStatus(run_id="run_1", user_id="u_1", kind="validate", state="start", status="running")
    await repo.create(run, now())
    with pytest.raises(DuplicateKeyError):
        await repo.create(run, now())
    updated = await repo.update(
        "run_1", {"state": "scoring", "context": {"step": 3}, "result": None}, now()
    )
    assert updated is not None and updated.state == "scoring" and updated.context == {"step": 3}
    got = await repo.get("run_1")
    assert got is not None and got.state == "scoring" and got.status == "running"
    assert await repo.update("run_missing", {"state": "x"}, now()) is None


async def test_approvals_traces_conversations(session):
    approvals = SqlApprovalsRepository(session)
    a1 = await approvals.add("run_1", "spend", 0.07, "pending", None)
    a2 = await approvals.add("run_1", "spend", 0.07, "approved", now())
    assert (a1.id, a2.id) == (1, 2)
    assert [a.decision for a in await approvals.list_for_run("run_1")] == ["pending", "approved"]

    traces = SqlTracesIndexRepository(session)
    await traces.upsert("run_1", TraceIndexUpdate(total_cost=0.01, total_latency_ms=10,
                                                  steps=1, status="running"), now())
    await traces.upsert("run_1", TraceIndexUpdate(total_cost=0.02, total_latency_ms=20,
                                                  steps=2, status="done"), now())
    got = await traces.get("run_1")
    assert got is not None and got.steps == 2 and got.status == "done"
    assert [t.run_id for t in await traces.list_recent(10)] == ["run_1"]

    conv = SqlConversationsRepository(session)
    assert await conv.get("idea_1") is None
    await conv.save("idea_1", [{"role": "critic", "text": "a"}])
    await conv.save("idea_1", [{"role": "critic", "text": "b"}])
    assert await conv.get("idea_1") == [{"role": "critic", "text": "b"}]
