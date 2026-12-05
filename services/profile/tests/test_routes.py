"""HTTP route tests: services are replaced through app.dependency_overrides (no database)."""

import pytest
from fakes import Repos, make_verdict
from fastapi.testclient import TestClient
from src.api import deps
from src.main import app
from src.services.errors import ConflictError
from src.services.ideas_service import IdeasService
from src.services.misc_service import ApprovalsService, ConversationsService, TracesIndexService
from src.services.profiles_service import ProfilesService
from src.services.runs_service import RunsService
from src.services.users_service import UsersService
from src.services.verdicts_service import VerdictsService

IDEA_TEXT = "A note-taking app that turns lecture recordings into flashcards for students."


class FakeCacheService:
    async def stats(self) -> dict:
        return {"redis": {"available": True, "keyspace_hits": 3, "keyspace_misses": 1}}


@pytest.fixture
def client(repos: Repos, hasher):
    overrides = {
        deps.get_users_service: lambda: UsersService(repos.users, hasher),
        deps.get_profiles_service: lambda: ProfilesService(repos.profiles, repos.users),
        deps.get_ideas_service: lambda: IdeasService(repos.ideas, repos.users),
        deps.get_verdicts_service: lambda: VerdictsService(repos.verdicts, repos.ideas),
        deps.get_runs_service: lambda: RunsService(repos.runs),
        deps.get_approvals_service: lambda: ApprovalsService(repos.approvals),
        deps.get_traces_service: lambda: TracesIndexService(repos.traces),
        deps.get_conversations_service: lambda: ConversationsService(repos.conversations),
        deps.get_cache_service: lambda: FakeCacheService(),
    }
    app.dependency_overrides.update(overrides)
    try:
        with TestClient(app) as c:
            yield c
    finally:
        app.dependency_overrides.clear()


def _register(client, email="a@example.com", password="password123") -> str:
    r = client.post("/users", json={"email": email, "password": password})
    assert r.status_code == 201, r.text
    return r.json()["user_id"]


def test_health_and_metrics(client):
    assert client.get("/health").status_code == 200
    assert client.get("/metrics").status_code == 200


# ---------------------------------------------------------------- users
def test_register_and_duplicate(client):
    r = client.post("/users", json={"email": "A@Example.com", "password": "password123"})
    assert r.status_code == 201
    body = r.json()
    assert body["email"] == "a@example.com" and body["user_id"].startswith("u_")
    dup = client.post("/users", json={"email": "a@example.com", "password": "password123"})
    assert dup.status_code == 409
    assert dup.json()["error"] == "conflict"


@pytest.mark.parametrize(
    "body",
    [
        {"email": "not-an-email", "password": "password123"},
        {"email": "a@example.com", "password": "short"},
        {"email": "a@example.com", "password": "password123", "admin": True},
    ],
)
def test_register_invalid_input(client, body):
    assert client.post("/users", json=body).status_code == 422


def test_verify(client):
    uid = _register(client)
    ok = client.post("/users/verify", json={"email": "a@example.com", "password": "password123"})
    assert ok.status_code == 200 and ok.json() == {"user_id": uid}
    bad = client.post("/users/verify", json={"email": "a@example.com", "password": "nope"})
    assert bad.status_code == 401
    assert bad.json()["error"] == "unauthorized"


def test_verify_with_stub_service():
    class StubUsers:
        async def verify(self, email: str, password: str) -> str | None:
            return None

        async def register(self, email: str, password: str):
            raise ConflictError("email already registered")

    app.dependency_overrides[deps.get_users_service] = lambda: StubUsers()
    try:
        c = TestClient(app)
        r = c.post("/users/verify", json={"email": "x@example.com", "password": "pw"})
        assert r.status_code == 401
        r = c.post("/users", json={"email": "x@example.com", "password": "password123"})
        assert r.status_code == 409
    finally:
        app.dependency_overrides.clear()


# ---------------------------------------------------------------- profiles
def test_profile_put_bumps_version(client):
    uid = _register(client)
    body = {"skills": ["python", "react"], "hours_per_week": 10, "weeks_available": 6}
    r1 = client.put(f"/profiles/{uid}", json=body)
    assert r1.status_code == 200 and r1.json()["profile_version"] == 1
    r2 = client.put(f"/profiles/{uid}", json={**body, "team_size": 2})
    assert r2.json()["profile_version"] == 2 and r2.json()["team_size"] == 2
    got = client.get(f"/profiles/{uid}").json()
    assert got["user_id"] == uid and got["profile_version"] == 2


def test_profile_errors(client):
    assert client.get("/profiles/u_missing").status_code == 404
    assert client.get("/profiles/u_missing").json()["error"] == "not_found"
    body = {"hours_per_week": 10, "weeks_available": 6}
    assert client.put("/profiles/u_missing", json=body).status_code == 404
    uid = _register(client)
    bad = {"hours_per_week": 0, "weeks_available": 6}
    assert client.put(f"/profiles/{uid}", json=bad).status_code == 422
    extra = {**body, "profile_version": 9}  # managed by M2, not settable
    assert client.put(f"/profiles/{uid}", json=extra).status_code == 422


# ---------------------------------------------------------------- ideas / versions
def _idea(client, uid: str, title: str = "Flashcards") -> str:
    r = client.post("/ideas", json={"user_id": uid, "title": title, "text": IDEA_TEXT})
    assert r.status_code == 201, r.text
    body = r.json()
    assert body["version"]["version"] == 1
    return body["idea"]["id"]


