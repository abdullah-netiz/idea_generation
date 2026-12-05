"""HTTP API of M11 (FastAPI TestClient, no network)."""

import pytest
from contracts import Verdict
from fastapi.testclient import TestClient
from src.engine.decide import decide
from src.main import app, get_engine_config


@pytest.fixture(scope="module")
def client() -> TestClient:
    return TestClient(app)


@pytest.fixture
def spec_client(cfg):
    app.dependency_overrides[get_engine_config] = lambda: cfg
    try:
        yield TestClient(app)
    finally:
        app.dependency_overrides.pop(get_engine_config, None)


def _body(req) -> dict:
    return req.model_dump(mode="json")


def test_health_ready_metrics(client):
    assert client.get("/health").status_code == 200
    assert client.get("/ready").status_code == 200
    assert client.get("/metrics").status_code == 200


def test_post_verdict(spec_client, make_req):
    r = spec_client.post("/verdict", json=_body(make_req()))
    assert r.status_code == 200, r.text
    v = Verdict.model_validate(r.json())
    assert v.verdict == "GO"
    assert v.score == 70.5
    assert v.stability == "BORDERLINE"
    assert "feasibility weight −20% → PIVOT (69.9)" in v.flips
    assert v.sensitivity == {"runs": 14, "flipped": len(v.flips)}


def test_post_verdict_uses_live_config(client, live_cfg, make_req):
    req = make_req()
    r = client.post("/verdict", json=_body(req))
    assert r.status_code == 200, r.text
    v = Verdict.model_validate(r.json())
    expected = decide(req, live_cfg)
    assert v.thresholds == live_cfg.thresholds()
    assert v.verdict == expected.verdict
    assert v.score == expected.score


def test_post_verdict_is_deterministic(spec_client, make_req):
    body = _body(make_req())
    assert (
        spec_client.post("/verdict", json=body).json()
        == spec_client.post("/verdict", json=body).json()
    )


def test_post_whatif_search(spec_client, make_req):
    r = spec_client.post("/whatif", json={"base": _body(make_req())})
    assert r.status_code == 200, r.text
    v = r.json()
    assert v["verdict"] == "GO"
    assert any(
        c["dimension"] == "competition" and c["new_score"] == 73.5 for c in v["what_would_make_go"]
    )


def test_post_whatif_explicit(spec_client, make_req):
    r = spec_client.post(
        "/whatif", json={"base": _body(make_req()), "score_changes": {"competition": 3.0}}
    )
    assert r.status_code == 200, r.text
    v = r.json()
    assert (v["verdict"], v["score"], v["stability"]) == ("GO", 73.5, "STABLE")


def test_post_sensitivity(spec_client, make_req):
    r = spec_client.post("/sensitivity", json=_body(make_req()))
    assert r.status_code == 200, r.text
    body = r.json()
    assert set(body) == {"runs", "flipped", "flips"}
    assert body["runs"] == 14
    assert body["flipped"] == len(body["flips"]) >= 1


def test_post_challenge_apply(spec_client, make_req):
    r = spec_client.post("/challenge-apply", json=_body(make_req(objections=[("competition", 3)])))
    assert r.status_code == 200, r.text
    v = r.json()
    assert v["score"] == 67.5
    assert v["verdict"] == "PIVOT"
    comp = next(s for s in v["scores"] if s["dimension"] == "competition")
    assert comp["score"] == 1.0


def test_get_config(client, live_cfg):
    r = client.get("/config")
    assert r.status_code == 200
    c = r.json()
    assert c == live_cfg.to_dict()
    assert 0 <= c["thresholds"]["T_no"] <= c["thresholds"]["T_go"] <= 100
    assert c["presets"]["portfolio"]["feasibility"] == 25
    assert c["engine_version"].startswith("m11@")


def test_invalid_weights_override_is_problem_json(client, make_req):
    body = _body(make_req())
    body["weights_override"] = {
        "demand_pain": 50,
        "competition": 10,
        "differentiation": 10,
        "feasibility": 10,
        "risk": 10,
        "learning": 0,
    }  # sums to 90
    r = client.post("/verdict", json=body)
    assert r.status_code == 422
    j = r.json()
    assert j["error"] == "invalid_input"
    assert "sum to 100" in j["detail"]


def test_schema_violation_is_problem_json(client, make_req):
    body = _body(make_req())
    body["n_sources"] = -1
    r = client.post("/verdict", json=body)
    assert r.status_code == 422
    assert r.json()["error"] == "invalid_input"


def test_unknown_field_rejected(client, make_req):
    body = _body(make_req())
    body["surprise"] = True
    assert client.post("/verdict", json=body).status_code == 422


def test_invalid_whatif_is_problem_json(client, make_req):
    r = client.post(
        "/whatif", json={"base": _body(make_req()), "profile_changes": {"hours_per_week": 500}}
    )
    assert r.status_code == 422
    assert r.json()["error"] == "invalid_input"
