"""kb-db access for the analyst (SQLAlchemy Core text() SQL on the tables owned by services/kb).

Vectors are passed as pgvector text literals ('[0.1,0.2,...]') with CAST(:q AS vector) and read
back with CAST(embedding AS text), so no pgvector driver adapter is needed.
"""

from __future__ import annotations

import json
import os
from collections.abc import Sequence
from datetime import date
from typing import Any
from urllib.parse import quote_plus

import numpy as np
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncConnection, AsyncEngine, create_async_engine

from .features import CardCandidate, ComplaintCandidate, GapCandidate, NicheTrend

_engine: AsyncEngine | None = None


def kb_database_url() -> str:
    url = os.environ.get("KB_DATABASE_URL")
    if url:
        return url
    user = os.environ.get("KB_DB_USER", "kb")
    pw = quote_plus(os.environ.get("KB_DB_PASSWORD", ""))
    host = os.environ.get("KB_DB_HOST", "kb-db")
    port = os.environ.get("KB_DB_PORT", "5432")
    name = os.environ.get("KB_DB_NAME", "kb")
    return f"postgresql+psycopg://{user}:{pw}@{host}:{port}/{name}"


def get_engine() -> AsyncEngine:
    global _engine
    if _engine is None:
        _engine = create_async_engine(kb_database_url(), pool_pre_ping=True, pool_size=5)
    return _engine


async def dispose_engine() -> None:
    global _engine
    if _engine is not None:
        await _engine.dispose()
        _engine = None


async def db_ready() -> bool:
    async with get_engine().connect() as conn:
        await conn.execute(text("SELECT 1"))
    return True


def to_pgvector(v: Sequence[float] | np.ndarray) -> str:
    return "[" + ",".join(f"{float(x):.7g}" for x in np.asarray(v).ravel()) + "]"


def from_pgvector(s: str | None) -> np.ndarray | None:
    if s is None:
        return None
    return np.asarray(json.loads(s), dtype=float)


