"""Unit tests for M10 scorer: local mode, retry, hosted fallback, and evidence stripping."""

from __future__ import annotations

import json

import httpx
import pytest
import respx
from common.settings import get_settings
from contracts import EvidenceItem, ScoreRequest, StudentProfile
from fastapi.testclient import TestClient
from src.main import app


@pytest.fixture(autouse=True)
def _clear_settings_cache():
    get_settings.cache_clear()
    yield
    get_settings.cache_clear()


def _sample_request(*, with_evidence: bool = True) -> dict:
    ev = (
        [
            EvidenceItem(
                evidence_id="card_1#c0",
                card_id="card_1",
                quote="Users complain about slow exports",
                source="hackernews",
                url="https://news.ycombinator.com/item?id=1",
                retrieved_at="2026-12-01T00:00:00Z",
            )
        ]
        if with_evidence
        else []
    )
    req = ScoreRequest(
        rubric_id="demand_pain@v1",
        idea="Fast CSV exporter CLI",
        profile=StudentProfile(
            user_id="u1",
            skills=["python"],
            hours_per_week=10,
            weeks_available=8,
            team_size=1,
            compute="laptop",
            goal="portfolio",
        ),
        evidence=ev,
        features={"n_sources": 3.0},
    )
    return req.model_dump(mode="json")


def test_health_ready_metrics(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("SCORER_MODE", "hosted")
    client = TestClient(app)
    assert client.get("/health").status_code == 200
    assert client.get("/ready").status_code == 200
    assert client.get("/metrics").status_code == 200
    assert client.get("/info").json()["mode"] == "hosted"


@respx.mock
def test_local_valid_score(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("SCORER_MODE", "local")
    monkeypatch.setenv("LLAMA_URL", "http://llama.test:8081")
    respx.post("http://llama.test:8081/v1/chat/completions").mock(
        return_value=httpx.Response(
            200,
            json={
                "choices": [
                    {
                        "message": {
                            "content": json.dumps(
                                {
                                    "score": 3.7,
                                    "confidence": 0.82,
                                    "evidence_ids": ["card_1#c0", "fake_hallucinated#c9"],
                                    "reason": "Direct user complaints in HN.",
                                    "abstained": False,
                                }
                            )
                        }
                    }
                ],
                "usage": {"prompt_tokens": 120, "completion_tokens": 45},
            },
        )
    )
    client = TestClient(app)
    resp = client.post("/score", json=_sample_request())
    assert resp.status_code == 200
    data = resp.json()
    assert data["model"] == "scorer-lora@v1"
    assert data["score"] == 3.5
    assert data["evidence_ids"] == ["card_1#c0"]
    assert data["abstained"] is False


@respx.mock
def test_local_invalid_json_retry_succeeds(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("SCORER_MODE", "local")
    monkeypatch.setenv("LLAMA_URL", "http://llama.test:8081")
    route = respx.post("http://llama.test:8081/v1/chat/completions").mock(
        side_effect=[
            httpx.Response(200, json={"choices": [{"message": {"content": "not json at all"}}]}),
            httpx.Response(
                200,
                json={
                    "choices": [
                        {
                            "message": {
                                "content": json.dumps(
                                    {
                                        "score": 4.0,
                                        "confidence": 0.9,
                                        "evidence_ids": ["card_1#c0"],
                                        "reason": "Fixed on retry.",
                                        "abstained": False,
                                    }
                                )
                            }
                        }
                    ]
                },
            ),
        ]
    )
    client = TestClient(app)
    resp = client.post("/score", json=_sample_request())
    assert resp.status_code == 200
    assert route.call_count == 2
    assert resp.json()["model"] == "scorer-lora@v1"
    assert resp.json()["score"] == 4.0


@respx.mock
def test_local_invalid_twice_falls_back_to_hosted(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("SCORER_MODE", "local")
    monkeypatch.setenv("LLAMA_URL", "http://llama.test:8081")
    monkeypatch.setenv("TOOLS_URL", "http://tools.test:8000")
    monkeypatch.setenv("HOSTED_LLM_MODEL", "qwen/qwen3.8-27b")

    respx.post("http://llama.test:8081/v1/chat/completions").mock(
        return_value=httpx.Response(200, json={"choices": [{"message": {"content": "{bad"}}]})
    )
    respx.post("http://tools.test:8000/fetch").mock(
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
                                            "score": 3.0,
                                            "confidence": 0.75,
                                            "evidence_ids": ["card_1#c0"],
                                            "reason": "Hosted fallback score.",
                                            "abstained": False,
                                        }
                                    )
                                }
                            }
                        ],
                        "usage": {"prompt_tokens": 100, "completion_tokens": 30},
                    }
                ),
            },
        )
    )

    client = TestClient(app)
    resp = client.post("/score", json=_sample_request())
    assert resp.status_code == 200
    data = resp.json()
    assert data["model"] == "hosted:qwen/qwen3.8-27b"
    assert data["score"] == 3.0
    metrics_txt = client.get("/metrics").text
    assert 'scorer_fallbacks_total{reason="invalid_json"}' in metrics_txt


