"""kb-db initial schema: cards, card_sources, chunks (pgvector + tsvector), niches, gaps, runs.

Revision ID: 0001_kb_init
Revises:
Create Date: 2026-12-03
"""

from alembic import op

revision = "0001_kb_init"
down_revision = None
branch_labels = None
depends_on = None

UPGRADE = [
    "CREATE EXTENSION IF NOT EXISTS vector",
    """
    CREATE TABLE cards (
        id text PRIMARY KEY,
        name text NOT NULL,
        summary text NOT NULL,
        problem text,
        customer text,
        niche_tags text[] NOT NULL DEFAULT '{}',
        stage text NOT NULL DEFAULT 'unknown',
        funding_usd bigint,
        source text NOT NULL,
        url text NOT NULL UNIQUE,
        published_at date,
        fetched_at date NOT NULL,
        text text NOT NULL,
        content_hash text NOT NULL,
        created_at timestamptz DEFAULT now(),
        updated_at timestamptz DEFAULT now()
    )
    """,
    """
    CREATE TABLE card_sources (
        card_id text REFERENCES cards(id) ON DELETE CASCADE,
        platform text NOT NULL,
        url text NOT NULL,
        fetched_at date,
        PRIMARY KEY (card_id, url)
    )
    """,
    """
    CREATE TABLE chunks (
        chunk_id text PRIMARY KEY,
        card_id text NOT NULL REFERENCES cards(id) ON DELETE CASCADE,
        chunk_no int NOT NULL,
        kind text NOT NULL DEFAULT 'body',
        text text NOT NULL,
        source text NOT NULL,
        published_at date,
        niche_tags text[] NOT NULL DEFAULT '{}',
        embedding vector(384),
        tsv tsvector GENERATED ALWAYS AS (to_tsvector('english', text)) STORED
    )
    """,
    "CREATE INDEX chunks_embedding_hnsw ON chunks USING hnsw (embedding vector_cosine_ops)",
    "CREATE INDEX chunks_tsv_gin ON chunks USING gin (tsv)",
    "CREATE INDEX chunks_card_id_idx ON chunks (card_id)",
    "CREATE INDEX chunks_source_idx ON chunks (source)",
    "CREATE INDEX chunks_published_at_idx ON chunks (published_at)",
    """
    CREATE TABLE niches (
        id text PRIMARY KEY,
        name text NOT NULL,
        terms text[] NOT NULL DEFAULT '{}',
        size int NOT NULL DEFAULT 0,
        trend_slope double precision,
        status text,
        updated_at timestamptz DEFAULT now()
    )
    """,
    """
    CREATE TABLE card_niche (
        card_id text REFERENCES cards(id) ON DELETE CASCADE,
        niche_id text REFERENCES niches(id) ON DELETE CASCADE,
        PRIMARY KEY (card_id, niche_id)
    )
    """,
    """
    CREATE TABLE niche_stats (
        niche_id text REFERENCES niches(id) ON DELETE CASCADE,
        month date,
        launches int NOT NULL DEFAULT 0,
        mentions int NOT NULL DEFAULT 0,
        PRIMARY KEY (niche_id, month)
    )
    """,
    """
    CREATE TABLE gaps (
        gap_id text PRIMARY KEY,
        niche_id text REFERENCES niches(id) ON DELETE CASCADE,
        text text NOT NULL,
        evidence_ids text[] NOT NULL,
        strength double precision NOT NULL,
        created_at timestamptz DEFAULT now()
    )
    """,
    """
    CREATE TABLE ingestion_runs (
        run_id text PRIMARY KEY,
        source text,
        started_at timestamptz,
        finished_at timestamptz,
        added int DEFAULT 0,
        updated int DEFAULT 0,
        dropped int DEFAULT 0,
        errors int DEFAULT 0
    )
    """,
    """
    CREATE TABLE ingestion_files (
        path text PRIMARY KEY,
        sha256 text NOT NULL,
        processed_at timestamptz DEFAULT now()
    )
    """,
    """
    CREATE TABLE kb_meta (
        key text PRIMARY KEY,
        value text NOT NULL
    )
    """,
    "INSERT INTO kb_meta (key, value) VALUES ('index_version', 'empty')",
]

DOWNGRADE = [
    "DROP TABLE IF EXISTS kb_meta",
    "DROP TABLE IF EXISTS ingestion_files",
    "DROP TABLE IF EXISTS ingestion_runs",
    "DROP TABLE IF EXISTS gaps",
    "DROP TABLE IF EXISTS niche_stats",
    "DROP TABLE IF EXISTS card_niche",
    "DROP TABLE IF EXISTS niches",
    "DROP TABLE IF EXISTS chunks",
    "DROP TABLE IF EXISTS card_sources",
    "DROP TABLE IF EXISTS cards",
]


def upgrade() -> None:
    for statement in UPGRADE:
        op.execute(statement)


def downgrade() -> None:
    for statement in DOWNGRADE:
        op.execute(statement)
