"""What-if: search for the smallest change to GO, and explicit WhatIfRequest changes."""

import pytest

from contracts import WhatIfRequest
from src.engine.decide import apply_whatif_request, decide, decide_whatif
from src.engine.errors import EngineInputError
from src.engine.inputs import inputs_from_request
from src.engine.whatif import raise_targets, search

DIMS = ("demand_pain", "competition", "differentiation", "feasibility", "risk", "learning")


def test_raise_targets():
    assert raise_targets(2.0, 0.5) == [2.5, 3.0, 3.5, 4.0, 4.5, 5.0]
    assert raise_targets(4.8, 0.5) == [5.0]
    assert raise_targets(4.5, 0.5) == [5.0]
    assert raise_targets(5.0, 0.5) == []
    assert raise_targets(3.45, 0.5) == [3.95, 4.45, 4.95, 5.0]


def test_suggestions_only_for_non_go_or_borderline(cfg, make_req):
    stable_go = decide(make_req({d: 5.0 for d in DIMS}), cfg)
    assert stable_go.verdict == "GO" and stable_go.stability == "STABLE"
    assert stable_go.what_would_make_go == []


def test_suggestions_are_ranked_stable_first_then_by_size(cfg, make_req):
    sugg = search(inputs_from_request(make_req(), cfg), cfg)
    ranks = [s.rank() for s in sugg]
    assert ranks == sorted(ranks)
    assert all(s.new_verdict == "GO" for s in sugg)  # dimension raises only keep GO results


def test_pivot_gets_raises_to_go(cfg, make_req, worked):
    v = decide(make_req({**worked, "differentiation": 2.5}), cfg)  # 69.0 PIVOT
    assert v.verdict == "PIVOT"
    assert v.what_would_make_go
    first = v.what_would_make_go[0]
    assert first.new_verdict == "GO"
    assert first.delta is not None and first.delta > 0
    assert first.new_score is not None and first.new_score >= 70.0


def test_hopeless_no_go_has_no_single_change(cfg, make_req):
    v = decide(make_req({d: 2.0 for d in DIMS}), cfg)
    assert v.verdict == "NO-GO"
    assert v.score == 40.0
    assert v.what_would_make_go == []


def test_feasibility_gate_suggests_scope_cut_and_more_hours(cfg, make_req):
    v = decide(make_req(estimated_hours=300), cfg)  # 240 h available
    assert v.verdict == "NO-GO"
    changes = [c.change for c in v.what_would_make_go]
    scope = [c for c in v.what_would_make_go if c.change.startswith("reduce scope")]
    assert scope, changes
    assert "estimated_hours 300→240" in scope[0].change  # 0.9 -> 270 still too big
    assert scope[0].delta == -60
    assert scope[0].new_verdict == "GO"
    hours = [c for c in v.what_would_make_go if c.change.startswith("increase hours_per_week")]
    assert hours and "10→13" in hours[0].change  # ceil(300 / 24) = 13
    assert hours[0].new_verdict == "GO"


def test_feasibility_gate_without_possible_hours_increase(cfg, make_req):
    # needs 2000 h with 24 weeks -> 84 h/week > 80: no hours suggestion; 50% scope is 1000 h
    v = decide(make_req(estimated_hours=2000), cfg)
    assert v.verdict == "NO-GO"
    assert not any(c.change.startswith("increase hours") for c in v.what_would_make_go)
    assert not any(c.change.startswith("reduce scope") for c in v.what_would_make_go)


def test_evidence_suggestion_reports_resulting_verdict(cfg, make_req):
    v = decide(make_req(n_sources=1, n_platforms=2), cfg)
    assert v.verdict == "INSUFFICIENT_EVIDENCE"
    (s,) = v.what_would_make_go
    assert s.change == "collect 2 more independent sources (≥3 total)"
    assert s.new_verdict == "GO"  # the worked example with 3 sources scores 70.5


def test_explicit_score_change(cfg, make_req):
    v = decide_whatif(WhatIfRequest(base=make_req(), score_changes={"competition": 3.0}), cfg)
    assert v.verdict == "GO"
    assert v.score == 73.5
    assert v.stability == "STABLE"
    assert v.reasons[0] == "what-if: competition 2.0→3.0"


def test_whatif_without_changes_is_base_verdict_with_search(cfg, make_req):
    v = decide_whatif(WhatIfRequest(base=make_req()), cfg)
    assert v == decide(make_req(), cfg)
    assert v.what_would_make_go


def test_explicit_hours_and_profile_changes(cfg, make_req):
    base = make_req(estimated_hours=300)
    v = decide_whatif(WhatIfRequest(base=base, estimated_hours=200), cfg)
    assert v.gates.feasibility == "pass"
    v = decide_whatif(WhatIfRequest(base=base, profile_changes={"hours_per_week": 15}), cfg)
    assert v.gates.feasibility == "pass"  # 15 x 24 = 360 h
    assert "what-if: hours_per_week 10→15" in v.reasons


def test_explicit_change_unabstains_when_evidence_exists(cfg, make_req, worked):
    base = make_req({**worked, "risk": None})
    scores = [s.model_copy(update={"evidence_ids": ["card_00000004#c1"]})
              if s.dimension == "risk" else s for s in base.scores]
    base = base.model_copy(update={"scores": scores})
    req, notes = apply_whatif_request(WhatIfRequest(base=base, score_changes={"risk": 3.5}))
    risk = next(s for s in req.scores if s.dimension == "risk")
    assert risk.score == 3.5 and not risk.abstained
    assert notes == ["what-if: risk abstained→3.5"]
    assert decide(req, cfg).verdict == "GO"


def test_explicit_change_without_evidence_rejected(cfg, make_req, worked):
    with pytest.raises(EngineInputError):
        apply_whatif_request(
            WhatIfRequest(base=make_req({**worked, "risk": None}), score_changes={"risk": 3.5})
        )


@pytest.mark.parametrize(
    "kwargs",
    [
        {"score_changes": {"vibes": 3.0}},
        {"score_changes": {"competition": 6.0}},
        {"profile_changes": {"goal": 1}},
        {"profile_changes": {"hours_per_week": 100}},
        {"estimated_hours": -1},
    ],
)
def test_invalid_whatif_requests(cfg, make_req, kwargs):
    with pytest.raises(EngineInputError):
        decide_whatif(WhatIfRequest(base=make_req(), **kwargs), cfg)


def test_missing_dimension_change_rejected(cfg, make_req):
    with pytest.raises(EngineInputError):
        decide_whatif(WhatIfRequest(base=make_req(omit=("risk",)),
                                    score_changes={"risk": 3.0}), cfg)
