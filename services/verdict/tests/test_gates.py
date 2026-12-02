"""Every gate pass/fail, in decision order."""

import pytest

from src.engine.decide import decide


# --- evidence gate -------------------------------------------------------------------------
def test_evidence_gate_passes_at_minimum(cfg, make_req):
    v = decide(make_req(n_sources=3, n_platforms=2), cfg)
    assert v.gates.evidence == "pass"
    assert v.verdict == "GO"


def test_evidence_gate_two_sources_is_insufficient(cfg, make_req):
    v = decide(make_req(n_sources=2, n_platforms=2), cfg)
    assert v.verdict == "INSUFFICIENT_EVIDENCE"
    assert v.score is None
    assert v.stability is None
    assert v.weakest_dimension is None
    assert v.gates.evidence == "fail"
    assert (v.gates.feasibility, v.gates.risk, v.gates.duplicate) == ("skipped",) * 3
    assert len(v.reasons) == 1
    assert "sources" in v.reasons[0] and "have 2" in v.reasons[0]
    assert "platform" not in v.reasons[0]


def test_evidence_gate_one_platform_is_insufficient(cfg, make_req):
    v = decide(make_req(n_sources=5, n_platforms=1), cfg)
    assert v.verdict == "INSUFFICIENT_EVIDENCE"
    assert len(v.reasons) == 1
    assert "platforms" in v.reasons[0] and "have 1" in v.reasons[0]


def test_evidence_gate_lists_everything_missing(cfg, make_req):
    v = decide(make_req(n_sources=0, n_platforms=0), cfg)
    assert v.verdict == "INSUFFICIENT_EVIDENCE"
    assert len(v.reasons) == 2
    assert "3 more sources" in v.reasons[0]
    assert "2 more platforms" in v.reasons[1]
    # the what-if names the evidence needed
    assert len(v.what_would_make_go) == 1
    assert v.what_would_make_go[0].change.startswith("collect 3 more independent sources")
    assert v.what_would_make_go[0].delta is None


# --- feasibility gate ----------------------------------------------------------------------
def test_feasibility_gate_passes_when_hours_equal(cfg, make_req):
    v = decide(make_req(estimated_hours=240), cfg)
    assert v.gates.feasibility == "pass"
    assert v.verdict == "GO"


def test_feasibility_gate_fails(cfg, make_req):
    v = decide(make_req(estimated_hours=241), cfg)
    assert v.verdict == "NO-GO"
    assert v.score is None
    assert v.gates.evidence == "pass"
    assert v.gates.feasibility == "fail"
    assert (v.gates.risk, v.gates.duplicate) == ("skipped", "skipped")
    assert any("needs 241 h, has 240 h" in r for r in v.reasons)


def test_feasibility_gate_uses_team_hours(cfg, make_req):
    v = decide(make_req(estimated_hours=400, team_size=2), cfg)  # 10 x 24 x 2 = 480 h
    assert v.gates.feasibility == "pass"


def test_feasibility_missing_hours_is_insufficient(cfg, make_req):
    v = decide(make_req(estimated_hours=None), cfg)
    assert v.verdict == "INSUFFICIENT_EVIDENCE"
    assert v.gates.evidence == "pass"
    assert v.gates.feasibility == "skipped"
    assert any("estimated_hours" in r for r in v.reasons)


# --- risk gate -----------------------------------------------------------------------------
def test_risk_gate_fails_naming_blocker(cfg, make_req):
    v = decide(make_req(risk_blocker="stores medical records (regulated data)"), cfg)
    assert v.verdict == "NO-GO"
    assert v.gates.risk == "fail"
    assert v.gates.duplicate == "skipped"
    assert any("stores medical records" in r for r in v.reasons)
    assert any(c.change.startswith("resolve risk blocker") for c in v.what_would_make_go)


def test_risk_gate_passes_without_blocker(cfg, make_req):
    assert decide(make_req(), cfg).gates.risk == "pass"


# --- duplicate gate ------------------------------------------------------------------------
def test_duplicate_with_differentiation_3_passes(cfg, make_req, worked):
    v = decide(make_req({**worked, "differentiation": 3.0}, duplicate_of="Notion"), cfg)
    assert v.gates.duplicate == "pass"
    assert v.verdict == "GO"


def test_duplicate_with_differentiation_2_5_fails(cfg, make_req, worked):
    v = decide(make_req({**worked, "differentiation": 2.5}, duplicate_of="Notion"), cfg)
    assert v.verdict == "NO-GO"
    assert v.gates.duplicate == "fail"
    assert any("Notion" in r for r in v.reasons)
    # raising differentiation to 3.0 clears the gate
    assert any(c.dimension == "differentiation" for c in v.what_would_make_go)


def test_no_duplicate_passes_with_low_differentiation(cfg, make_req, worked):
    v = decide(make_req({**worked, "differentiation": 2.5}), cfg)
    assert v.gates.duplicate == "pass"


# --- abstentions ---------------------------------------------------------------------------
@pytest.mark.parametrize(
    "dim", ["demand_pain", "competition", "differentiation", "feasibility", "risk"]
)
def test_abstained_first_five_is_insufficient(cfg, make_req, worked, dim):
    v = decide(make_req({**worked, dim: None}), cfg)
    assert v.verdict == "INSUFFICIENT_EVIDENCE"
    assert v.score is None
    assert all(g == "pass" for g in (v.gates.evidence, v.gates.feasibility, v.gates.risk,
                                    v.gates.duplicate))
    assert any(dim in r for r in v.reasons)


def test_missing_dimension_is_insufficient(cfg, make_req):
    v = decide(make_req(omit=("demand_pain",)), cfg)
    assert v.verdict == "INSUFFICIENT_EVIDENCE"
    assert any("demand_pain" in r for r in v.reasons)


def test_learning_abstained_renormalises(cfg, make_req, worked):
    v = decide(make_req({**worked, "learning": None}), cfg)
    # 15/15/15/25/10 scaled to 100 -> 18.75/18.75/18.75/31.25/12.5
    assert v.weights["learning"] == 0
    assert v.weights["feasibility"] == pytest.approx(31.25)
    assert sum(v.weights.values()) == pytest.approx(100.0)
    assert v.score == pytest.approx(65.625, abs=0.01)
    assert v.verdict == "PIVOT"
    assert any("renormalised" in r for r in v.reasons)
