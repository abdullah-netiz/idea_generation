"""Accepted objections: -0.5 each (max -1.0 per dimension), confidence -0.1 each."""

import pytest

from src.engine.challenge import apply_challenge
from src.engine.decide import decide
from src.engine.errors import EngineInputError
from src.engine.inputs import Dim


def _dims(score: float = 3.0, conf: float = 0.8) -> dict[str, Dim]:
    return {"competition": Dim("competition", score, conf),
            "demand_pain": Dim("demand_pain", 4.0, 0.9)}


@pytest.mark.parametrize("n,score,conf", [(1, 2.5, 0.7), (2, 2.0, 0.6), (3, 2.0, 0.5),
                                          (5, 2.0, 0.3)])
def test_penalty_per_objection_and_cap(cfg, n, score, conf):
    out, changes = apply_challenge(_dims(), {"competition": n}, cfg)
    assert out["competition"].score == pytest.approx(score)
    assert out["competition"].confidence == pytest.approx(conf)
    assert out["demand_pain"] == _dims()["demand_pain"]  # untouched
    assert len(changes) == 1
    c = changes[0]
    assert (c.dimension, c.objections) == ("competition", n)
    assert c.score_before == 3.0
    assert "competition" in c.describe()


def test_cap_is_minus_one_after_three_objections_and_confidence_minus_0_3(cfg):
    out, _ = apply_challenge(_dims(), {"competition": 3}, cfg)
    assert 3.0 - out["competition"].score == pytest.approx(1.0)
    assert 0.8 - out["competition"].confidence == pytest.approx(0.3)


def test_score_and_confidence_floor_at_zero(cfg):
    out, _ = apply_challenge(_dims(score=0.3, conf=0.2), {"competition": 3}, cfg)
    assert out["competition"].score == 0.0
    assert out["competition"].confidence == 0.0


def test_no_objections_no_changes(cfg):
    out, changes = apply_challenge(_dims(), {}, cfg)
    assert out == _dims()
    assert changes == []


def test_objection_for_absent_dimension_is_ignored(cfg):
    out, changes = apply_challenge(_dims(), {"risk": 2}, cfg)
    assert changes == []
    assert "risk" not in out


def test_challenge_applied_before_scoring(cfg, make_req):
    v = decide(make_req(objections=[("competition", 3)]), cfg)
    # competition 2.0 -> 1.0 (cap): score 70.5 - 15*1/5 = 67.5, and 1.0 is below the floor
    assert v.score == 67.5
    assert v.verdict == "PIVOT"
    assert v.weakest_dimension == "competition"
    comp = next(s for s in v.scores if s.dimension == "competition")
    assert comp.score == 1.0
    assert comp.confidence == pytest.approx(0.5)
    assert any(r.startswith("challenge: competition") for r in v.reasons)


def test_challenge_lowers_overall_confidence(cfg, make_req):
    base = decide(make_req(), cfg)
    v = decide(make_req(objections=[("demand_pain", 1), ("risk", 2)]), cfg)
    # mean confidence drops by (0.1 + 0.2) / 6
    assert base.confidence - v.confidence == pytest.approx(0.7 * 0.3 / 6, abs=1e-4)


def test_objection_on_unknown_dimension_is_rejected(cfg, make_req):
    with pytest.raises(EngineInputError):
        decide(make_req(objections=[("vibes", 1)]), cfg)
