"""kb-db writes for ingestion (sync SQLAlchemy Core text() SQL, psycopg 3).

All writes are idempotent upserts (ON CONFLICT); one transaction per raw file.
"""

import logging
import os
from collections.abc import Iterator, Sequence
from contextlib import contextmanager
from datetime import date
from typing import Any, Protocol
from urllib.parse import quote_plus

from sqlalchemy import Connection, Engine, create_engine, text

from .chunk import Chunk
from .normalise import NormalCard

log = logging.getLogger(__name__)


class Store(Protocol):
    def transaction(self) -> Any: ...

    def file_processed(self, path: str, sha256: str) -> bool: ...

    def mark_file(self, path: str, sha256: str) -> None: ...

    def existing_cards(self, ids: Sequence[str]) -> dict[str, tuple[str, str]]: ...

    def dedupe_index(self) -> list[tuple[str, str, str]]: ...

    def nearest_body_card(
        self, vec: Sequence[float], exclude_id: str
    ) -> tuple[str, float] | None: ...

    def upsert_card(self, card: NormalCard, content_hash: str) -> str: ...

    def upsert_chunks(
        self, card_id: str, chunks: Sequence[Chunk], vectors: Sequence[Sequence[float]]
    ) -> None: ...

    def add_card_source(
        self, card_id: str, platform: str, url: str, fetched_at: date
    ) -> bool: ...

    def start_run(self, run_id: str, source: str | None) -> None: ...

    def finish_run(self, run_id: str, counts: dict[str, int]) -> None: ...

    def set_index_version(self, value: str) -> None: ...


def normalise_db_url(url: str) -> str:
    for prefix in ("postgres://", "postgresql://"):
        if url.startswith(prefix):
            return "postgresql+psycopg://" + url[len(prefix) :]
    return url


def kb_database_url() -> str:
    explicit = os.environ.get("KB_DATABASE_URL")
    if explicit:
        return normalise_db_url(explicit)
    host = os.environ.get("KB_DB_HOST", "kb-db")
    port = os.environ.get("KB_DB_PORT", "5432")
    name = os.environ.get("KB_DB_NAME", "kb")
    user = os.environ.get("KB_DB_USER", "kb")
    password = quote_plus(os.environ.get("KB_DB_PASSWORD", "kb"))
    return f"postgresql+psycopg://{user}:{password}@{host}:{port}/{name}"


def to_pgvector(vec: Sequence[float]) -> str:
    return "[" + ",".join(f"{float(x):.7g}" for x in vec) + "]"


UPSERT_CARD = text(
    """
    INSERT INTO cards (id, name, summary, problem, customer, niche_tags, stage, funding_usd,
                       source, url, published_at, fetched_at, text, content_hash)
    VALUES (:id, :name, :summary, :problem, :customer, CAST(:niche_tags AS text[]), :stage,
            :funding_usd, :source, :url, :published_at, :fetched_at, :text, :content_hash)
    ON CONFLICT (id) DO UPDATE SET
        name = EXCLUDED.name,
        summary = EXCLUDED.summary,
        problem = EXCLUDED.problem,
        customer = EXCLUDED.customer,
        niche_tags = EXCLUDED.niche_tags,
        stage = EXCLUDED.stage,
        funding_usd = EXCLUDED.funding_usd,
        published_at = EXCLUDED.published_at,
        fetched_at = EXCLUDED.fetched_at,
        text = EXCLUDED.text,
        content_hash = EXCLUDED.content_hash,
        updated_at = now()
    RETURNING (xmax = 0) AS inserted
    """
)

UPSERT_CHUNK = text(
    """
    INSERT INTO chunks (chunk_id, card_id, chunk_no, kind, text, source, published_at,
                        niche_tags, embedding)
    VALUES (:chunk_id, :card_id, :chunk_no, :kind, :text, :source, :published_at,
            CAST(:niche_tags AS text[]), CAST(:embedding AS vector))
    ON CONFLICT (chunk_id) DO UPDATE SET
        chunk_no = EXCLUDED.chunk_no,
        kind = EXCLUDED.kind,
        text = EXCLUDED.text,
        source = EXCLUDED.source,
        published_at = EXCLUDED.published_at,
        niche_tags = EXCLUDED.niche_tags,
        embedding = EXCLUDED.embedding
    """
)


