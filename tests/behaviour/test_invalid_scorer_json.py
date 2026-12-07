"""Behaviour: invalid JSON from local scorer retries once and falls back or abstains."""

from __future__ import annotations

import json
import sys
from pathlib import Path

import httpx
import pytest
import respx
from common.settings import get_settings
from contracts import EvidenceItem, ScoreRequest, StudentProfile
from fastapi.testclient import TestClient

SCORER_ROOT = Path(__file__).resolve().parents[2] / "services" / "scorer"
if str(SCORER_ROOT) not in sys.path:
    sys.path.insert(0, str(SCORER_ROOT))

from src.main import app as scorer_app  # noqa: E402


@pytest.fixture(autouse=True)
def _clear_cache():
    get_settings.cache_clear()
    yield
    get_settings.cache_clear()


def _req_payload() -> dict:
    return ScoreRequest(
        rubric_id="demand_pain@v1",
        idea="Invoice follow-up CLI for freelancers",
        profile=StudentProfile(
            user_id="bt-user",
            skills=["python"],
            hours_per_week=10,
            weeks_available=8,
            team_size=1,
            compute="laptop",
            goal="portfolio",
        ),
        evidence=[
            EvidenceItem(
                evidence_id="card_99#c0",
                card_id="card_99",
                quote="Clients pay my invoices 60 days late",
                source="hackernews",
                url="https://news.ycombinator.com/item?id=99",
                retrieved_at="2026-12-01T00:00:00Z",
            )
        ],
        features={"n_sources": 3.0},
    ).model_dump(mode="json")


@respx.mock
def test_invalid_scorer_json_retries_then_falls_back_to_hosted(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("SCORER_MODE", "local")
    monkeypatch.setenv("LLAMA_URL", "http://llama.test:8081")
    monkeypatch.setenv("TOOLS_URL", "http://tools.test:8000")

    llama_route = respx.post("http://llama.test:8081/v1/chat/completions").mock(
        return_value=httpx.Response(200, json={"choices": [{"message": {"content": "{bad json"}}]})
    )
    tools_route = respx.post("http://tools.test:8000/fetch").mock(
        return_value=httpx.Response(
            200,
            json={
                "status": 200,
                "body": json.dumps(
                    {
                        "choices": [
                            {
                                "message": {
                                    "content": json.dumps(
                                        {
                                            "score": 3.5,
                                            "confidence": 0.8,
                                            "evidence_ids": ["card_99#c0"],
                                            "reason": "Hosted fallback succeeded.",
                                            "abstained": False,
                                        }
                                    )
                                }
                            }
                        ],
                        "usage": {"prompt_tokens": 50, "completion_tokens": 25},
                    }
                ),
            },
        )
    )

    c = TestClient(scorer_app)
    resp = c.post("/score", json=_req_payload())
    assert resp.status_code == 200
    assert llama_route.call_count == 2  # initial attempt + 1 retry
    assert tools_route.call_count == 1  # fell back to hosted via M5
    body = resp.json()
    assert body["score"] == 3.5
    assert body["model"].startswith("hosted:")