# --------------------------------------------------------------------------------------------
# read side (API)
# --------------------------------------------------------------------------------------------
class KbRepo:
    """All queries the API needs; tests replace it with an in-memory fake."""

    def __init__(self, engine: AsyncEngine) -> None:
        self.engine = engine

    async def list_niches(self) -> list[dict[str, Any]]:
        sql = text(
            "SELECT id, name, terms, size, trend_slope, status, updated_at FROM niches "
            "ORDER BY size DESC, id"
        )
        async with self.engine.connect() as conn:
            rows = (await conn.execute(sql)).mappings().all()
        return [
            {
                "id": r["id"],
                "name": r["name"],
                "terms": list(r["terms"] or []),
                "size": r["size"],
                "trend_slope": r["trend_slope"],
                "status": r["status"],
                "updated_at": r["updated_at"].isoformat() if r["updated_at"] else None,
            }
            for r in rows
        ]

    async def niche_exists(self, niche_id: str) -> bool:
        async with self.engine.connect() as conn:
            r = await conn.execute(text("SELECT 1 FROM niches WHERE id = :id"), {"id": niche_id})
            return r.first() is not None

    async def niche_series(self, niche_id: str) -> list[dict[str, Any]]:
        sql = text(
            "SELECT month, launches, mentions FROM niche_stats WHERE niche_id = :id ORDER BY month"
        )
        async with self.engine.connect() as conn:
            rows = (await conn.execute(sql, {"id": niche_id})).mappings().all()
        return [
            {"month": r["month"].isoformat(), "launches": r["launches"], "mentions": r["mentions"]}
            for r in rows
        ]

    async def list_gaps(self, niche: str | None, limit: int) -> list[dict[str, Any]]:
        where = "WHERE niche_id = :niche" if niche else ""
        sql = text(
            f"SELECT gap_id, niche_id, text, evidence_ids, strength FROM gaps {where} "
            "ORDER BY strength DESC, gap_id LIMIT :limit"
        )
        params: dict[str, Any] = {"limit": limit}
        if niche:
            params["niche"] = niche
        async with self.engine.connect() as conn:
            rows = (await conn.execute(sql, params)).mappings().all()
        return [
            {
                "gap_id": r["gap_id"],
                "niche": r["niche_id"],
                "text": r["text"],
                "evidence_ids": list(r["evidence_ids"] or []),
                "strength": r["strength"],
            }
            for r in rows
        ]

    async def near_cards(self, q: np.ndarray, k: int = 200) -> list[CardCandidate]:
        """Cards whose body chunks are nearest to q (max chunk similarity per card)."""
        sql = text(
            """
            WITH near AS (
                SELECT ch.card_id, 1 - (ch.embedding <=> CAST(:q AS vector)) AS sim
                FROM chunks ch
                WHERE ch.kind = 'body' AND ch.embedding IS NOT NULL
                ORDER BY ch.embedding <=> CAST(:q AS vector)
                LIMIT :k
            )
            SELECT c.id, c.name, c.url, c.source, c.stage, c.funding_usd,
                   max(n.sim) AS sim, min(cn.niche_id) AS niche_id
            FROM near n
            JOIN cards c ON c.id = n.card_id
            LEFT JOIN card_niche cn ON cn.card_id = c.id
            GROUP BY c.id, c.name, c.url, c.source, c.stage, c.funding_usd
            ORDER BY sim DESC, c.id
            """
        )
        async with self.engine.connect() as conn:
            rows = (await conn.execute(sql, {"q": to_pgvector(q), "k": k})).mappings().all()
        return [
            CardCandidate(
                r["id"],
                r["name"],
                r["url"],
                r["source"],
                r["stage"],
                r["funding_usd"],
                r["niche_id"],
                float(r["sim"]),
            )
            for r in rows
        ]

    async def near_complaints(self, q: np.ndarray, k: int = 200) -> list[ComplaintCandidate]:
        sql = text(
            """
            SELECT ch.chunk_id, ch.card_id, ch.text,
                   1 - (ch.embedding <=> CAST(:q AS vector)) AS sim
            FROM chunks ch
            WHERE ch.kind = 'complaint' AND ch.embedding IS NOT NULL
            ORDER BY ch.embedding <=> CAST(:q AS vector)
            LIMIT :k
            """
        )
        async with self.engine.connect() as conn:
            rows = (await conn.execute(sql, {"q": to_pgvector(q), "k": k})).mappings().all()
        return [
            ComplaintCandidate(r["chunk_id"], r["card_id"], r["text"], float(r["sim"]))
            for r in rows
        ]

    async def niche_trends(self) -> dict[str, NicheTrend]:
        async with self.engine.connect() as conn:
            rows = (
                (await conn.execute(text("SELECT id, trend_slope, status FROM niches")))
                .mappings()
                .all()
            )
        return {r["id"]: NicheTrend(r["id"], r["trend_slope"], r["status"]) for r in rows}

    async def gaps_near(self, q: np.ndarray, niche_id: str) -> list[GapCandidate]:
        """Gaps of a niche with the max similarity of their evidence chunks to q."""
        sql = text(
            """
            SELECT g.gap_id, g.niche_id,
                   max(1 - (ch.embedding <=> CAST(:q AS vector))) AS sim
            FROM gaps g
            JOIN chunks ch ON ch.chunk_id = ANY(g.evidence_ids)
            WHERE g.niche_id = :niche AND ch.embedding IS NOT NULL
            GROUP BY g.gap_id, g.niche_id
            """
        )
        async with self.engine.connect() as conn:
            rows = (
                (await conn.execute(sql, {"q": to_pgvector(q), "niche": niche_id})).mappings().all()
            )
        return [GapCandidate(r["gap_id"], r["niche_id"], float(r["sim"])) for r in rows]


