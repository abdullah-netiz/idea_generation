"""Retrieval metrics over ranked card ids (binary relevance). Pure functions, no dependencies."""

import math
from collections.abc import Iterable, Mapping, Sequence

METRIC_NAMES = ("recall@5", "recall@10", "mrr", "ndcg@10")


def card_ranking(evidence_or_card_ids: Iterable[str]) -> list[str]:
    """'card_x#c0', 'card_x#c2', 'card_y#c0' -> ['card_x', 'card_y'] (first occurrence wins)."""
    seen: dict[str, None] = {}
    for i in evidence_or_card_ids:
        seen.setdefault(i.split("#", 1)[0], None)
    return list(seen)


def recall_at_k(ranked: Sequence[str], relevant: Iterable[str], k: int) -> float:
    rel = set(relevant)
    if not rel:
        raise ValueError("recall is undefined without relevant items")
    return len(set(ranked[:k]) & rel) / len(rel)


def reciprocal_rank(ranked: Sequence[str], relevant: Iterable[str]) -> float:
    rel = set(relevant)
    for i, doc in enumerate(ranked, start=1):
        if doc in rel:
            return 1.0 / i
    return 0.0


def ndcg_at_k(ranked: Sequence[str], relevant: Iterable[str], k: int) -> float:
    rel = set(relevant)
    if not rel:
        raise ValueError("nDCG is undefined without relevant items")
    dcg = sum(1.0 / math.log2(i + 2) for i, doc in enumerate(ranked[:k]) if doc in rel)
    ideal = sum(1.0 / math.log2(i + 2) for i in range(min(len(rel), k)))
    return dcg / ideal


def query_metrics(ranked: Sequence[str], relevant: Iterable[str]) -> dict[str, float]:
    rel = list(relevant)
    return {
        "recall@5": recall_at_k(ranked, rel, 5),
        "recall@10": recall_at_k(ranked, rel, 10),
        "mrr": reciprocal_rank(ranked, rel),
        "ndcg@10": ndcg_at_k(ranked, rel, 10),
    }


def evaluate(
    rankings: Mapping[str, Sequence[str]], judgements: Mapping[str, Iterable[str]]
) -> dict[str, float]:
    """Mean of each metric over queries that have at least one relevant id (others skipped)."""
    per_query = [
        query_metrics(rankings.get(qid, []), list(rel))
        for qid, rel in judgements.items()
        if list(rel)
    ]
    out: dict[str, float] = {"n_queries": float(len(per_query))}
    for name in METRIC_NAMES:
        values = [m[name] for m in per_query]
        out[name] = round(sum(values) / len(values), 4) if values else 0.0
    return out
