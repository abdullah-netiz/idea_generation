"""Property tests: determinism and invariants of decide() over random valid inputs."""

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st
from src.engine.config import EngineConfig, check_weights
from src.engine.decide import decide
from src.engine.errors import EngineInputError

DIMS = ("demand_pain", "competition", "differentiation", "feasibility", "risk", "learning")

score = st.one_of(
    st.floats(min_value=0, max_value=5, allow_nan=False).map(lambda x: round(x, 2)),
    st.sampled_from([0.0, 1.49, 1.5, 2.5, 3.0, 3.5, 5.0]),
)
scores = st.fixed_dictionaries({d: score for d in DIMS})
maybe_abstain = st.fixed_dictionaries(
    {d: st.one_of(st.none(), score) if d in ("learning", "risk") else score for d in DIMS}
)
confs = st.fixed_dictionaries(
    {d: st.floats(min_value=0, max_value=1).map(lambda x: round(x, 3)) for d in DIMS}
)


@given(
    scores=maybe_abstain,
    confs=confs,
    goal=st.sampled_from(["startup", "portfolio", "course_project"]),
    n_sources=st.integers(min_value=0, max_value=8),
    n_platforms=st.integers(min_value=0, max_value=3),
    est=st.one_of(st.none(), st.integers(min_value=10, max_value=400)),
    dup=st.sampled_from([None, "Notion"]),
    blocker=st.sampled_from([None, None, None, "medical data"]),
    objections=st.lists(st.tuples(st.sampled_from(DIMS), st.integers(1, 3)), max_size=2),
)
@settings(max_examples=60, deadline=None)
def test_decide_is_deterministic(
    cfg, make_req, scores, confs, goal, n_sources, n_platforms, est, dup, blocker, objections
):
    req = make_req(
        scores,
        confidence=confs,
        goal=goal,
        n_sources=n_sources,
        n_platforms=n_platforms,
        estimated_hours=est,
        duplicate_of=dup,
        risk_blocker=blocker,
        objections=objections,
    )
    a = decide(req, cfg).model_dump_json()
    b = decide(req.model_copy(deep=True), cfg).model_dump_json()
    assert a == b


@given(scores=scores, confs=confs, goal=st.sampled_from(["startup", "portfolio", "course_project"]))
@settings(max_examples=60, deadline=None)
def test_verdict_invariants(cfg, make_req, scores, confs, goal):
    v = decide(make_req(scores, confidence=confs, goal=goal), cfg)
    assert 0 <= v.confidence <= 1
    assert abs(sum(v.weights.values()) - 100) < 1e-4
    if v.score is not None:
        assert 0 <= v.score <= 100
        assert v.weakest_dimension is not None
    if v.verdict == "GO":
        assert v.score is not None and v.score >= cfg.t_go - 1e-6
        assert all(s.score >= cfg.floor for s in v.scores if s.dimension != "learning")
    if v.verdict in ("GO", "PIVOT", "NO-GO"):
        assert v.stability in ("STABLE", "BORDERLINE")
        assert v.sensitivity["runs"] == 14
        assert (v.stability == "STABLE") == (v.sensitivity["flipped"] == 0)
    if v.verdict != "GO" or v.stability == "BORDERLINE":
        assert len(v.what_would_make_go) <= 3
    else:
        assert v.what_would_make_go == []


@given(
    st.lists(st.integers(min_value=0, max_value=100), min_size=6, max_size=6).filter(
        lambda xs: sum(xs) > 0
    )
)
@settings(max_examples=60, deadline=None)
def test_weighted_score_matches_definition(cfg, make_req, xs):
    w = {d: x * 100.0 / sum(xs) for d, x in zip(DIMS, xs, strict=True)}
    s = {
        "demand_pain": 3.5,
        "competition": 2.0,
        "differentiation": 3.0,
        "feasibility": 4.0,
        "risk": 3.5,
        "learning": 4.5,
    }
    v = decide(make_req(s, weights_override=w), cfg)
    assert v.score == pytest.approx(sum(w[d] * s[d] for d in DIMS) / 5, abs=0.006)


# --- weights_override validation -----------------------------------------------------------
GOOD = {
    "demand_pain": 20,
    "competition": 20,
    "differentiation": 20,
    "feasibility": 20,
    "risk": 10,
    "learning": 10,
}


def test_valid_override_is_used(cfg, make_req):
    v = decide(make_req(weights_override=GOOD), cfg)
    assert v.weights == {k: float(x) for k, x in GOOD.items()}
    assert v.versions["profile_weights"] == "override@w1"


@pytest.mark.parametrize(
    "bad",
    [
        {**GOOD, "learning": 9},  # sums to 99
        {k: v for k, v in GOOD.items() if k != "risk"},  # missing key
        {**GOOD, "vibes": 0},  # unknown key
        {**GOOD, "risk": -10, "learning": 30},  # negative
        {**GOOD, "risk": float("nan")},
    ],
)
def test_invalid_override_rejected(cfg, make_req, bad):
    with pytest.raises(EngineInputError):
        decide(make_req(weights_override=bad), cfg)


def test_override_sum_tolerance():
    ok = {**GOOD, "learning": 10 + 5e-7}
    assert check_weights(ok)
    with pytest.raises(EngineInputError):
        check_weights({**GOOD, "learning": 10 + 5e-6})


def test_config_presets_valid(live_cfg):
    for goal in ("startup", "portfolio", "course_project"):
        assert sum(live_cfg.presets[goal].values()) == pytest.approx(100)
    thr = live_cfg.thresholds()
    assert set(thr) == {"T_go", "T_no", "floor"}
    assert 0 <= thr["T_no"] <= thr["T_go"] <= 100
    assert 0 <= thr["floor"] <= 5
    assert live_cfg.max_suggestions == 3
    assert live_cfg.scope_reductions == (0.9, 0.8, 0.7, 0.6, 0.5)
    assert EngineConfig.from_dict(live_cfg.to_dict()) == live_cfg


def test_live_config_determinism(live_cfg, make_req):
    req = make_req()
    a = decide(req, live_cfg).model_dump_json()
    b = decide(req.model_copy(deep=True), live_cfg).model_dump_json()
    assert a == b


def test_bad_config_rejected(cfg):
    d = cfg.to_dict()
    d["presets"]["portfolio"]["learning"] = 0
    with pytest.raises(EngineInputError):
        EngineConfig.from_dict(d)
