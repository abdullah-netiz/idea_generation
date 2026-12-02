"""Duplicate detection.

1. Exact: same canonical URL -> same card id (handled by the id itself).
2. Near-duplicate by name: rapidfuzz token_set_ratio(name + summary) > 90, compared only inside
   the bucket of cards whose normalised name starts with the same 4 characters. Only 'body'
   cards (launch/product/repo) take part: complaint cards share generic titles and are never
   merged by name.
3. Embedding: cosine similarity of the first chunk > 0.95 (`is_embedding_duplicate`).

A duplicate is not stored as a new card; it becomes a card_sources row of the card it matches.
"""

import re
from collections.abc import Iterable, Sequence
from dataclasses import dataclass

import numpy as np
from rapidfuzz import fuzz
from rapidfuzz.utils import default_process

NAME_THRESHOLD = 90.0
EMBEDDING_THRESHOLD = 0.95
PREFIX_LEN = 4
_NON_ALNUM = re.compile(r"[^a-z0-9]")


def normalised_name(name: str) -> str:
    return _NON_ALNUM.sub("", name.lower())


def bucket_key(name: str, prefix_len: int = PREFIX_LEN) -> str:
    return normalised_name(name)[:prefix_len]


def name_similarity(a_name: str, a_summary: str, b_name: str, b_summary: str) -> float:
    return float(
        fuzz.token_set_ratio(
            f"{a_name} {a_summary}", f"{b_name} {b_summary}", processor=default_process
        )
    )


def is_near_duplicate(
    a_name: str, a_summary: str, b_name: str, b_summary: str, threshold: float = NAME_THRESHOLD
) -> bool:
    if bucket_key(a_name) != bucket_key(b_name):
        return False
    return name_similarity(a_name, a_summary, b_name, b_summary) > threshold


def cosine(a: Sequence[float], b: Sequence[float]) -> float:
    va, vb = np.asarray(a, dtype=np.float64), np.asarray(b, dtype=np.float64)
    na, nb = float(np.linalg.norm(va)), float(np.linalg.norm(vb))
    if not na or not nb:
        return 0.0
    return float(va @ vb / (na * nb))


def is_embedding_duplicate(
    vec: Sequence[float],
    others: Sequence[Sequence[float]],
    threshold: float = EMBEDDING_THRESHOLD,
) -> int | None:
    """Index of the most similar vector in `others` if its cosine > threshold, else None."""
    if len(others) == 0:
        return None
    m = np.asarray(others, dtype=np.float64)
    v = np.asarray(vec, dtype=np.float64)
    norms = np.linalg.norm(m, axis=1) * (np.linalg.norm(v) or 1.0)
    norms[norms == 0] = 1.0
    sims = (m @ v) / norms
    best = int(np.argmax(sims))
    return best if float(sims[best]) > threshold else None


@dataclass
class Entry:
    card_id: str
    name: str
    summary: str


class Deduper:
    """Name-bucket index of 'body' cards already in the KB plus the ones added in this run."""

    def __init__(self, existing: Iterable[tuple[str, str, str]] = ()) -> None:
        self.buckets: dict[str, list[Entry]] = {}
        for card_id, name, summary in existing:
            self.add(card_id, name, summary)

    def add(self, card_id: str, name: str, summary: str) -> None:
        self.buckets.setdefault(bucket_key(name), []).append(Entry(card_id, name, summary))

    def remove(self, card_id: str) -> None:
        for key, entries in self.buckets.items():
            self.buckets[key] = [e for e in entries if e.card_id != card_id]

    def find(self, card_id: str, name: str, summary: str) -> str | None:
        """Id of an existing near-duplicate (never the card itself), or None."""
        best_id, best_score = None, NAME_THRESHOLD
        for e in self.buckets.get(bucket_key(name), []):
            if e.card_id == card_id:
                continue
            score = name_similarity(name, summary, e.name, e.summary)
            if score > best_score:
                best_id, best_score = e.card_id, score
        return best_id
