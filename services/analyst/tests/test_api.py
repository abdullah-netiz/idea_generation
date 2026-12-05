"""Analyst API with dependency overrides: in-memory repo and fake kb client (no DB, no network)."""

import numpy as np
import pytest
from common.http import ServiceError
from fastapi.testclient import TestClient
from src.features import FEATURE_NAMES, CardCandidate, ComplaintCandidate, GapCandidate
from src.main import app, get_kb_client, get_repo

NICHES = [
    {
        "id": "niche_n1",
        "name": "planner / study / exam",
        "terms": ["planner", "study", "exam"],
        "size": 40,
        "trend_slope": 0.25,
        "status": "rising",
        "updated_at": None,
    },
]
SERIES = {"niche_n1": [{"month": "2026-10-01", "launches": 3, "mentions": 5}]}
GAPS = [
    {
        "gap_id": "gap_1",
        "niche": "niche_n1",
        "text": "no sync",
        "evidence_ids": ["card_04#c1"],
        "strength": 4.0,
    },
    {
        "gap_id": "gap_2",
        "niche": "niche_n2",
        "text": "too pricey",
        "evidence_ids": ["card_06#c1"],
        "strength": 2.0,
    },
]


class FakeRepo:
    def __init__(self, fixture) -> None:
        self.fx = fixture
        self.gap_calls: list[str] = []

    async def list_niches(self):
        return NICHES

    async def niche_exists(self, niche_id):
        return niche_id in SERIES

    async def niche_series(self, niche_id):
        return SERIES[niche_id]

    async def list_gaps(self, niche, limit):
        rows = [g for g in GAPS if niche is None or g["niche"] == niche]
        return rows[:limit]

    async def near_cards(self, q, k=200) -> list[CardCandidate]:
        assert q.shape == self.fx.idea.shape
        return self.fx.cards

    async def near_complaints(self, q, k=200) -> list[ComplaintCandidate]:
        return self.fx.complaints

    async def niche_trends(self):
        return self.fx.trends

    async def gaps_near(self, q, niche_id) -> list[GapCandidate]:
        self.gap_calls.append(niche_id)
        return [g for g in self.fx.gaps if g.niche_id == niche_id]


class FakeKb:
    def __init__(self, idea: np.ndarray, fail: bool = False) -> None:
        self.idea = idea
        self.fail = fail
        self.count_calls: list[list[str]] = []

    async def embed(self, text):
        if self.fail:
            raise ServiceError("kb", 503, "down")
        return self.idea

    async def source_counts(self, evidence_ids):
        self.count_calls.append(evidence_ids)
        return 3, 2


@pytest.fixture
def setup(kb_fixture):
    repo = FakeRepo(kb_fixture)
    kb = FakeKb(kb_fixture.idea)
    app.dependency_overrides[get_repo] = lambda: repo
    app.dependency_overrides[get_kb_client] = lambda: kb
    yield TestClient(app), repo, kb
    app.dependency_overrides.clear()


def test_health(setup):
    client, _, _ = setup
    assert client.get("/health").status_code == 200


def test_niches(setup):
    client, _, _ = setup
    r = client.get("/niches")
    assert r.status_code == 200
    assert r.json()[0]["id"] == "niche_n1"


def test_series(setup):
    client, _, _ = setup
    r = client.get("/niches/niche_n1/series")
    assert r.status_code == 200
    assert r.json() == {"niche_id": "niche_n1", "series": SERIES["niche_n1"]}
    r = client.get("/niches/nope/series")
    assert r.status_code == 404
    assert r.json()["error"] == "not_found"


def test_gaps(setup):
    client, _, _ = setup
    assert len(client.get("/gaps").json()) == 2
    r = client.get("/gaps", params={"niche": "niche_n1", "limit": 5})
    assert [g["gap_id"] for g in r.json()] == ["gap_1"]
    assert set(r.json()[0]) == {"gap_id", "niche", "text", "evidence_ids", "strength"}
    assert client.get("/gaps", params={"limit": 0}).status_code == 422


def test_features(setup):
    client, repo, kb = setup
    r = client.post("/features", json={"idea_text": "a study planner for students"})
    assert r.status_code == 200, r.text
    body = r.json()
    assert set(body) == {"features", "most_similar_card"}
    f = body["features"]
    assert tuple(f) == FEATURE_NAMES
    assert f["n_sources"] == 10 and f["n_platforms"] == 5
    assert f["n_direct_competitors"] == 4
    assert f["gap_count"] == 1
    assert body["most_similar_card"]["card_id"] == "card_01"
    assert repo.gap_calls == ["niche_n1"]
    assert kb.count_calls == []


def test_features_with_evidence_ids(setup):
    client, _, kb = setup
    r = client.post(
        "/features",
        json={"idea_text": "x", "niche": "niche_n2", "evidence_ids": ["card_01#c0", "card_02#c0"]},
    )
    assert r.status_code == 200, r.text
    f = r.json()["features"]
    assert (f["n_sources"], f["n_platforms"]) == (3, 2)
    assert f["niche_saturation"] == 1.0
    assert kb.count_calls == [["card_01#c0", "card_02#c0"]]


def test_features_kb_down_is_502(setup):
    client, _, kb = setup
    kb.fail = True
    r = client.post("/features", json={"idea_text": "x"})
    assert r.status_code == 502
    assert r.json()["error"] == "upstream_error"


def test_features_validation(setup):
    client, _, _ = setup
    assert client.post("/features", json={"idea_text": ""}).status_code == 422
    assert client.post("/features", json={"idea_text": "x", "bogus": 1}).status_code == 422
