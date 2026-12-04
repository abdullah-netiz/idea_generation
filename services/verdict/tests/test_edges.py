"""Threshold, floor and confidence edges. Thresholds compare unrounded values with 1e-9 slack."""

import pytest
from src.engine.decide import decide

ALL = ("demand_pain", "competition", "differentiation", "feasibility", "risk", "learning")
# demand_pain gets weight 1 so a 0.05 change moves the score by exactly 0.01
FINE = {
    "demand_pain": 1,
    "competition": 19,
    "differentiation": 20,
    "feasibility": 20,
    "risk": 20,
    "learning": 20,
}


def _uniform(x: float, **over: float) -> dict[str, float]:
    return {**{d: x for d in ALL}, **over}


def test_score_exactly_70_is_go(cfg, make_req):
    v = decide(make_req(_uniform(3.5)), cfg)
    assert v.score == 70.0
    assert v.verdict == "GO"


def test_score_69_99_is_pivot(cfg, make_req):
    v = decide(make_req(_uniform(3.5, demand_pain=3.45), weights_override=FINE), cfg)
    assert v.score == 69.99
    assert v.verdict == "PIVOT"
    assert v.weakest_dimension == "demand_pain"


def test_score_exactly_70_with_override_is_go(cfg, make_req):
    v = decide(make_req(_uniform(3.5), weights_override=FINE), cfg)
    assert v.score == 70.0
    assert v.verdict == "GO"
    assert v.versions["profile_weights"] == "override@w1"


def test_score_exactly_50_is_pivot(cfg, make_req):
    v = decide(make_req(_uniform(2.5)), cfg)
    assert v.score == 50.0
    assert v.verdict == "PIVOT"
    assert v.weakest_dimension is not None


def test_score_49_99_is_no_go(cfg, make_req):
    v = decide(make_req(_uniform(2.5, demand_pain=2.45), weights_override=FINE), cfg)
    assert v.score == 49.99
    assert v.verdict == "NO-GO"
    assert v.weakest_dimension == "demand_pain"


def test_floor_1_5_is_not_a_breach(cfg, make_req):
    v = decide(make_req(_uniform(5.0, risk=1.5)), cfg)
    assert v.score == 93.0
    assert v.verdict == "GO"


def test_floor_1_49_is_a_breach_pivot_naming_dim(cfg, make_req):
    v = decide(make_req(_uniform(5.0, risk=1.49)), cfg)
    assert v.score == 92.98
    assert v.verdict == "PIVOT"
    assert v.weakest_dimension == "risk"
    assert any("risk" in r and "floor" in r for r in v.reasons)


def test_floor_does_not_apply_to_learning(cfg, make_req):
    v = decide(make_req(_uniform(5.0, learning=0.5)), cfg)
    assert v.score == pytest.approx(82.0)
    assert v.verdict == "GO"


def test_weakest_is_breaching_dim_not_lowest_weighted(cfg, make_req):
    v = decide(make_req(_uniform(5.0, competition=1.4, demand_pain=1.0)), cfg)
    assert v.verdict in ("PIVOT", "NO-GO")
    assert v.weakest_dimension == "demand_pain"


def test_confidence_exactly_0_5_passes(cfg, make_req):
    # 0.7 * 2/7 + 0.3 * min(1, 5/5) = 0.5
    v = decide(make_req(confidence=2 / 7, n_sources=5), cfg)
    assert v.confidence == 0.5
    assert v.verdict == "GO"


def test_confidence_0_49_is_insufficient(cfg, make_req):
    # 0.7 * (0.19/0.7) + 0.3 = 0.49
    v = decide(make_req(confidence=0.19 / 0.7, n_sources=5), cfg)
    assert v.confidence == 0.49
    assert v.verdict == "INSUFFICIENT_EVIDENCE"
    assert any("confidence too low (0.49" in r for r in v.reasons)


def test_confidence_uses_source_saturation(cfg, make_req):
    v = decide(make_req(confidence=0.5, n_sources=10), cfg)
    assert v.confidence == pytest.approx(0.7 * 0.5 + 0.3)


def test_confidence_ignores_abstained_dims(cfg, make_req, worked):
    conf = {d: 0.9 for d in ALL}
    conf["learning"] = 0.0
    v = decide(make_req({**worked, "learning": None}, confidence=conf), cfg)
    assert v.confidence == pytest.approx(0.7 * 0.9 + 0.3)
