"""Service-layer tests with in-memory repositories (no database)."""

import pytest

from contracts import IdeaCreate, IdeaVersionCreate, ProfileUpdate
from fakes import make_verdict
from src.schemas import ApprovalCreate, RunCreate, RunPatch, TraceIndexUpdate
from src.services.errors import ConflictError, InvalidInputError, NotFoundError
from src.services.ideas_service import IdeasService
from src.services.misc_service import ApprovalsService, ConversationsService, TracesIndexService
from src.services.profiles_service import ProfilesService
from src.services.runs_service import RunsService
from src.services.users_service import UsersService
from src.services.verdicts_service import VerdictsService

IDEA_TEXT = "A note-taking app that turns lecture recordings into flashcards for students."


@pytest.fixture
def users(repos, hasher) -> UsersService:
    return UsersService(repos.users, hasher)


async def _user(users: UsersService, email: str = "a@example.com") -> str:
    return (await users.register(email, "password123")).user_id


# ---------------------------------------------------------------- users
async def test_register_returns_prefixed_id_and_hashes_password(users, repos):
    out = await users.register("  Alice@Example.com ", "password123")
    assert out.user_id.startswith("u_") and len(out.user_id) == 14
    assert out.email == "alice@example.com"
    stored = repos.users.by_id[out.user_id]
    assert stored.password_hash != "password123"
    assert stored.password_hash.startswith("$2")


async def test_register_duplicate_email_conflicts(users):
    await users.register("a@example.com", "password123")
    with pytest.raises(ConflictError):
        await users.register("A@example.com", "other-password")


async def test_verify_ok(users):
    uid = await _user(users)
    assert await users.verify("a@example.com", "password123") == uid


async def test_verify_wrong_password_returns_none(users):
    await _user(users)
    assert await users.verify("a@example.com", "wrong-password") is None


async def test_verify_unknown_email_returns_none(users):
    assert await users.verify("nobody@example.com", "password123") is None


# ---------------------------------------------------------------- profiles
def _profile_body(**kw) -> ProfileUpdate:
    data = {"skills": ["python"], "hours_per_week": 10, "weeks_available": 8}
    data.update(kw)
    return ProfileUpdate(**data)


async def test_profile_put_creates_version_1_then_bumps(users, repos):
    uid = await _user(users)
    svc = ProfilesService(repos.profiles, repos.users)
    first = await svc.update(uid, _profile_body())
    assert first.profile_version == 1
    second = await svc.update(uid, _profile_body(hours_per_week=20, goal="startup"))
    assert second.profile_version == 2
    assert second.hours_per_week == 20 and second.goal == "startup"
    assert (await svc.get(uid)).profile_version == 2


async def test_profile_get_missing_is_not_found(repos):
    svc = ProfilesService(repos.profiles, repos.users)
    with pytest.raises(NotFoundError):
        await svc.get("u_missing")


async def test_profile_put_unknown_user_is_not_found(repos):
    svc = ProfilesService(repos.profiles, repos.users)
    with pytest.raises(NotFoundError):
        await svc.update("u_missing", _profile_body())


# ---------------------------------------------------------------- ideas
async def test_idea_create_creates_version_1(users, repos):
    uid = await _user(users)
    svc = IdeasService(repos.ideas, repos.users)
    out = await svc.create(IdeaCreate(user_id=uid, title="Flashcards", text=IDEA_TEXT))
    assert out.idea.id.startswith("idea_")
    assert out.idea.source == "own"
    assert out.version.version == 1
    assert out.version.parent_version is None
    assert out.version.text == IDEA_TEXT
    assert [v.version for v in await svc.list_versions(out.idea.id)] == [1]


async def test_idea_create_unknown_user_is_not_found(repos):
    svc = IdeasService(repos.ideas, repos.users)
    with pytest.raises(NotFoundError):
        await svc.create(IdeaCreate(user_id="u_nope", title="Flashcards", text=IDEA_TEXT))


async def test_add_version_increments_and_links_parent(users, repos):
    uid = await _user(users)
    svc = IdeasService(repos.ideas, repos.users)
    idea_id = (await svc.create(IdeaCreate(user_id=uid, title="Title one", text=IDEA_TEXT))).idea.id
    v2 = await svc.add_version(idea_id, IdeaVersionCreate(text=IDEA_TEXT + " Now with quizzes."))
    v3 = await svc.add_version(
        idea_id, IdeaVersionCreate(text=IDEA_TEXT + " Branch from v1.", parent_version=1)
    )
    assert (v2.version, v2.parent_version) == (2, 1)
    assert (v3.version, v3.parent_version) == (3, 1)
    assert (await svc.get(idea_id)).version.version == 3


async def test_add_version_rejects_unknown_parent(users, repos):
    uid = await _user(users)
    svc = IdeasService(repos.ideas, repos.users)
    idea_id = (await svc.create(IdeaCreate(user_id=uid, title="Title one", text=IDEA_TEXT))).idea.id
    with pytest.raises(InvalidInputError):
        await svc.add_version(idea_id, IdeaVersionCreate(text=IDEA_TEXT, parent_version=7))


async def test_add_version_to_missing_idea_is_not_found(repos):
    svc = IdeasService(repos.ideas, repos.users)
    with pytest.raises(NotFoundError):
        await svc.add_version("idea_nope", IdeaVersionCreate(text=IDEA_TEXT))


