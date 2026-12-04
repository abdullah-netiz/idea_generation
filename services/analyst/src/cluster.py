"""Niche clustering batch: `python -m src.cluster`.

1. card embeddings = mean of the card's chunk embeddings (pgvector avg)
2. HDBSCAN(min_cluster_size=15); if > 40 % noise -> KMeans with k by silhouette over 8..40
3. niche names from c-TF-IDF top terms over the concatenated card texts of each cluster
4. write niches, card_niche, niche_stats (monthly launches / complaint mentions)
5. trend per niche (src.trends), then gaps per niche (src.gaps)
"""

from __future__ import annotations

import asyncio
import hashlib
import logging
from collections.abc import Sequence
from datetime import date
from typing import Any

import numpy as np
from sklearn.cluster import HDBSCAN, KMeans
from sklearn.feature_extraction.text import CountVectorizer
from sklearn.metrics import silhouette_score
from sqlalchemy import text

from .gaps import ComplaintChunk, find_gaps, normalise_rows
from .trends import classify, month_start, trend_slope, window_series

log = logging.getLogger(__name__)

MIN_CLUSTER_SIZE = 15
MAX_NOISE = 0.4
K_RANGE = (8, 40)
TOP_TERMS = 8
NAME_TERMS = 3
SEED = 42


# --------------------------------------------------------------------------------------------
# pure parts
# --------------------------------------------------------------------------------------------
def choose_k(x: np.ndarray, k_min: int = K_RANGE[0], k_max: int = K_RANGE[1]) -> tuple[int, Any]:
    """KMeans with the k (within [k_min, k_max], bounded by n-1) of best silhouette."""
    n = x.shape[0]
    hi = min(k_max, n - 1)
    lo = min(k_min, hi)
    best_k, best_s, best_labels = lo, -2.0, None
    for k in range(max(2, lo), hi + 1):
        labels = KMeans(n_clusters=k, n_init=10, random_state=SEED).fit_predict(x)
        if len(set(labels)) < 2:
            continue
        s = float(
            silhouette_score(
                x, labels, metric="cosine", sample_size=min(n, 3000), random_state=SEED
            )
        )
        if s > best_s:
            best_k, best_s, best_labels = k, s, labels
    if best_labels is None:
        best_labels = np.zeros(n, dtype=int)
    return best_k, np.asarray(best_labels, dtype=int)


def cluster_embeddings(
    x: np.ndarray,
    min_cluster_size: int = MIN_CLUSTER_SIZE,
    max_noise: float = MAX_NOISE,
    k_range: tuple[int, int] = K_RANGE,
) -> tuple[np.ndarray, str]:
    """Labels per row (-1 = noise, only from HDBSCAN) and the method used."""
    n = x.shape[0]
    if n == 0:
        return np.zeros(0, dtype=int), "none"
    if n < 3:
        return np.zeros(n, dtype=int), "single"
    xn = normalise_rows(x)  # euclidean on unit vectors ranks like cosine
    if n >= 2 * min_cluster_size:
        labels = HDBSCAN(min_cluster_size=min_cluster_size).fit_predict(xn)
        noise = float(np.mean(labels == -1))
        n_clusters = len(set(labels.tolist()) - {-1})
        if n_clusters >= 1 and noise <= max_noise:
            return np.asarray(labels, dtype=int), "hdbscan"
        log.info("hdbscan: %d clusters, %.0f%% noise -> kmeans", n_clusters, noise * 100)
    _, labels = choose_k(xn, *k_range)
    return labels, "kmeans"


def ctfidf_top_terms(docs: Sequence[str], top_n: int = TOP_TERMS) -> list[list[str]]:
    """Class-based TF-IDF: one document per cluster (all its card texts concatenated).

    tf(t, c) = count(t, c) / words(c);  idf(t) = log(1 + A / f(t)), A = mean words per class,
    f(t) = frequency of t over all classes.
    """
    if not docs:
        return []
    try:
        cv = CountVectorizer(stop_words="english", token_pattern=r"(?u)\b[a-zA-Z][a-zA-Z]+\b")
        counts = cv.fit_transform(docs).toarray().astype(float)
    except ValueError:  # empty vocabulary
        return [[] for _ in docs]
    vocab = cv.get_feature_names_out()
    words = counts.sum(axis=1, keepdims=True)
    words[words == 0] = 1.0
    tf = counts / words
    freq = counts.sum(axis=0)
    freq[freq == 0] = 1.0
    avg = float(counts.sum(axis=1).mean())
    idf = np.log(1.0 + avg / freq)
    scores = tf * idf
    out: list[list[str]] = []
    for row in scores:
        order = sorted(range(len(vocab)), key=lambda i: (-row[i], vocab[i]))
        out.append([str(vocab[i]) for i in order[:top_n] if row[i] > 0])
    return out