# --------------------------------------------------------------------------------------------
# batch side (python -m src.cluster)
# --------------------------------------------------------------------------------------------
async def load_card_embeddings(
    conn: AsyncConnection,
) -> tuple[list[str], list[str], np.ndarray]:
    """(card ids, card texts, card embeddings = mean of the card's chunk embeddings)."""
    sql = text(
        """
        SELECT c.id, c.name, c.summary, c.text,
               CAST(avg(ch.embedding) AS text) AS emb
        FROM cards c
        JOIN chunks ch ON ch.card_id = c.id
        WHERE ch.embedding IS NOT NULL
        GROUP BY c.id, c.name, c.summary, c.text
        ORDER BY c.id
        """
    )
    rows = (await conn.execute(sql)).mappings().all()
    ids: list[str] = []
    texts: list[str] = []
    vecs: list[np.ndarray] = []
    for r in rows:
        v = from_pgvector(r["emb"])
        if v is None:
            continue
        ids.append(r["id"])
        texts.append(" ".join(x for x in (r["name"], r["summary"], (r["text"] or "")[:2000]) if x))
        vecs.append(v)
    matrix = np.vstack(vecs) if vecs else np.zeros((0, 0))
    return ids, texts, matrix


async def load_niche_chunks(
    conn: AsyncConnection, niche_id: str
) -> tuple[list[dict[str, Any]], np.ndarray]:
    """Complaint chunks of a niche (with vectors) and its launched products' body vectors."""
    complaints_sql = text(
        """
        SELECT ch.chunk_id, ch.card_id, ch.text, ch.published_at,
               CAST(ch.embedding AS text) AS emb
        FROM chunks ch JOIN card_niche cn ON cn.card_id = ch.card_id
        WHERE cn.niche_id = :n AND ch.kind = 'complaint' AND ch.embedding IS NOT NULL
        ORDER BY ch.chunk_id
        """
    )
    products_sql = text(
        """
        SELECT CAST(ch.embedding AS text) AS emb
        FROM chunks ch
        JOIN card_niche cn ON cn.card_id = ch.card_id
        JOIN cards c ON c.id = ch.card_id
        WHERE cn.niche_id = :n AND ch.kind = 'body' AND c.stage <> 'idea'
              AND ch.embedding IS NOT NULL
        """
    )
    complaints = []
    for r in (await conn.execute(complaints_sql, {"n": niche_id})).mappings().all():
        complaints.append(
            {
                "chunk_id": r["chunk_id"],
                "card_id": r["card_id"],
                "text": r["text"],
                "published_at": r["published_at"],
                "vector": from_pgvector(r["emb"]),
            }
        )
    pv = [
        from_pgvector(r["emb"])
        for r in (await conn.execute(products_sql, {"n": niche_id})).mappings().all()
    ]
    products = np.vstack([v for v in pv if v is not None]) if pv else np.zeros((0, 0))
    return complaints, products


INSERT_STATS_SQL = text(
    """
    INSERT INTO niche_stats (niche_id, month, launches, mentions)
    SELECT niche_id, month, sum(launches), sum(mentions) FROM (
        SELECT cn.niche_id, CAST(date_trunc('month', c.published_at) AS date) AS month,
               count(DISTINCT c.id) AS launches, 0 AS mentions
        FROM card_niche cn JOIN cards c ON c.id = cn.card_id
        WHERE c.published_at IS NOT NULL
          AND EXISTS (SELECT 1 FROM chunks b WHERE b.card_id = c.id AND b.kind = 'body')
        GROUP BY 1, 2
        UNION ALL
        SELECT cn.niche_id, CAST(date_trunc('month', ch.published_at) AS date) AS month,
               0 AS launches, count(*) AS mentions
        FROM card_niche cn JOIN chunks ch ON ch.card_id = cn.card_id
        WHERE ch.kind = 'complaint' AND ch.published_at IS NOT NULL
        GROUP BY 1, 2
    ) s
    GROUP BY niche_id, month
    """
)


async def load_niche_stats(conn: AsyncConnection) -> dict[str, dict[date, float]]:
    rows = (
        (await conn.execute(text("SELECT niche_id, month, launches, mentions FROM niche_stats")))
        .mappings()
        .all()
    )
    out: dict[str, dict[date, float]] = {}
    for r in rows:
        out.setdefault(r["niche_id"], {})[r["month"]] = float(r["launches"] + r["mentions"])
    return out
