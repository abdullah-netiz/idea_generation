"""kb-db connection (async SQLAlchemy over psycopg 3, pgvector).

All SQL in this service is SQLAlchemy Core text(). Vectors are passed as pgvector text literals
('[0.1,0.2,...]') and cast with CAST(:q AS vector), so no driver-level adapter is needed.
"""

import os
from collections.abc import Sequence
from functools import lru_cache
from urllib.parse import quote_plus

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine, create_async_engine


def normalise_db_url(url: str) -> str:
    """Accept postgres:// / postgresql:// URLs and force the psycopg 3 driver."""
    for prefix in ("postgres://", "postgresql://"):
        if url.startswith(prefix):
            return "postgresql+psycopg://" + url[len(prefix) :]
    return url


def kb_database_url() -> str:
    """KB_DATABASE_URL wins (tests, alembic); else built from KB_DB_HOST/PORT/NAME/USER/PASSWORD."""
    explicit = os.environ.get("KB_DATABASE_URL")
    if explicit:
        return normalise_db_url(explicit)
    host = os.environ.get("KB_DB_HOST", "kb-db")
    port = os.environ.get("KB_DB_PORT", "5432")
    name = os.environ.get("KB_DB_NAME", "kb")
    user = os.environ.get("KB_DB_USER", "kb")
    password = quote_plus(os.environ.get("KB_DB_PASSWORD", "kb"))
    return f"postgresql+psycopg://{user}:{password}@{host}:{port}/{name}"


@lru_cache
def get_engine(url: str | None = None) -> AsyncEngine:
    return create_async_engine(url or kb_database_url(), pool_pre_ping=True, pool_size=5)


def to_pgvector(vec: Sequence[float]) -> str:
    """Python floats -> pgvector text literal."""
    return "[" + ",".join(f"{float(x):.7g}" for x in vec) + "]"


async def ping(engine: AsyncEngine) -> bool:
    async with engine.connect() as conn:
        await conn.execute(text("SELECT 1"))
    return True
