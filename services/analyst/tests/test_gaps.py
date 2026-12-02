"""Gap detection on synthetic vectors."""

from datetime import date, timedelta

import numpy as np
import pytest

from src.gaps import ComplaintChunk, find_gaps, gap_id, max_similarity, recency_bonus

D = 8
TODAY = date(2026, 12, 1)


def e(i: int) -> np.ndarray:
    v = np.zeros(D)
    v[i] = 1.0
    return v


PRODUCTS = np.vstack([e(0), e(0) + 0.1 * e(1)])


def complaints() -> list[ComplaintChunk]:
    recent = TODAY - timedelta(days=10)
    old = TODAY - timedelta(days=400)
    return [
        ComplaintChunk("card_a#c1", "card_a", "no tool syncs my lab notes", recent, e(2)),
        ComplaintChunk("card_b#c1", "card_b", "wish lab notes synced", recent,
                       e(2) + 0.05 * e(3)),
        ComplaintChunk("card_a#c2", "card_a", "the planner is slow", recent, e(0) + 0.2 * e(2)),
        ComplaintChunk("card_c#c1", "card_c", "no grading helper exists", old, e(4)),
    ]


def test_max_similarity():
    sims = max_similarity(np.vstack([e(0), e(2)]), PRODUCTS)
    assert sims == pytest.approx([1.0, 0.0])
    assert max_similarity(np.vstack([e(0)]), np.zeros((0, D))) == pytest.approx([0.0])


def test_find_gaps_groups_near_duplicates():
    gaps = find_gaps("niche_x", complaints(), PRODUCTS, TODAY)
    assert len(gaps) == 2
    g1, g2 = gaps
    # answered complaint (similar to a launched product) is not a gap
    assert all("card_a#c2" not in g.evidence_ids for g in gaps)
    assert g1.evidence_ids == ("card_a#c1", "card_b#c1")
    assert g1.strength == pytest.approx(2 * (1 + 1.0))  # 2 cards, all recent
    assert g1.text == "no tool syncs my lab notes"
    assert g2.evidence_ids == ("card_c#c1",)
    assert g2.strength == pytest.approx(1.0)  # 1 card, nothing recent
    for g in gaps:
        assert g.gap_id.startswith("gap_") and len(g.gap_id) == 14
        assert g.niche_id == "niche_x"


def test_find_gaps_is_order_independent():
    a = find_gaps("niche_x", complaints(), PRODUCTS, TODAY)
    b = find_gaps("niche_x", complaints()[::-1], PRODUCTS, TODAY)
    assert a == b


def test_no_products_means_every_complaint_is_a_candidate():
    gaps = find_gaps("niche_x", complaints(), np.zeros((0, D)), TODAY)
    ids = sorted(i for g in gaps for i in g.evidence_ids)
    assert ids == ["card_a#c1", "card_a#c2", "card_b#c1", "card_c#c1"]


def test_same_card_counts_once():
    recent = TODAY - timedelta(days=1)
    cs = [ComplaintChunk(f"card_a#c{i}", "card_a", "same", recent, e(5)) for i in range(3)]
    (g,) = find_gaps("n", cs, PRODUCTS, TODAY)
    assert len(g.evidence_ids) == 3
    assert g.strength == pytest.approx(1 * 2.0)


def test_empty():
    assert find_gaps("n", [], PRODUCTS, TODAY) == []


def test_gap_id_is_stable():
    assert gap_id("n", ["b", "a"]) == gap_id("n", ["a", "b"])
    assert gap_id("n", ["a"]) != gap_id("m", ["a"])


def test_recency_bonus():
    assert recency_bonus([TODAY, None, TODAY - timedelta(days=500)], TODAY) == pytest.approx(1 / 3)
    assert recency_bonus([], TODAY) == 0.0