@respx.mock
def test_only_fake_evidence_forces_abstain(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("SCORER_MODE", "local")
    monkeypatch.setenv("LLAMA_URL", "http://llama.test:8081")
    respx.post("http://llama.test:8081/v1/chat/completions").mock(
        return_value=httpx.Response(
            200,
            json={
                "choices": [
                    {
                        "message": {
                            "content": json.dumps(
                                {
                                    "score": 4.5,
                                    "confidence": 0.8,
                                    "evidence_ids": ["invented_id#c99"],
                                    "reason": "Made-up citation.",
                                    "abstained": False,
                                }
                            )
                        }
                    }
                ]
            },
        )
    )
    client = TestClient(app)
    resp = client.post("/score", json=_sample_request())
    assert resp.status_code == 200
    data = resp.json()
    assert data["abstained"] is True
    assert data["score"] is None
    assert data["evidence_ids"] == []


def test_empty_evidence_abstains_immediately(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("SCORER_MODE", "hosted")
    client = TestClient(app)
    resp = client.post("/score", json=_sample_request(with_evidence=False))
    assert resp.status_code == 200
    data = resp.json()
    assert data["abstained"] is True
    assert data["score"] is None


@respx.mock
def test_local_null_confidence_abstention(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("SCORER_MODE", "local")
    monkeypatch.setenv("LLAMA_URL", "http://llama.test:8081")
    respx.post("http://llama.test:8081/v1/chat/completions").mock(
        return_value=httpx.Response(
            200,
            json={
                "choices": [
                    {
                        "message": {
                            "content": json.dumps(
                                {
                                    "score": None,
                                    "confidence": None,
                                    "evidence_ids": [],
                                    "reason": "No matching evidence.",
                                    "abstained": True,
                                }
                            )
                        }
                    }
                ]
            },
        )
    )
    client = TestClient(app)
    resp = client.post("/score", json=_sample_request())
    assert resp.status_code == 200
    data = resp.json()
    assert data["model"] == "scorer-lora@v1"
    assert data["abstained"] is True
    assert data["confidence"] == 0.2


@respx.mock
def test_local_abstain_with_rich_evidence_falls_back_to_hosted(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("SCORER_MODE", "local")
    monkeypatch.setenv("LLAMA_URL", "http://llama.test:8081")
    monkeypatch.setenv("TOOLS_URL", "http://tools.test:8000")
    monkeypatch.setenv("HOSTED_LLM_MODEL", "qwen/qwen3.8-27b")

    respx.post("http://llama.test:8081/v1/chat/completions").mock(
        return_value=httpx.Response(
            200,
            json={
                "choices": [
                    {
                        "message": {
                            "content": json.dumps(
                                {
                                    "score": None,
                                    "confidence": 0.4,
                                    "evidence_ids": [],
                                    "reason": "Too uncertain locally.",
                                    "abstained": True,
                                }
                            )
                        }
                    }
                ]
            },
        )
    )
    respx.post("http://tools.test:8000/fetch").mock(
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
                                            "score": 4.0,
                                            "confidence": 0.85,
                                            "evidence_ids": ["card_1#c0", "card_2#c0"],
                                            "reason": "Clear evidence across HN and GitHub.",
                                            "abstained": False,
                                        }
                                    )
                                }
                            }
                        ]
                    }
                ),
            },
        )
    )
    req = _sample_request()
    req["evidence"].append(
        {
            "evidence_id": "card_2#c0",
            "card_id": "card_2",
            "quote": "Strong GitHub demand",
            "source": "github",
            "url": "https://github.com/org/repo",
            "retrieved_at": "2026-12-01T00:00:00Z",
        }
    )
    client = TestClient(app)
    resp = client.post("/score", json=req)
    assert resp.status_code == 200
    data = resp.json()
    assert data["model"] == "hosted:qwen/qwen3.8-27b"
    assert data["score"] == 4.0
    assert data["abstained"] is False