def niche_name(terms: Sequence[str]) -> str:
    return " / ".join(terms[:NAME_TERMS]) if terms else "misc"


def niche_ids(term_lists: Sequence[Sequence[str]]) -> list[str]:
    """Stable ids from the top terms ("niche_" + sha1 prefix), de-duplicated."""
    seen: set[str] = set()
    out: list[str] = []
    for i, terms in enumerate(term_lists):
        key = "|".join(terms) or f"cluster-{i}"
        nid = "niche_" + hashlib.sha1(key.encode("utf-8")).hexdigest()[:8]
        j = 1
        while nid in seen:
            nid = "niche_" + hashlib.sha1(f"{key}#{j}".encode()).hexdigest()[:8]
            j += 1
        seen.add(nid)
        out.append(nid)
    return out


# --------------------------------------------------------------------------------------------
# batch
# --------------------------------------------------------------------------------------------
async def run(today: date | None = None) -> dict[str, Any]:
    from .db import (
        INSERT_STATS_SQL,
        dispose_engine,
        get_engine,
        load_card_embeddings,
        load_niche_chunks,
        load_niche_stats,
    )

    today = today or date.today()
    engine = get_engine()
    try:
        async with engine.begin() as conn:
            ids, texts, x = await load_card_embeddings(conn)
            if len(ids) < 2:
                log.warning("only %d cards with embeddings: nothing to cluster", len(ids))
                return {"cards": len(ids), "niches": 0, "gaps": 0}

            labels, method = cluster_embeddings(x)
            clusters = sorted({int(lab) for lab in labels} - {-1})
            members = {c: [i for i, lab in enumerate(labels) if lab == c] for c in clusters}
            docs = [" ".join(texts[i] for i in members[c]) for c in clusters]
            terms = ctfidf_top_terms(docs)
            nids = niche_ids(terms)

            await conn.execute(text("DELETE FROM niches"))  # cascades card_niche/stats/gaps
            await conn.execute(
                text(
                    "INSERT INTO niches (id, name, terms, size, updated_at) "
                    "VALUES (:id, :name, :terms, :size, now())"
                ),
                [
                    {
                        "id": nids[k],
                        "name": niche_name(terms[k]),
                        "terms": list(terms[k]),
                        "size": len(members[c]),
                    }
                    for k, c in enumerate(clusters)
                ],
            )
            await conn.execute(
                text("INSERT INTO card_niche (card_id, niche_id) VALUES (:card_id, :niche_id)"),
                [
                    {"card_id": ids[i], "niche_id": nids[k]}
                    for k, c in enumerate(clusters)
                    for i in members[c]
                ],
            )
            await conn.execute(INSERT_STATS_SQL)

            # trends over the last 6 months of the data snapshot
            stats = await load_niche_stats(conn)
            all_months = [m for s in stats.values() for m in s]
            end = month_start(max(all_months)) if all_months else month_start(today)
            sizes = [len(members[c]) for c in clusters]
            for k, c in enumerate(clusters):
                series = window_series(stats.get(nids[k], {}), end)
                slope = trend_slope(series)
                status = classify(slope, len(members[c]), sizes)
                await conn.execute(
                    text(
                        "UPDATE niches SET trend_slope = :s, status = :st, updated_at = now() "
                        "WHERE id = :id"
                    ),
                    {"s": round(slope, 6), "st": status, "id": nids[k]},
                )

            # gaps
            n_gaps = 0
            for nid in nids:
                rows, products = await load_niche_chunks(conn, nid)
                complaints = [
                    ComplaintChunk(
                        r["chunk_id"], r["card_id"], r["text"], r["published_at"], r["vector"]
                    )
                    for r in rows
                    if r["vector"] is not None
                ]
                gaps = find_gaps(nid, complaints, products, today)
                if gaps:
                    await conn.execute(
                        text(
                            "INSERT INTO gaps (gap_id, niche_id, text, evidence_ids, strength) "
                            "VALUES (:gap_id, :niche_id, :text, :evidence_ids, :strength)"
                        ),
                        [
                            {
                                "gap_id": g.gap_id,
                                "niche_id": g.niche_id,
                                "text": g.text,
                                "evidence_ids": list(g.evidence_ids),
                                "strength": g.strength,
                            }
                            for g in gaps
                        ],
                    )
                    n_gaps += len(gaps)
        summary = {
            "cards": len(ids),
            "method": method,
            "niches": len(clusters),
            "noise": int(np.sum(labels == -1)),
            "gaps": n_gaps,
        }
        log.info("clustering done: %s", summary)
        return summary
    finally:
        await dispose_engine()


def main() -> None:
    from common.logging import setup_logging

    setup_logging("analyst-cluster")
    print(asyncio.run(run()))


if __name__ == "__main__":
    main()
