import json
import math
from pathlib import Path

import pytest
from metrics import (
    card_ranking,
    evaluate,
    ndcg_at_k,
    query_metrics,
    recall_at_k,
    reciprocal_rank,
)

HERE = Path(__file__).resolve().parent


def test_card_ranking_dedupes_chunks_in_order():
    assert card_ranking(["card_a#c1", "card_b#c0", "card_a#c0", "card_c"]) == [
        "card_a",
        "card_b",
        "card_c",
    ]


def test_recall():
    ranked = ["a", "x", "b", "y", "z", "c"]
    assert recall_at_k(ranked, ["a", "b", "c"], 5) == pytest.approx(2 / 3)
    assert recall_at_k(ranked, ["a", "b", "c"], 10) == 1.0
    assert recall_at_k([], ["a"], 5) == 0.0
    with pytest.raises(ValueError):
        recall_at_k(ranked, [], 5)


def test_reciprocal_rank():
    assert reciprocal_rank(["x", "a"], ["a"]) == 0.5
    assert reciprocal_rank(["a"], ["a"]) == 1.0
    assert reciprocal_rank(["x", "y"], ["a"]) == 0.0


def test_ndcg():
    assert ndcg_at_k(["a", "b"], ["a", "b"], 10) == pytest.approx(1.0)
    # one relevant at rank 2 out of one relevant: 1/log2(3)
    assert ndcg_at_k(["x", "a"], ["a"], 10) == pytest.approx(1 / math.log2(3))
    # two relevant, only one retrieved at rank 1
    expected = 1.0 / (1.0 + 1 / math.log2(3))
    assert ndcg_at_k(["a", "x"], ["a", "b"], 10) == pytest.approx(expected)
    assert ndcg_at_k(["x"] * 10 + ["a"], ["a"], 10) == 0.0


def test_query_metrics_keys():
    m = query_metrics(["a"], ["a"])
    assert m == {"recall@5": 1.0, "recall@10": 1.0, "mrr": 1.0, "ndcg@10": 1.0}


def test_evaluate_means_and_skips_unjudged():
    rankings = {"q1": ["a", "b"], "q2": ["x", "c"], "q3": ["z"]}
    judgements = {"q1": ["a"], "q2": ["c"], "q3": []}
    out = evaluate(rankings, judgements)
    assert out["n_queries"] == 2
    assert out["recall@5"] == 1.0
    assert out["mrr"] == pytest.approx(0.75)


def test_fixture_files_are_consistent():
    cards = [
        json.loads(line)
        for line in (HERE / "fixture_cards.jsonl").open(encoding="utf-8")
        if line.strip()
    ]
    queries = [
        json.loads(line) for line in (HERE / "queries.jsonl").open(encoding="utf-8") if line.strip()
    ]
    ids = {c["id"] for c in cards}
    assert len(ids) == len(cards) >= 60
    assert len({c["url"] for c in cards}) == len(cards)
    assert len(queries) >= 10
    assert len({q["id"] for q in queries}) == len(queries)
    for q in queries:
        assert q["relevant_card_ids"], q["id"]
        assert set(q["relevant_card_ids"]) <= ids, q["id"]
        assert isinstance(q.get("relevant_card_ids_live", []), list)
