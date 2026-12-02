"""Gap detection: complaints that no launched product in the niche answers.

A complaint chunk is a gap candidate when its maximum cosine similarity to the niche's body
chunks of launched products (stage != 'idea') is below 0.6. Near-duplicate candidates
(cosine > 0.85) are merged into one gap carrying all their evidence ids.

strength = n_distinct_cards * (1 + recency_bonus), recency_bonus = share of the gap's evidence
published within the last 180 days (0..1).
"""

from __future__ import annotations

import hashlib
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import date

import numpy as np

GAP_MAX_SIMILARITY = 0.6
DUPLICATE_SIMILARITY = 0.85
RECENT_DAYS = 180
MAX_GAP_TEXT = 400


@dataclass(frozen=True)
class ComplaintChunk:
    chunk_id: str
    card_id: str
    text: str
    published_at: date | None
    vector: np.ndarray


@dataclass(frozen=True)
class Gap:
    gap_id: str
    niche_id: str
    text: str
    evidence_ids: tuple[str, ...]
    strength: float


def normalise_rows(m: np.ndarray) -> np.ndarray:
    m = np.asarray(m, dtype=float)
    if m.ndim == 1:
        m = m.reshape(1, -1)
    norms = np.linalg.norm(m, axis=1, keepdims=True)
    norms[norms == 0] = 1.0
    return m / norms


def max_similarity(vectors: np.ndarray, products: np.ndarray) -> np.ndarray:
    """Per row of `vectors`: max cosine similarity to any row of `products` (0 if none)."""
    v = normalise_rows(vectors)
    if products is None or len(products) == 0:
        return np.zeros(v.shape[0])
    p = normalise_rows(products)
    return (v @ p.T).max(axis=1)


def gap_id(niche_id: str, evidence_ids: Sequence[str]) -> str:
    key = niche_id + "|" + "|".join(sorted(evidence_ids))
    return "gap_" + hashlib.sha1(key.encode("utf-8")).hexdigest()[:10]


def recency_bonus(dates: Sequence[date | None], today: date) -> float:
    if not dates:
        return 0.0
    recent = sum(1 for d in dates if d is not None and 0 <= (today - d).days <= RECENT_DAYS)
    return recent / len(dates)


def find_gaps(
    niche_id: str,
    complaints: Sequence[ComplaintChunk],
    product_vectors: np.ndarray,
    today: date,
    max_sim: float = GAP_MAX_SIMILARITY,
    dup_sim: float = DUPLICATE_SIMILARITY,
) -> list[Gap]:
    if not complaints:
        return []
    ordered = sorted(complaints, key=lambda c: c.chunk_id)
    vecs = normalise_rows(np.vstack([c.vector for c in ordered]))
    best = max_similarity(vecs, product_vectors)
    cand = [i for i in range(len(ordered)) if best[i] < max_sim]

    # greedy grouping: a candidate joins the first group whose representative is > dup_sim
    groups: list[list[int]] = []
    for i in cand:
        for g in groups:
            if float(vecs[g[0]] @ vecs[i]) > dup_sim:
                g.append(i)
                break
        else:
            groups.append([i])

    gaps: list[Gap] = []
    for g in groups:
        members = [ordered[i] for i in g]
        ids = tuple(sorted(m.chunk_id for m in members))
        n_cards = len({m.card_id for m in members})
        bonus = recency_bonus([m.published_at for m in members], today)
        text = members[0].text.strip()[:MAX_GAP_TEXT]
        gaps.append(Gap(gap_id(niche_id, ids), niche_id, text, ids,
                        round(n_cards * (1.0 + bonus), 4)))
    return sorted(gaps, key=lambda x: (-x.strength, x.gap_id))
