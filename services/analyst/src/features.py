"""Computed features for an idea (POST /features). Pure functions: the SQL layer only supplies
candidates with their cosine similarity to the idea embedding.

Feature names are the contract with the rubrics (rubrics/*.yaml `features:`):
    n_sources, n_platforms, complaint_count, trend_growth, n_direct_competitors,
    n_funded_competitors, max_competitor_funding_usd, niche_saturation, gap_count,
    unmet_feature_mentions, max_similarity_to_existing
"""

from __future__ import annotations

import re
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Any

import numpy as np

from .trends import saturation_value

FEATURE_NAMES: tuple[str, ...] = (
    "n_sources",
    "n_platforms",
    "complaint_count",
    "trend_growth",
    "n_direct_competitors",
    "n_funded_competitors",
    "max_competitor_funding_usd",
    "niche_saturation",
    "gap_count",
    "unmet_feature_mentions",
    "max_similarity_to_existing",
)

RELATED_SIM = 0.5  # related card (counts as a source when no evidence ids are given)
COMPLAINT_SIM = 0.55  # complaint about the idea's problem
DIRECT_COMPETITOR_SIM = 0.8  # existing product doing the same thing
GAP_SIM = 0.5
NICHE_VOTE_TOP = 20

# a complaint that asks for something that does not exist yet
WISH_RE = re.compile(
    r"\b(wish|would be (nice|great|cool)|feature request|please add|missing|lacks?|"
    r"no way to|there is no|there's no|doesn'?t support|does not support|can'?t|cannot|"
    r"i want|we need|i need|looking for|alternative to)\b",
    re.IGNORECASE,
)


@dataclass(frozen=True)
class CardCandidate:
    card_id: str
    name: str
    url: str
    source: str
    stage: str
    funding_usd: int | None
    niche_id: str | None
    similarity: float


@dataclass(frozen=True)
class ComplaintCandidate:
    chunk_id: str
    card_id: str
    text: str
    similarity: float


@dataclass(frozen=True)
class NicheTrend:
    niche_id: str
    trend_slope: float | None
    status: str | None


@dataclass(frozen=True)
class GapCandidate:
    gap_id: str
    niche_id: str
    similarity: float


def cosine_similarities(q: np.ndarray, m: np.ndarray) -> np.ndarray:
    """Cosine similarity of vector q to every row of m."""
    q = np.asarray(q, dtype=float).ravel()
    m = np.asarray(m, dtype=float)
    if m.size == 0:
        return np.zeros(0)
    qn = np.linalg.norm(q) or 1.0
    mn = np.linalg.norm(m, axis=1)
    mn[mn == 0] = 1.0
    return (m @ q) / (mn * qn)


def best_niche(cards: Sequence[CardCandidate], top: int = NICHE_VOTE_TOP) -> str | None:
    """Niche with the largest similarity mass among the top related cards (ties: id order)."""
    votes: dict[str, float] = {}
    ranked = sorted(cards, key=lambda c: (-c.similarity, c.card_id))[:top]
    for c in ranked:
        if c.niche_id and c.similarity > RELATED_SIM:
            votes[c.niche_id] = votes.get(c.niche_id, 0.0) + c.similarity
    if not votes:
        return None
    return min(votes, key=lambda n: (-votes[n], n))


def is_unmet_feature(text: str) -> bool:
    return bool(WISH_RE.search(text or ""))


def compute_features(
    cards: Sequence[CardCandidate],
    complaints: Sequence[ComplaintCandidate],
    niche_trends: Mapping[str, NicheTrend],
    gaps: Sequence[GapCandidate],
    *,
    niche: str | None = None,
    source_counts: tuple[int, int] | None = None,
) -> dict[str, Any]:
    """Return {"features": {...}, "most_similar_card": {...} | None, "niche": id | None}."""
    ranked = sorted(cards, key=lambda c: (-c.similarity, c.card_id))
    related = [c for c in ranked if c.similarity > RELATED_SIM]

    if source_counts is not None:
        n_sources, n_platforms = source_counts
    else:
        n_sources = len({c.card_id for c in related})
        n_platforms = len({c.source for c in related})

    direct = [c for c in ranked if c.similarity > DIRECT_COMPETITOR_SIM and c.stage != "idea"]
    funded = [c for c in direct if (c.funding_usd or 0) > 0]
    max_funding = max(((c.funding_usd or 0) for c in direct), default=0)

    relevant = [c for c in complaints if c.similarity > COMPLAINT_SIM]
    unmet = [c for c in relevant if is_unmet_feature(c.text)]

    matched = niche or best_niche(ranked)
    trend = niche_trends.get(matched) if matched else None
    gap_count = sum(1 for g in gaps if g.niche_id == matched and g.similarity > GAP_SIM)

    top = ranked[0] if ranked else None
    features = {
        "n_sources": float(n_sources),
        "n_platforms": float(n_platforms),
        "complaint_count": float(len(relevant)),
        "trend_growth": float(trend.trend_slope or 0.0) if trend else 0.0,
        "n_direct_competitors": float(len(direct)),
        "n_funded_competitors": float(len(funded)),
        "max_competitor_funding_usd": float(max_funding),
        "niche_saturation": saturation_value(trend.status if trend else None),
        "gap_count": float(gap_count),
        "unmet_feature_mentions": float(len(unmet)),
        "max_similarity_to_existing": round(float(top.similarity), 4) if top else 0.0,
    }
    most_similar = (
        {
            "card_id": top.card_id,
            "name": top.name,
            "url": top.url,
            "similarity": round(float(top.similarity), 4),
        }
        if top
        else None
    )
    return {"features": features, "most_similar_card": most_similar, "niche": matched}