def test_ideas_and_versions(client):
    uid = _register(client)
    idea_id = _idea(client, uid)
    assert [i["id"] for i in client.get("/ideas", params={"user_id": uid}).json()] == [idea_id]

    r = client.post(f"/ideas/{idea_id}/versions", json={"text": IDEA_TEXT + " With quizzes."})
    assert r.status_code == 201
    assert r.json()["version"] == 2 and r.json()["parent_version"] == 1

    versions = client.get(f"/ideas/{idea_id}/versions").json()
    assert [v["version"] for v in versions] == [1, 2]
    got = client.get(f"/ideas/{idea_id}").json()
    assert got["idea"]["title"] == "Flashcards" and got["version"]["version"] == 2
    assert client.get(f"/ideas/{idea_id}/versions/1").json()["text"] == IDEA_TEXT


def test_idea_errors(client):
    assert client.get("/ideas/idea_missing").status_code == 404
    assert client.get("/ideas").status_code == 422  # user_id is required
    r = client.post("/ideas", json={"user_id": "u_x", "title": "Flashcards", "text": IDEA_TEXT})
    assert r.status_code == 404
    r = client.post("/ideas", json={"user_id": "u_x", "title": "Fl", "text": "short"})
    assert r.status_code == 422


# ---------------------------------------------------------------- verdicts / compare
def test_verdicts_and_compare(client):
    uid = _register(client)
    a = _idea(client, uid, "Idea A")
    b = _idea(client, uid, "Idea B")
    verdict = make_verdict(a, version=1, scores={"demand_pain": 4.0, "feasibility": 3.5})
    r = client.post("/verdicts", json=verdict.model_dump(mode="json"))
    assert r.status_code == 201 and r.json()["id"].startswith("v_")

    got = client.get(f"/verdicts/by-version/{a}/1")
    assert got.status_code == 200 and got.json()["verdict"] == "GO"
    assert client.get(f"/verdicts/by-version/{a}/2").status_code == 404
    assert len(client.get(f"/ideas/{a}/verdicts").json()) == 1

    cmp = client.get("/compare", params={"a": a, "b": b})
    assert cmp.status_code == 200
    data = cmp.json()
    assert data["a"]["idea"]["id"] == a and data["b"]["idea"]["id"] == b
    assert data["a"]["scores"]["demand_pain"] == 4.0
    assert data["a"]["version"]["version"] == 1
    assert data["b"]["verdict"] is None
    assert data["dimensions"] == [
        "demand_pain",
        "competition",
        "differentiation",
        "feasibility",
        "risk",
        "learning",
    ]
    assert client.get("/compare", params={"a": a, "b": "idea_x"}).status_code == 404


def test_verdict_body_is_validated(client):
    bad = make_verdict("idea_1").model_dump(mode="json")
    bad["verdict"] = "MAYBE"
    assert client.post("/verdicts", json=bad).status_code == 422


# ---------------------------------------------------------------- runs
def test_runs_lifecycle(client):
    r = client.post(
        "/runs",
        json={
            "run_id": "run_42",
            "user_id": "u_1",
            "kind": "validate",
            "state": "start",
            "status": "running",
        },
    )
    assert r.status_code == 201 and r.json()["run_id"] == "run_42"
    assert client.post("/runs", json={"run_id": "run_42", "kind": "validate"}).status_code == 409

    p = client.patch(
        "/runs/run_42",
        json={
            "state": "waiting_approval",
            "status": "waiting_user",
            "context": {"pending": "approve_spend"},
        },
    )
    assert p.status_code == 200
    assert p.json()["status"] == "waiting_user"
    assert p.json()["context"]["pending"] == "approve_spend"

    got = client.get("/runs/run_42").json()
    assert got["state"] == "waiting_approval" and got["user_id"] == "u_1"
    assert client.get("/runs/run_nope").status_code == 404
    assert client.patch("/runs/run_42", json={"status": "bogus"}).status_code == 422

    gen = client.post("/runs", json={"kind": "discover"})
    assert gen.status_code == 201 and gen.json()["run_id"].startswith("run_")


# ---------------------------------------------------------------- misc
def test_approvals_traces_conversations_cache(client):
    a = client.post(
        "/approvals",
        json={"run_id": "run_1", "action": "spend", "cost_estimate": 0.08, "decision": "approved"},
    )
    assert a.status_code == 201 and a.json()["decided_at"] is not None
    assert len(client.get("/approvals", params={"run_id": "run_1"}).json()) == 1

    t = client.put(
        "/traces-index/run_1",
        json={"total_cost": 0.02, "total_latency_ms": 5300, "steps": 12, "status": "done"},
    )
    assert t.status_code == 200 and t.json()["steps"] == 12
    assert client.get("/traces-index/run_1").json()["status"] == "done"
    assert client.get("/traces-index/run_x").status_code == 404

    turns = [{"role": "critic", "text": "Where is the evidence?"}]
    assert client.put("/conversations/idea_1", json={"turns": turns}).json()["turns"] == turns
    assert client.get("/conversations/idea_1").json() == {"idea_id": "idea_1", "turns": turns}

    stats = client.get("/cache/stats")
    assert stats.status_code == 200 and stats.json()["redis"]["keyspace_hits"] == 3
