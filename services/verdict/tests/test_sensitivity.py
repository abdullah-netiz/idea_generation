"""Sensitivity: 14 runs; shifted weight sets always sum to 100."""

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st
from src.engine.decide import sensitivity_report
from src.engine.inputs import inputs_from_request
from src.engine.sensitivity import (
    least_confident,
    run_sensitivity,
    shift_weight,
    variants,
    weight_variants,
)

DIMS = ("demand_pain", "competition", "differentiation", "feasibility", "risk", "learning")

raw_weights = st.lists(st.integers(min_value=0, max_value=100), min_size=6, max_size=6).filter(
    lambda xs: sum(xs) > 0
)


def _to_weights(xs: list[int]) -> dict[str, float]:
    total = sum(xs)
    return {d: x * 100.0 / total for d, x in zip(DIMS, xs, strict=True)}


@given(raw_weights)
@settings(max_examples=300, deadline=None)
def test_shifted_weights_always_sum_to_100(cfg, xs):
    w = _to_weights(xs)
    vs = weight_variants(w, cfg)
    assert len(vs) == 12
    for _, shifted in vs:
        assert set(shifted) == set(DIMS)
        assert sum(shifted.values()) == pytest.approx(100.0, abs=1e-6)
        assert all(v >= -1e-9 for v in shifted.values())


@given(raw_weights, st.sampled_from(DIMS), st.sampled_from([0.8, 1.2]))
@settings(max_examples=200, deadline=None)
def test_shift_changes_target_and_keeps_proportions(xs, dim, factor):
    w = _to_weights(xs)
    s = shift_weight(w, dim, factor)
    rest = 100.0 - w[dim]
    expected = min(w[dim] * factor, 100.0) if rest > 0 else w[dim]
    assert s[dim] == pytest.approx(expected, abs=1e-9)
    others = [d for d in DIMS if d != dim and w[d] > 0]
    if len(others) >= 2:
        a, b = others[0], others[1]
        if s[b] > 1e-6:
            assert s[a] / s[b] == pytest.approx(w[a] / w[b])


def test_single_weight_100_cannot_grow(cfg):
    w = {d: 0.0 for d in DIMS}
    w["feasibility"] = 100.0
    up = shift_weight(w, "feasibility", 1.2)
    down = shift_weight(w, "feasibility", 0.8)
    assert up == w
    assert down == w  # nothing to share the difference with


def test_always_14_runs(cfg, make_req):
    r = sensitivity_report(make_req(), cfg)
    assert r.runs == 14
    assert len(r.details) == 14
    assert r.flipped == len(r.flips)
    assert r.stability == "BORDERLINE"


@given(
    st.lists(
        st.floats(min_value=0, max_value=5, allow_nan=False).map(lambda x: round(x, 2)),
        min_size=6,
        max_size=6,
    ),
    st.lists(
        st.floats(min_value=0.05, max_value=1.0).map(lambda x: round(x, 3)), min_size=6, max_size=6
    ),
)
@settings(max_examples=60, deadline=None)
def test_always_14_runs_property(cfg, make_req, scores, confs):
    req = make_req(
        dict(zip(DIMS, scores, strict=True)), confidence=dict(zip(DIMS, confs, strict=True))
    )
    r = sensitivity_report(req, cfg)
    assert r.runs == 14
    assert 0 <= r.flipped <= 14


def test_least_confident_with_ties_uses_dimension_order(cfg, make_req):
    inp = inputs_from_request(make_req(), cfg)
    assert least_confident(inp, cfg) == "demand_pain"
    conf = {d: 0.8 for d in DIMS}
    conf["risk"] = 0.3
    inp = inputs_from_request(make_req(confidence=conf), cfg)
    assert least_confident(inp, cfg) == "risk"


def test_least_confident_counts_challenge(cfg, make_req):
    inp = inputs_from_request(make_req(objections=[("learning", 1)]), cfg)
    assert least_confident(inp, cfg) == "learning"


def test_score_runs_clamp_to_0_5(cfg, make_req, worked):
    conf = {d: 0.9 for d in DIMS}
    conf["learning"] = 0.4  # learning 4.5 is least confident
    inp = inputs_from_request(make_req(worked, confidence=conf), cfg)
    descs = [d for d, _ in variants(inp, cfg)]
    assert "learning score +1 (4.5→5.0)" in descs
    assert "learning score −1 (4.5→3.5)" in descs
    shifted = [v for d, v in variants(inp, cfg) if d.startswith("learning score +")][0]
    assert shifted.dims["learning"].score == 5.0


def test_stable_when_far_from_thresholds(cfg, make_req):
    inp = inputs_from_request(make_req({d: 5.0 for d in DIMS}), cfg)
    r = run_sensitivity(inp, cfg)
    assert r.runs == 14
    assert r.flipped == 0
    assert r.stability == "STABLE"
