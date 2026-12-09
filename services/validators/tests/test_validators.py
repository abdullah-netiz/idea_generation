"""Unit tests for M9 parallel validation agents."""

from __future__ import annotations

import json

import httpx
import pytest
import respx
from common.settings import get_settings
from contracts import StudentProfile
from fastapi.testclient import TestClient
from src.main import app


@pytest.fixture(autouse=True)
def _clear_settings():
    get_settings.cache_clear()
    yield
    get_settings.cache_clear()


def _profile() -> dict:
    return StudentProfile(
        user_id="u1",
        skills=["python", "react", "docker"],
        hours_per_week=10,
        weeks_available=12,
        team_size=1,
        compute="laptop",
        goal="portfolio",
        interests=["devtools"],
    ).model_dump(mode="json")


@respx.mock
def test_score_all_parallel_and_blends(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("KB_URL", "http://kb.test:8000")
    monkeypatch.setenv("ANALYST_URL", "http://analyst.test:8000")
    monkeypatch.setenv("SCORER_URL", "http://scorer.test:8000")
    monkeypatch.setenv("CRITIC_URL", "http://critic.test:8000")

    ev_item = {
        "evidence_id": "card_1#c0",
        "card_id": "card_1",
        "quote": "Developers complain about slow log search",
        "source": "hackernews",
        "url": "https://news.ycombinator.com/item?id=1",
        "retrieved_at": "2026-12-01T00:00:00Z",
    }
    respx.post("http://kb.test:8000/search").mock(
        return_value=httpx.Response(
            200, json={"items": [ev_item], "cache_hit": False, "index_version": "v1"}
        )
    )
    respx.post("http://critic.test:8000/sanitize-check").mock(
        side_effect=lambda req: httpx.Response(
            200,
            json={
                "clean_texts": json.loads(req.content)["texts"],
                "blocked_count": 0,
                "flagged_indices": [],
            },
        )
    )
    respx.post("http://analyst.test:8000/features").mock(
        return_value=httpx.Response(
            200,
            json={
                "features": {
                    "complaint_count": 10.0,
                    "unmet_feature_mentions": 4.0,
                    "n_sources": 4.0,
                    "n_platforms": 2.0,
                    "trend_growth": 0.2,
                    "n_direct_competitors": 1.0,
                    "n_funded_competitors": 0.0,
                    "max_competitor_funding_usd": 0.0,
                    "niche_saturation": 0.2,
                    "max_similarity_to_existing": 0.4,
                    "gap_count": 3.0,
                },
                "most_similar_card": None,
            },
        )
    )
    respx.post("http://kb.test:8000/features/source-counts").mock(
        return_value=httpx.Response(
            200, json={"n_sources": 4, "n_platforms": 2, "card_ids": ["card_1"]}
        )
    )

    def _scorer_reply(req: httpx.Request) -> httpx.Response:
        body = json.loads(req.content)
        dim = body["rubric_id"].split("@")[0]
        return httpx.Response(
            200,
            json={
                "dimension": dim,
                "score": 4.0,
                "confidence": 0.8,
                "evidence_ids": ["card_1#c0", "hallucinated#c9"],
                "features": body["features"],
                "reason": "Supported by HN evidence.",
                "rubric_version": body["rubric_id"],
                "model": "scorer-lora@v1",
                "abstained": False,
            },
        )

    respx.post("http://scorer.test:8000/score").mock(side_effect=_scorer_reply)

    c = TestClient(app)
    resp = c.post(
        "/score-all",
        json={"run_id": "r1", "idea": "Docker log anomaly alert tool", "profile": _profile()},
    )
    assert resp.status_code == 200
    data = resp.json()
    assert data["n_sources"] == 4
    assert data["n_platforms"] == 2
    assert len(data["scores"]) == 6
    for sc in data["scores"]:
        assert sc["evidence_ids"] == ["card_1#c0"]
        assert sc["abstained"] is False
        assert 0.0 <= sc["score"] <= 5.0
    feas = next(s for s in data["scores"] if s["dimension"] == "feasibility")
    assert feas["estimated_hours"] is not None and feas["estimated_hours"] > 0


@respx.mock
def test_score_all_scorer_timeout_abstains(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("KB_URL", "http://kb.test:8000")
    monkeypatch.setenv("ANALYST_URL", "http://analyst.test:8000")
    monkeypatch.setenv("SCORER_URL", "http://scorer.test:8000")
    monkeypatch.setenv("CRITIC_URL", "http://critic.test:8000")

    respx.post("http://kb.test:8000/search").mock(
        return_value=httpx.Response(
            200, json={"items": [], "cache_hit": False, "index_version": "v1"}
        )
    )
    respx.post("http://analyst.test:8000/features").mock(
        return_value=httpx.Response(200, json={"features": {}, "most_similar_card": None})
    )
    respx.post("http://scorer.test:8000/score").mock(side_effect=httpx.ReadTimeout("timeout"))

    c = TestClient(app)
    resp = c.post(
        "/score-all",
        json={"run_id": "r2", "idea": "Obscure tool", "profile": _profile()},
    )
    assert resp.status_code == 200
    scores = resp.json()["scores"]
    assert all(s["abstained"] is True and s["score"] is None for s in scores)


@respx.mock
def test_hallucinated_only_evidence_forces_abstain(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("KB_URL", "http://kb.test:8000")
    monkeypatch.setenv("ANALYST_URL", "http://analyst.test:8000")
    monkeypatch.setenv("SCORER_URL", "http://scorer.test:8000")
    monkeypatch.setenv("CRITIC_URL", "http://critic.test:8000")

    ev_item = {
        "evidence_id": "card_real#c0",
        "card_id": "card_real",
        "quote": "Real evidence snippet",
        "source": "github",
        "url": "https://github.com/org/repo",
        "retrieved_at": "2026-12-01T00:00:00Z",
    }
    respx.post("http://kb.test:8000/search").mock(
        return_value=httpx.Response(
            200, json={"items": [ev_item], "cache_hit": False, "index_version": "v1"}
        )
    )
    respx.post("http://critic.test:8000/sanitize-check").mock(
        side_effect=lambda req: httpx.Response(
            200,
            json={
                "clean_texts": json.loads(req.content)["texts"],
                "blocked_count": 0,
                "flagged_indices": [],
            },
        )
    )
    respx.post("http://analyst.test:8000/features").mock(
        return_value=httpx.Response(200, json={"features": {}, "most_similar_card": None})
    )
    respx.post("http://kb.test:8000/features/source-counts").mock(
        return_value=httpx.Response(
            200, json={"n_sources": 1, "n_platforms": 1, "card_ids": ["card_real"]}
        )
    )
    respx.post("http://scorer.test:8000/score").mock(
        side_effect=lambda req: httpx.Response(
            200,
            json={
                "dimension": json.loads(req.content)["rubric_id"].split("@")[0],
                "score": 4.0,
                "confidence": 0.9,
                "evidence_ids": ["invented#c99"],
                "features": {},
                "reason": "Fabricated",
                "rubric_version": json.loads(req.content)["rubric_id"],
                "model": "scorer-lora@v1",
                "abstained": False,
            },
        )
    )

    c = TestClient(app)
    resp = c.post(
        "/score-all",
        json={"run_id": "r3", "idea": "CLI helper", "profile": _profile()},
    )
    assert resp.status_code == 200
    for sc in resp.json()["scores"]:
        assert sc["evidence_ids"] == []
        assert sc["abstained"] is True
        assert sc["score"] is None


@respx.mock
def test_feature_blending_and_duplicate_propagation(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("KB_URL", "http://kb.test:8000")
    monkeypatch.setenv("ANALYST_URL", "http://analyst.test:8000")
    monkeypatch.setenv("SCORER_URL", "http://scorer.test:8000")
    monkeypatch.setenv("CRITIC_URL", "http://critic.test:8000")

    ev_item = {
        "evidence_id": "card_1#c0",
        "card_id": "card_1",
        "quote": "Existing SaaS clone",
        "source": "yc",
        "url": "https://ycombinator.com/companies/acme",
        "retrieved_at": "2026-12-01T00:00:00Z",
    }
    respx.post("http://kb.test:8000/search").mock(
        return_value=httpx.Response(
            200, json={"items": [ev_item], "cache_hit": False, "index_version": "v1"}
        )
    )
    respx.post("http://critic.test:8000/sanitize-check").mock(
        side_effect=lambda req: httpx.Response(
            200,
            json={
                "clean_texts": json.loads(req.content)["texts"],
                "blocked_count": 0,
                "flagged_indices": [],
            },
        )
    )
    respx.post("http://analyst.test:8000/features").mock(
        return_value=httpx.Response(
            200,
            json={
                "features": {"max_similarity_to_existing": 0.91},
                "most_similar_card": {"name": "AcmeSaaS"},
            },
        )
    )
    respx.post("http://kb.test:8000/features/source-counts").mock(
        return_value=httpx.Response(
            200, json={"n_sources": 4, "n_platforms": 2, "card_ids": ["card_1"]}
        )
    )
    respx.post("http://scorer.test:8000/score").mock(
        side_effect=lambda req: httpx.Response(
            200,
            json={
                "dimension": json.loads(req.content)["rubric_id"].split("@")[0],
                "score": 2.0,
                "confidence": 0.8,
                "evidence_ids": ["card_1#c0"],
                "features": {},
                "reason": "Clone check",
                "rubric_version": json.loads(req.content)["rubric_id"],
                "model": "scorer-lora@v1",
                "abstained": False,
            },
        )
    )

    c = TestClient(app)
    resp = c.post(
        "/score-all",
        json={"run_id": "r4", "idea": "Acme clone", "profile": _profile()},
    )
    assert resp.status_code == 200
    comp = next(s for s in resp.json()["scores"] if s["dimension"] == "competition")
    assert comp["duplicate_of"] == "AcmeSaaS"


def test_scorer_queue_is_shared_across_requests(monkeypatch):
    """Concurrent ideas share one scorer queue, so queueing never eats a call's timeout."""
    import asyncio

    from src import orchestrate

    monkeypatch.setenv("SCORER_MAX_INFLIGHT", "1")
    state = {"inflight": 0, "peak": 0}

    async def fake_call() -> None:
        async with orchestrate.scorer_semaphore():
            state["inflight"] += 1
            state["peak"] = max(state["peak"], state["inflight"])
            await asyncio.sleep(0.01)
            state["inflight"] -= 1

    async def scenario() -> None:
        first = orchestrate.scorer_semaphore()
        assert orchestrate.scorer_semaphore() is first
        await asyncio.gather(*(fake_call() for _ in range(12)))  # e.g. 2 ideas x 6 dimensions

    monkeypatch.setattr(orchestrate, "_SCORER_SEM", None)
    asyncio.run(scenario())
    assert state["peak"] == 1

    monkeypatch.setattr(orchestrate, "_SCORER_SEM", None)
    monkeypatch.setenv("SCORER_MAX_INFLIGHT", "3")
    assert orchestrate.scorer_semaphore()._value == 3
    monkeypatch.setattr(orchestrate, "_SCORER_SEM", None)
