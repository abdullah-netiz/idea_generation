"""Async engine / session factory for the app database (psycopg 3, async)."""

import os
from collections.abc import AsyncIterator
from functools import lru_cache
from urllib.parse import quote_plus

from sqlalchemy import text
from sqlalchemy.ext.asyncio import (
    AsyncEngine,
    AsyncSession,
    async_sessionmaker,
    create_async_engine,
)


def normalise_url(url: str) -> str:
    """Force the psycopg 3 driver (works for both the async engine and Alembic's sync one)."""
    for prefix in ("postgresql+asyncpg://", "postgresql+psycopg2://", "postgres://"):
        if url.startswith(prefix):
            return "postgresql+psycopg://" + url[len(prefix) :]
    if url.startswith("postgresql://"):
        return "postgresql+psycopg://" + url[len("postgresql://") :]
    return url


def database_url() -> str:
    """DATABASE_URL if set, else built from POSTGRES_HOST/PORT/DB/USER/PASSWORD."""
    explicit = os.environ.get("DATABASE_URL")
    if explicit:
        return normalise_url(explicit)
    host = os.environ.get("POSTGRES_HOST", "postgres")
    port = os.environ.get("POSTGRES_PORT", "5432")
    db = os.environ.get("POSTGRES_DB", "app")
    user = quote_plus(os.environ.get("POSTGRES_USER", "app"))
    password = quote_plus(os.environ.get("POSTGRES_PASSWORD", ""))
    return f"postgresql+psycopg://{user}:{password}@{host}:{port}/{db}"


@lru_cache
def get_engine() -> AsyncEngine:
    return create_async_engine(
        database_url(),
        pool_size=int(os.environ.get("DB_POOL_SIZE", "5")),
        max_overflow=int(os.environ.get("DB_MAX_OVERFLOW", "5")),
        pool_pre_ping=True,
    )


@lru_cache
def get_sessionmaker() -> async_sessionmaker[AsyncSession]:
    return async_sessionmaker(get_engine(), expire_on_commit=False)


async def get_session() -> AsyncIterator[AsyncSession]:
    """FastAPI dependency: one session per request. Repositories commit their own writes."""
    async with get_sessionmaker()() as session:
        yield session


async def db_ready() -> bool:
    async with get_engine().connect() as conn:
        await conn.execute(text("SELECT 1"))
    return True


async def dispose_engine() -> None:
    if get_engine.cache_info().currsize:
        await get_engine().dispose()
