"""Project §5.4 worked example: portfolio, 3.5/2.0/3.0/4.0/3.5/4.5."""

import pytest
from src.engine.decide import decide
from src.engine.inputs import inputs_from_request
from src.engine.scoring import weighted_score
from src.engine.sensitivity import shift_weight
from src.engine.whatif import search


def test_worked_example_is_go_70_5(cfg, make_req):
    v = decide(make_req(), cfg)
    assert v.verdict == "GO"
    assert v.score == 70.5
    assert v.gates.evidence == "pass"
    assert v.gates.feasibility == "pass"
    assert v.gates.risk == "pass"
    assert v.gates.duplicate == "pass"
    assert v.weights == {
        "demand_pain": 15,
        "competition": 15,
        "differentiation": 15,
        "feasibility": 25,
        "risk": 10,
        "learning": 20,
    }
    assert v.thresholds == {"T_go": 70.0, "T_no": 50.0, "floor": 1.5}
    # 0.7 * 0.8 + 0.3 * min(1, 5/5)
    assert v.confidence == pytest.approx(0.86)
    assert v.weakest_dimension == "competition"
    assert v.versions == {
        "engine": "m11@v1",
        "weights": "w1",
        "profile_weights": "portfolio@w1",
        "rubrics": "r1",
    }


def test_feasibility_weight_minus_20_gives_pivot(cfg, make_req, worked):
    w = shift_weight(cfg.presets["portfolio"], "feasibility", 0.8)
    assert w["feasibility"] == pytest.approx(20.0)
    assert w["demand_pain"] == pytest.approx(16.0)
    assert w["competition"] == pytest.approx(16.0)
    assert w["differentiation"] == pytest.approx(16.0)
    assert w["risk"] == pytest.approx(10.0 + 2 / 3)
    assert w["learning"] == pytest.approx(20.0 + 4 / 3)
    assert sum(w.values()) == pytest.approx(100.0)
    assert weighted_score(worked, w) == pytest.approx(69.8667, abs=1e-3)


def test_worked_example_is_borderline(cfg, make_req):
    v = decide(make_req(), cfg)
    assert v.stability == "BORDERLINE"
    assert v.sensitivity["runs"] == 14
    assert v.sensitivity["flipped"] == len(v.flips) >= 1
    assert "feasibility weight −20% → PIVOT (69.9)" in v.flips


def test_competition_2_to_3_is_stable_go(cfg, make_req, worked):
    changed = {**worked, "competition": 3.0}
    assert weighted_score(changed, cfg.presets["portfolio"]) == pytest.approx(73.5)
    shifted = shift_weight(cfg.presets["portfolio"], "feasibility", 0.8)
    assert weighted_score(changed, shifted) == pytest.approx(73.0667, abs=1e-3)
    v = decide(make_req(changed), cfg)
    assert v.verdict == "GO"
    assert v.score == 73.5
    assert v.stability == "STABLE"
    assert v.flips == []
    assert v.what_would_make_go == []


def test_whatif_suggests_competition_raise(cfg, make_req):
    req = make_req()
    sugg = search(inputs_from_request(req, cfg), cfg)
    comp = next(s for s in sugg if s.dimension == "competition")
    assert comp.change == "raise competition 2.0→3.0"
    assert comp.delta == pytest.approx(1.0)
    assert comp.new_score == 73.5
    assert comp.new_verdict == "GO"
    assert comp.stable is True

    v = decide(req, cfg)
    assert 1 <= len(v.what_would_make_go) <= cfg.max_suggestions
    assert all(c.new_verdict == "GO" and c.stable for c in v.what_would_make_go)
    assert any(
        c.dimension == "competition" and c.delta == pytest.approx(1.0) and c.new_score == 73.5
        for c in v.what_would_make_go
    )
    # suggestions are ordered by size of change
    deltas = [c.delta for c in v.what_would_make_go]
    assert deltas == sorted(deltas)