class PgStore:
    def __init__(self, url: str | None = None, engine: Engine | None = None) -> None:
        self.engine = engine or create_engine(url or kb_database_url(), pool_pre_ping=True)
        self._conn: Connection | None = None

    @contextmanager
    def transaction(self) -> Iterator[None]:
        with self.engine.begin() as conn:
            self._conn = conn
            try:
                yield
            finally:
                self._conn = None

    @contextmanager
    def _connection(self) -> Iterator[Connection]:
        if self._conn is not None:
            yield self._conn
        else:
            with self.engine.begin() as conn:
                yield conn

    def file_processed(self, path: str, sha256: str) -> bool:
        with self._connection() as conn:
            row = conn.execute(
                text("SELECT sha256 FROM ingestion_files WHERE path = :p"), {"p": path}
            ).first()
        return row is not None and row[0] == sha256

    def mark_file(self, path: str, sha256: str) -> None:
        with self._connection() as conn:
            conn.execute(
                text(
                    "INSERT INTO ingestion_files (path, sha256, processed_at) "
                    "VALUES (:p, :s, now()) ON CONFLICT (path) DO UPDATE "
                    "SET sha256 = EXCLUDED.sha256, processed_at = now()"
                ),
                {"p": path, "s": sha256},
            )

    def existing_cards(self, ids: Sequence[str]) -> dict[str, tuple[str, str]]:
        if not ids:
            return {}
        with self._connection() as conn:
            rows = conn.execute(
                text("SELECT id, content_hash, source FROM cards WHERE id = ANY(:ids)"),
                {"ids": list(ids)},
            ).fetchall()
        return {r[0]: (r[1], r[2]) for r in rows}

    def dedupe_index(self) -> list[tuple[str, str, str]]:
        with self._connection() as conn:
            rows = conn.execute(
                text(
                    "SELECT c.id, c.name, c.summary FROM cards c WHERE EXISTS "
                    "(SELECT 1 FROM chunks ch WHERE ch.card_id = c.id AND ch.kind = 'body')"
                )
            ).fetchall()
        return [(r[0], r[1], r[2]) for r in rows]

    def nearest_body_card(
        self, vec: Sequence[float], exclude_id: str
    ) -> tuple[str, float] | None:
        with self._connection() as conn:
            row = conn.execute(
                text(
                    "SELECT card_id, 1 - (embedding <=> CAST(:q AS vector)) AS sim FROM chunks "
                    "WHERE kind = 'body' AND chunk_no = 0 AND card_id <> :ex "
                    "AND embedding IS NOT NULL "
                    "ORDER BY embedding <=> CAST(:q AS vector) LIMIT 1"
                ),
                {"q": to_pgvector(vec), "ex": exclude_id},
            ).first()
        return (row[0], float(row[1])) if row else None

    def upsert_card(self, card: NormalCard, content_hash: str) -> str:
        params = card.card_fields()
        params["content_hash"] = content_hash
        with self._connection() as conn:
            inserted = conn.execute(UPSERT_CARD, params).scalar_one()
        return "added" if inserted else "updated"

    def upsert_chunks(
        self, card_id: str, chunks: Sequence[Chunk], vectors: Sequence[Sequence[float]]
    ) -> None:
        rows = [
            {
                "chunk_id": c.chunk_id,
                "card_id": c.card_id,
                "chunk_no": c.chunk_no,
                "kind": c.kind,
                "text": c.text,
                "source": c.source,
                "published_at": c.published_at,
                "niche_tags": list(c.niche_tags),
                "embedding": to_pgvector(v),
            }
            for c, v in zip(chunks, vectors, strict=True)
        ]
        with self._connection() as conn:
            if rows:
                conn.execute(UPSERT_CHUNK, rows)
            conn.execute(
                text("DELETE FROM chunks WHERE card_id = :id AND chunk_no >= :n"),
                {"id": card_id, "n": len(rows)},
            )

    def add_card_source(self, card_id: str, platform: str, url: str, fetched_at: date) -> bool:
        """True when a new row was inserted."""
        with self._connection() as conn:
            row = conn.execute(
                text(
                    "INSERT INTO card_sources (card_id, platform, url, fetched_at) "
                    "VALUES (:c, :p, :u, :f) ON CONFLICT (card_id, url) DO NOTHING RETURNING 1"
                ),
                {"c": card_id, "p": platform, "u": url, "f": fetched_at},
            ).first()
        return row is not None

    def start_run(self, run_id: str, source: str | None) -> None:
        with self._connection() as conn:
            conn.execute(
                text(
                    "INSERT INTO ingestion_runs (run_id, source, started_at) "
                    "VALUES (:r, :s, now()) ON CONFLICT (run_id) DO NOTHING"
                ),
                {"r": run_id, "s": source},
            )

    def finish_run(self, run_id: str, counts: dict[str, int]) -> None:
        with self._connection() as conn:
            conn.execute(
                text(
                    "UPDATE ingestion_runs SET finished_at = now(), added = :added, "
                    "updated = :updated, dropped = :dropped, errors = :errors WHERE run_id = :r"
                ),
                {
                    "r": run_id,
                    "added": counts.get("added", 0),
                    "updated": counts.get("updated", 0),
                    "dropped": counts.get("dropped", 0),
                    "errors": counts.get("errors", 0),
                },
            )

    def set_index_version(self, value: str) -> None:
        with self._connection() as conn:
            conn.execute(
                text(
                    "INSERT INTO kb_meta (key, value) VALUES ('index_version', :v) "
                    "ON CONFLICT (key) DO UPDATE SET value = EXCLUDED.value"
                ),
                {"v": value},
            )