@respx.mock
def test_local_abstain_kept_when_hosted_fallback_fails(monkeypatch: pytest.MonkeyPatch) -> None:
    """A failing hosted fallback (401 / 429 / timeout) returns the local abstention, not a 502."""
    monkeypatch.setenv("SCORER_MODE", "local")
    monkeypatch.setenv("LLAMA_URL", "http://llama.test:8081")
    monkeypatch.setenv("TOOLS_URL", "http://tools.test:8000")
    monkeypatch.setenv("HOSTED_LLM_MODEL", "qwen/qwen3.8-27b")
    local = {
        "score": None,
        "confidence": 0.3,
        "evidence_ids": [],
        "reason": "Evidence does not show the problem.",
        "abstained": True,
    }
    respx.post("http://llama.test:8081/v1/chat/completions").mock(
        return_value=httpx.Response(
            200, json={"choices": [{"message": {"content": json.dumps(local)}}]}
        )
    )
    hosted = respx.post("http://tools.test:8000/fetch").mock(
        return_value=httpx.Response(
            200, json={"status": 401, "body": json.dumps({"error": {"message": "Invalid API Key"}})}
        )
    )
    req = _sample_request()
    req["evidence"].append(
        {
            "evidence_id": "card_2#c0",
            "card_id": "card_2",
            "quote": "Strong GitHub demand",
            "source": "github",
            "url": "https://github.com/org/repo",
            "retrieved_at": "2026-12-01T00:00:00Z",
        }
    )
    client = TestClient(app)
    resp = client.post("/score", json=req)
    assert resp.status_code == 200
    data = resp.json()
    assert hosted.called
    assert data["abstained"] is True
    assert data["score"] is None
    assert data["model"] == "scorer-lora@v1"
    assert data["reason"] == "Evidence does not show the problem."
    metrics_txt = client.get("/metrics").text
    assert 'scorer_fallbacks_total{reason="hosted_failed_kept_local"}' in metrics_txt


@respx.mock
def test_hosted_failure_without_local_answer_still_raises(monkeypatch: pytest.MonkeyPatch) -> None:
    """Hosted-only mode has no local answer to keep, so the error still surfaces (502)."""
    monkeypatch.setenv("SCORER_MODE", "hosted")
    monkeypatch.setenv("TOOLS_URL", "http://tools.test:8000")
    respx.post("http://tools.test:8000/fetch").mock(
        return_value=httpx.Response(200, json={"status": 401, "body": "{}"})
    )
    client = TestClient(app, raise_server_exceptions=False)
    resp = client.post("/score", json=_sample_request())
    assert resp.status_code >= 500


def test_llama_inflight_limit_from_env(monkeypatch: pytest.MonkeyPatch) -> None:
    from src import engine

    monkeypatch.setattr(engine, "_LLAMA_SEM", None)
    monkeypatch.delenv("LLAMA_MAX_INFLIGHT", raising=False)
    assert engine.llama_semaphore()._value == 1
    assert engine.llama_semaphore() is engine.llama_semaphore()
    monkeypatch.setattr(engine, "_LLAMA_SEM", None)
    monkeypatch.setenv("LLAMA_MAX_INFLIGHT", "3")
    assert engine.llama_semaphore()._value == 3
    monkeypatch.setattr(engine, "_LLAMA_SEM", None)


@respx.mock
def test_ready_with_ollama_backend_without_health(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("SCORER_MODE", "local")
    monkeypatch.setenv("LLAMA_URL", "http://ollama.test:11434")
    respx.get("http://ollama.test:11434/health").mock(return_value=httpx.Response(404))
    respx.get("http://ollama.test:11434/v1/models").mock(
        return_value=httpx.Response(200, json={"data": [{"id": "scorer-lora:v2"}]})
    )
    assert TestClient(app).get("/ready").status_code == 200


@respx.mock
def test_not_ready_when_llama_is_loading(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("SCORER_MODE", "local")
    monkeypatch.setenv("LLAMA_URL", "http://llama.test:8081")
    respx.get("http://llama.test:8081/health").mock(return_value=httpx.Response(503))
    assert TestClient(app).get("/ready").status_code == 503


def test_score_cache_key_depends_on_profile() -> None:
    from contracts import ScoreRequest
    from src.engine import _score_cache_key

    base = {"rubric_id": "feasibility@v1", "idea": "same idea", "evidence": [], "features": {}}
    p = {"user_id": "u", "skills": ["python"], "hours_per_week": 2, "weeks_available": 10}
    small = ScoreRequest(**base, profile=p)
    big = ScoreRequest(**base, profile={**p, "hours_per_week": 20, "team_size": 4})
    assert _score_cache_key(small, "local") != _score_cache_key(big, "local")
