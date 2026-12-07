"""Features on a 30-card in-memory fixture with known answers (no DB)."""

import numpy as np
import pytest
from src.features import (
    FEATURE_NAMES,
    best_niche,
    compute_features,
    cosine_similarities,
    is_unmet_feature,
)


def test_cosine_similarities():
    q = np.array([1.0, 0.0])
    m = np.array([[2.0, 0.0], [0.0, 3.0], [-1.0, 0.0], [1.0, 1.0]])
    assert cosine_similarities(q, m) == pytest.approx([1.0, 0.0, -1.0, 1 / np.sqrt(2)])
    assert cosine_similarities(q, np.zeros((0, 2))).size == 0


def test_fixture_similarities_are_exact(kb_fixture):
    assert len(kb_fixture.cards) == 30
    sims = {c.card_id: c.similarity for c in kb_fixture.cards}
    assert sims["card_01"] == pytest.approx(0.95)
    assert sims["card_30"] == pytest.approx(-0.46)


def test_features_known_answers(kb_fixture):
    r = compute_features(
        kb_fixture.cards, kb_fixture.complaints, kb_fixture.trends, kb_fixture.gaps
    )
    f = r["features"]
    assert tuple(f) == FEATURE_NAMES
    assert all(isinstance(v, float) for v in f.values())
    assert r["niche"] == "niche_n1"
    assert f["n_sources"] == 10  # cards with similarity > 0.5
    assert f["n_platforms"] == 5  # producthunt, github, yc, hackernews, reddit
    assert f["n_direct_competitors"] == 4  # > 0.8 and stage != idea: 01, 02, 03, 05
    assert f["n_funded_competitors"] == 2  # 01 and 03
    assert f["max_competitor_funding_usd"] == 10_000_000
    assert f["complaint_count"] == 4  # > 0.55
    assert f["unmet_feature_mentions"] == 2  # "I wish ..." and "There's no way to ..."
    assert f["trend_growth"] == pytest.approx(0.25)
    assert f["niche_saturation"] == 0.0  # rising
    assert f["gap_count"] == 1  # gap_a (0.7) in niche_n1; gap_b too far; gap_c other niche
    assert f["max_similarity_to_existing"] == pytest.approx(0.95)
    assert r["most_similar_card"] == {
        "card_id": "card_01",
        "name": "TaskPilot",
        "url": "https://example.com/card_01",
        "similarity": pytest.approx(0.95),
    }


def test_features_with_explicit_niche_and_source_counts(kb_fixture):
    r = compute_features(
        kb_fixture.cards,
        kb_fixture.complaints,
        kb_fixture.trends,
        kb_fixture.gaps,
        niche="niche_n2",
        source_counts=(3, 2),
    )
    f = r["features"]
    assert (f["n_sources"], f["n_platforms"]) == (3, 2)
    assert f["trend_growth"] == pytest.approx(-0.2)
    assert f["niche_saturation"] == 1.0
    assert f["gap_count"] == 1  # gap_c


def test_features_empty_kb():
    r = compute_features([], [], {}, [])
    assert r["most_similar_card"] is None
    assert r["niche"] is None
    assert all(r["features"][k] == 0 for k in FEATURE_NAMES if k != "niche_saturation")
    assert r["features"]["niche_saturation"] == 0.5


def test_best_niche_vote(kb_fixture):
    assert best_niche(kb_fixture.cards) == "niche_n1"
    assert best_niche([c for c in kb_fixture.cards if c.niche_id != "niche_n1"]) == "niche_n2"


def test_order_does_not_matter(kb_fixture):
    a = compute_features(
        kb_fixture.cards, kb_fixture.complaints, kb_fixture.trends, kb_fixture.gaps
    )
    b = compute_features(
        kb_fixture.cards[::-1],
        kb_fixture.complaints[::-1],
        kb_fixture.trends,
        kb_fixture.gaps[::-1],
    )
    assert a == b


@pytest.mark.parametrize(
    "text,expected",
    [
        ("I wish it had offline mode", True),
        ("There's no way to export", True),
        ("Feature request: calendar sync", True),
        ("It doesn't support Linux", True),
        ("This app is so slow", False),
        ("Pricing is too high", False),
    ],
)
def test_unmet_feature_detection(text, expected):
    assert is_unmet_feature(text) is expected
