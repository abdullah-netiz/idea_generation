"""Unit tests for M8 ideation debate loop: round cap, evidence drop, critic filter, clones."""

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
        skills=["python", "react"],
        hours_per_week=10,
        weeks_available=12,
        team_size=1,
        compute="laptop",
        goal="portfolio",
        interests=["devtools"],
    ).model_dump(mode="json")


def _llm_body(obj: dict) -> dict:
    return {
        "status": 200,
        "body": json.dumps(
            {
                "choices": [{"message": {"content": json.dumps(obj)}}],
                "usage": {"prompt_tokens": 80, "completion_tokens": 40},
            }
        ),
    }


@respx.mock
def test_debate_drops_no_evidence_clones_and_fatal_objections_and_caps_rounds(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("KB_URL", "http://kb.test:8000")
    monkeypatch.setenv("ANALYST_URL", "http://analyst.test:8000")
    monkeypatch.setenv("CRITIC_URL", "http://critic.test:8000")
    monkeypatch.setenv("TOOLS_URL", "http://tools.test:8000")

    respx.post("http://kb.test:8000/search").mock(
        return_value=httpx.Response(
            200,
            json={
                "items": [
                    {
                        "evidence_id": "card_1#c0",
                        "card_id": "card_1",
                        "quote": "Manual invoice chasing is slow",
                        "source": "hackernews",
                        "url": "https://news.ycombinator.com/item?id=1",
                        "retrieved_at": "2026-12-01T00:00:00Z",
                    }
                ],
                "cache_hit": False,
                "index_version": "v1",
            },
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

    def _analyst_features(req: httpx.Request) -> httpx.Response:
        txt = json.loads(req.content)["idea_text"]
        sim = 0.92 if "CloneApp" in txt else 0.35
        return httpx.Response(
            200,
            json={
                "features": {"max_similarity_to_existing": sim},
                "most_similar_card": {"name": "Invoicely"} if sim > 0.85 else None,
            },
        )

    respx.post("http://analyst.test:8000/features").mock(side_effect=_analyst_features)

    # Sequence LLM replies across Ideator + up to 3 rounds of (Gap Analyst, Skeptic)
    ideator_reply = _llm_body(
        {
            "ideas": [
                {
                    "title": "NoEvidenceIdea",
                    "one_liner": "No proof",
                    "target_user": "devs",
                    "core_features": ["a", "b", "c"],
                    "gap_evidence_ids": [],
                    "estimated_hours": 40,
                },
                {
                    "title": "CloneApp",
                    "one_liner": "Exact duplicate",
                    "target_user": "freelancers",
                    "core_features": ["a", "b", "c"],
                    "gap_evidence_ids": ["card_1#c0"],
                    "estimated_hours": 40,
                },
                {
                    "title": "FatalFlawIdea",
                    "one_liner": "Has fatal supported flaw",
                    "target_user": "freelancers",
                    "core_features": ["a", "b", "c"],
                    "gap_evidence_ids": ["card_1#c0"],
                    "estimated_hours": 40,
                },
                {
                    "title": "SurvivorIdea",
                    "one_liner": "Solid focused tool",
                    "target_user": "freelancers",
                    "core_features": ["a", "b", "c"],
                    "gap_evidence_ids": ["card_1#c0"],
                    "estimated_hours": 50,
                },
            ]
        }
    )

    llm_calls = {"n": 0}

    def _tools_llm(req: httpx.Request) -> httpx.Response:
        llm_calls["n"] += 1
        idx = llm_calls["n"]
        if idx == 1:
            return httpx.Response(200, json=ideator_reply)
        if idx % 2 == 0:
            # Gap analyst enriches every round so loop keeps going up to cap=3
            return httpx.Response(
                200,
                json=_llm_body(
                    {
                        "enrichments": [
                            {
                                "idea_title": "SurvivorIdea",
                                "complaints": [
                                    {"summary": f"Pain r{idx}", "evidence_id": "card_1#c0"}
                                ],
                                "missing_features": [],
                            }
                        ]
                    }
                ),
            )
        # Skeptic raises fatal objection on FatalFlawIdea + unsupported one on SurvivorIdea
        objs = [
            {
                "idea_title": "SurvivorIdea",
                "claim": "Unsupported claim",
                "evidence_ids": ["fake#c0"],
                "severity": "fatal",
            }
        ]
        if idx == 3:
            objs.append(
                {
                    "idea_title": "FatalFlawIdea",
                    "claim": "Proven blocker",
                    "evidence_ids": ["card_1#c0"],
                    "severity": "fatal",
                }
            )
        return httpx.Response(200, json=_llm_body({"objections": objs}))

    respx.post("http://tools.test:8000/fetch").mock(side_effect=_tools_llm)

    def _critic_check(req: httpx.Request) -> httpx.Response:
        claims = json.loads(req.content)["claims"]
        res = []
        for c in claims:
            if "card_1#c0" in c["evidence_ids"]:
                res.append(
                    {
                        "text": c["text"],
                        "status": "supported",
                        "evidence_ids": ["card_1#c0"],
                        "reason": "Supported",
                    }
                )
            else:
                res.append(
                    {
                        "text": c["text"],
                        "status": "unsupported",
                        "evidence_ids": [],
                        "reason": "Missing",
                    }
                )
        return httpx.Response(200, json={"results": res})

    respx.post("http://critic.test:8000/check").mock(side_effect=_critic_check)

    c = TestClient(app)
    resp = c.post(
        "/debate",
        json={"run_id": "d1", "profile": _profile(), "niches": [], "gaps": [], "rounds_max": 10},
    )
    assert resp.status_code == 200
    data = resp.json()
    assert data["rounds_run"] == 3  # capped at 3 despite rounds_max=10
    assert [s["title"] for s in data["survivors"]] == ["SurvivorIdea"]
    dropped_reasons = {d["title"]: d["reason"] for d in data["dropped"]}
    assert dropped_reasons["NoEvidenceIdea"] == "no_valid_gap_evidence"
    assert dropped_reasons["CloneApp"].startswith("renamed_clone_similarity_")
    assert dropped_reasons["FatalFlawIdea"] == "defeated_by_supported_fatal_objection"


@respx.mock
def test_challenge_objections_filters_unsupported(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("CRITIC_URL", "http://critic.test:8000")
    monkeypatch.setenv("TOOLS_URL", "http://tools.test:8000")
    respx.post("http://tools.test:8000/fetch").mock(
        return_value=httpx.Response(
            200,
            json=_llm_body(
                {
                    "objections": [
                        {
                            "idea_title": "X",
                            "dimension": "competition",
                            "claim": "Backed objection",
                            "evidence_ids": ["card_1#c0"],
                            "severity": "moderate",
                        },
                        {
                            "idea_title": "X",
                            "dimension": "risk",
                            "claim": "Unsupported guess",
                            "evidence_ids": ["fake#c9"],
                            "severity": "fatal",
                        },
                    ]
                }
            ),
        )
    )
    respx.post("http://critic.test:8000/check").mock(
        return_value=httpx.Response(
            200,
            json={
                "results": [
                    {
                        "text": "Backed objection",
                        "status": "supported",
                        "evidence_ids": ["card_1#c0"],
                        "reason": "Verified",
                    },
                    {
                        "text": "Unsupported guess",
                        "status": "unsupported",
                        "evidence_ids": [],
                        "reason": "Missing",
                    },
                ]
            },
        )
    )
    c = TestClient(app)
    resp = c.post(
        "/challenge-objections",
        json={
            "run_id": "ch1",
            "idea": "CLI helper",
            "evidence": [
                {
                    "evidence_id": "card_1#c0",
                    "card_id": "card_1",
                    "quote": "Comp",
                    "source": "hn",
                    "url": "https://x.com",
                    "retrieved_at": "2026-12-01T00:00:00Z",
                }
            ],
        },
    )
    assert resp.status_code == 200
    objs = resp.json()["objections"]
    assert len(objs) == 1
    assert objs[0]["claim"] == "Backed objection"


@respx.mock
def test_debate_early_stops_when_unchanged(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("KB_URL", "http://kb.test:8000")
    monkeypatch.setenv("ANALYST_URL", "http://analyst.test:8000")
    monkeypatch.setenv("CRITIC_URL", "http://critic.test:8000")
    monkeypatch.setenv("TOOLS_URL", "http://tools.test:8000")

    respx.post("http://kb.test:8000/search").mock(
        return_value=httpx.Response(
            200,
            json={
                "items": [
                    {
                        "evidence_id": "card_1#c0",
                        "card_id": "card_1",
                        "quote": "Pain",
                        "source": "hn",
                        "url": "https://x.com",
                        "retrieved_at": "2026-12-01T00:00:00Z",
                    }
                ],
                "cache_hit": False,
                "index_version": "v1",
            },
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
            200, json={"features": {"max_similarity_to_existing": 0.2}, "most_similar_card": None}
        )
    )
    ideator_reply = _llm_body(
        {
            "ideas": [
                {
                    "title": "SolidIdea",
                    "one_liner": "Good idea",
                    "target_user": "devs",
                    "core_features": ["a", "b", "c"],
                    "gap_evidence_ids": ["card_1#c0"],
                    "estimated_hours": 30,
                }
            ]
        }
    )
    respx.post("http://tools.test:8000/fetch").mock(
        side_effect=[
            httpx.Response(200, json=ideator_reply),
            httpx.Response(200, json=_llm_body({"additions": []})),
            httpx.Response(200, json=_llm_body({"objections": []})),
        ]
    )
    c = TestClient(app)
    resp = c.post(
        "/debate",
        json={"run_id": "d_early", "profile": _profile(), "niches": [], "gaps": []},
    )
    assert resp.status_code == 200
    assert resp.json()["rounds_run"] == 1
    assert [s["title"] for s in resp.json()["survivors"]] == ["SolidIdea"]


def test_restates_claim_detects_echo_of_challenged_claim() -> None:
    from src.debate import restates_claim

    claim = (
        "The need for a low-cost humidity monitor for hobby beekeepers is clear, and the niche "
        "is not served by existing commercial sensors, so competition is low."
    )
    # What qwen2.5:7b returned live on 2026-12-10 for this challenge.
    echo = "The niche is not served by existing commercial sensors, so competition is low."
    real = "BroodMinder and Arnia already sell hive humidity sensors to hobby beekeepers."
    assert restates_claim(echo, claim)
    assert not restates_claim(real, claim)
    # A real rebuttal from the live run reuses most of the claim's words and must be kept.
    restaurant = (
        "The idea addresses a documented gap in the market by integrating online ordering, "
        "inventory forecasting, and staff shift scheduling into one platform, which is not "
        "currently available as a single solution. This aligns with the evidence that existing "
        "products like Marble and Shire are replacing disconnected point solutions."
    )
    rebuttal = (
        "Shire already integrates online ordering, inventory forecasting, and staff shift "
        "scheduling into one platform."
    )
    assert not restates_claim(rebuttal, restaurant)
    assert restates_claim(restaurant.split(". ")[0] + ".", restaurant)
    assert not restates_claim(echo, None)


@respx.mock
def test_challenge_drops_objection_that_restates_claim(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("CRITIC_URL", "http://critic.test:8000")
    monkeypatch.setenv("TOOLS_URL", "http://tools.test:8000")
    claim = "The niche is not served by existing commercial sensors, so competition is low."
    llm = respx.post("http://tools.test:8000/fetch").mock(
        return_value=httpx.Response(
            200,
            json=_llm_body(
                {
                    "objections": [
                        {
                            "idea_title": "X",
                            "claim": claim,
                            "evidence_ids": ["card_1#c0"],
                            "severity": "moderate",
                        },
                        {
                            "idea_title": "X",
                            "claim": "Two funded products already sell hive sensors",
                            "evidence_ids": ["card_1#c0"],
                            "severity": "moderate",
                        },
                    ]
                }
            ),
        )
    )
    check = respx.post("http://critic.test:8000/check").mock(
        return_value=httpx.Response(
            200,
            json={
                "results": [
                    {
                        "text": "x",
                        "status": "supported",
                        "evidence_ids": ["card_1#c0"],
                        "reason": "ok",
                    }
                ]
            },
        )
    )
    c = TestClient(app)
    resp = c.post(
        "/challenge-objections",
        json={
            "run_id": "ch2",
            "idea": "Hive humidity logger",
            "claim": claim,
            "evidence": [
                {
                    "evidence_id": "card_1#c0",
                    "card_id": "card_1",
                    "quote": "Comp",
                    "source": "hn",
                    "url": "https://x.com",
                    "retrieved_at": "2026-12-01T00:00:00Z",
                }
            ],
        },
    )
    assert resp.status_code == 200
    objs = resp.json()["objections"]
    assert [o["claim"] for o in objs] == ["Two funded products already sell hive sensors"]
    sent = json.loads(check.calls[0].request.content)["claims"]
    assert [c["text"] for c in sent] == ["Two funded products already sell hive sensors"]
    prompt = json.loads(llm.calls[0].request.content)
    assert "CONTRADICTS the claim" in json.dumps(prompt)