async def test_list_ideas_for_user(users, repos):
    a = await _user(users, "a@example.com")
    b = await _user(users, "b@example.com")
    svc = IdeasService(repos.ideas, repos.users)
    await svc.create(IdeaCreate(user_id=a, title="Mine", text=IDEA_TEXT))
    await svc.create(IdeaCreate(user_id=b, title="Theirs", text=IDEA_TEXT))
    assert [i.title for i in await svc.list_for_user(a)] == ["Mine"]


# ---------------------------------------------------------------- verdicts / compare
async def test_verdict_save_and_lookup_by_version(repos):
    svc = VerdictsService(repos.verdicts, repos.ideas)
    vid = await svc.save(make_verdict("idea_1", version=1, label="PIVOT"))
    await svc.save(make_verdict("idea_1", version=1, label="GO"))
    assert vid.startswith("v_")
    assert (await svc.by_version("idea_1", 1)).verdict == "GO"  # latest wins
    assert len(await svc.for_idea("idea_1")) == 2
    with pytest.raises(NotFoundError):
        await svc.by_version("idea_1", 2)


async def test_compare_uses_latest_verdict_of_each_idea(users, repos):
    uid = await _user(users)
    ideas = IdeasService(repos.ideas, repos.users)
    a = (await ideas.create(IdeaCreate(user_id=uid, title="A idea", text=IDEA_TEXT))).idea.id
    b = (await ideas.create(IdeaCreate(user_id=uid, title="B idea", text=IDEA_TEXT))).idea.id
    await ideas.add_version(a, IdeaVersionCreate(text=IDEA_TEXT + " v2"))
    svc = VerdictsService(repos.verdicts, repos.ideas)
    await svc.save(make_verdict(a, version=1, scores={"demand_pain": 2.0}))
    await svc.save(make_verdict(a, version=2, scores={"demand_pain": 4.5, "risk": 3.0}))

    out = await svc.compare(a, b)
    assert out.dimensions[0] == "demand_pain" and len(out.dimensions) == 6
    assert out.a.verdict is not None and out.a.verdict.version == 2
    assert out.a.version is not None and out.a.version.version == 2
    assert out.a.scores["demand_pain"] == 4.5
    assert out.a.scores["risk"] == 3.0
    assert out.a.scores["learning"] is None
    assert out.b.verdict is None
    assert out.b.version is not None and out.b.version.version == 1
    assert set(out.b.scores) == set(out.dimensions)


async def test_compare_missing_idea_is_not_found(repos):
    svc = VerdictsService(repos.verdicts, repos.ideas)
    with pytest.raises(NotFoundError):
        await svc.compare("idea_x", "idea_y")


# ---------------------------------------------------------------- runs
async def test_run_create_with_given_or_generated_id(repos):
    svc = RunsService(repos.runs)
    given = await svc.create(RunCreate(run_id="run_abc", kind="validate", user_id="u_1"))
    generated = await svc.create(RunCreate(kind="discover"))
    assert given.run_id == "run_abc"
    assert given.state == "created" and given.status == "running"
    assert generated.run_id.startswith("run_")
    with pytest.raises(ConflictError):
        await svc.create(RunCreate(run_id="run_abc", kind="validate"))


async def test_run_patch_only_changes_given_fields(repos):
    svc = RunsService(repos.runs)
    await svc.create(RunCreate(run_id="run_p", kind="validate", context={"step": 1}))
    out = await svc.patch("run_p", RunPatch(state="scoring", result={"verdict": "GO"}))
    assert out.state == "scoring"
    assert out.result == {"verdict": "GO"}
    assert out.context == {"step": 1}
    assert out.status == "running"
    done = await svc.patch("run_p", RunPatch.model_validate({"status": "done", "context": None}))
    assert done.status == "done" and done.context is None


async def test_run_patch_missing_is_not_found(repos):
    with pytest.raises(NotFoundError):
        await RunsService(repos.runs).patch("run_none", RunPatch(state="x"))


# ---------------------------------------------------------------- misc
async def test_approval_sets_decided_at_unless_pending(repos):
    svc = ApprovalsService(repos.approvals)
    pending = await svc.record(
        ApprovalCreate(run_id="r", action="spend", cost_estimate=0.07, decision="pending")
    )
    approved = await svc.record(
        ApprovalCreate(run_id="r", action="spend", cost_estimate=0.07, decision="Approved")
    )
    assert pending.decided_at is None
    assert approved.decided_at is not None and approved.decision == "approved"
    assert [a.id for a in await svc.for_run("r")] == [1, 2]


async def test_trace_index_upsert_and_get(repos):
    svc = TracesIndexService(repos.traces)
    body = TraceIndexUpdate(total_cost=0.01, total_latency_ms=1200, steps=7, status="done")
    await svc.upsert("run_t", body)
    assert (await svc.get("run_t")).steps == 7
    with pytest.raises(NotFoundError):
        await svc.get("run_missing")


async def test_conversations_default_to_empty(repos):
    svc = ConversationsService(repos.conversations)
    assert await svc.get("idea_1") == []
    await svc.save("idea_1", [{"role": "critic", "text": "hm"}])
    assert await svc.get("idea_1") == [{"role": "critic", "text": "hm"}]
