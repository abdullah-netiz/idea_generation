"""Tests against a real kb-db (pgvector). Skipped unless TEST_KB_DATABASE_URL is set (CI)."""

import os
from datetime import date
from pathlib import Path

import pytest
from kb_fakes import FakeEmbedder
from src.db import normalise_db_url, to_pgvector
from src.retrieval import Filters

DB_URL = os.environ.get("TEST_KB_DATABASE_URL")
pytestmark = [
    pytest.mark.db,
    pytest.mark.skipif(not DB_URL, reason="TEST_KB_DATABASE_URL not set"),
]
KB_DIR = Path(__file__).resolve().parent.parent
CARD = "card_dbtest01"


def _migrate(url: str) -> None:
    from alembic import command
    from alembic.config import Config

    cfg = Config(str(KB_DIR / "alembic.ini"))
    cfg.set_main_option("script_location", str(KB_DIR / "alembic"))
    cfg.set_main_option("sqlalchemy.url", url.replace("%", "%%"))
    command.upgrade(cfg, "head")


@pytest.fixture
async def engine():
    from sqlalchemy import text
    from sqlalchemy.ext.asyncio import create_async_engine

    url = normalise_db_url(DB_URL or "")
    _migrate(url)
    eng = create_async_engine(url)
    emb = FakeEmbedder()
    texts = [
        "Invoice reminders for freelancers who get paid late.",
        "Flashcards for students built from lecture notes.",
    ]
    vecs = emb.encode(texts)
    async with eng.begin() as conn:
        await conn.execute(text("DELETE FROM cards WHERE id = :id"), {"id": CARD})
        await conn.execute(
            text(
                "INSERT INTO cards (id, name, summary, niche_tags, source, url, published_at, "
                "fetched_at, text, content_hash) VALUES (:id, 'DB test', 'summary', "
                "CAST(:niches AS text[]), 'github', 'https://dbtest.example.com', :pub, "
                ":fetched, 'text', 'h')"
            ),
            {
                "id": CARD,
                "niches": ["fintech"],
                "pub": date(2026, 2, 1),
                "fetched": date(2026, 11, 1),
            },
        )
        for n, (t, v) in enumerate(zip(texts, vecs, strict=True)):
            await conn.execute(
                text(
                    "INSERT INTO chunks (chunk_id, card_id, chunk_no, text, source, "
                    "published_at, niche_tags, embedding) VALUES (:cid, :card, :n, :t, "
                    "'github', :pub, CAST(:niches AS text[]), CAST(:e AS vector))"
                ),
                {
                    "cid": f"{CARD}#c{n}",
                    "card": CARD,
                    "n": n,
                    "t": t,
                    "pub": date(2026, 2, 1),
                    "niches": ["fintech"],
                    "e": to_pgvector(v),
                },
            )
    yield eng
    async with eng.begin() as conn:
        await conn.execute(text("DELETE FROM cards WHERE id = :id"), {"id": CARD})
    await eng.dispose()


async def test_pg_retriever_vector_keyword_and_filters(engine):
    from src.retrieval import PgRetriever

    r = PgRetriever(engine)
    qvec = FakeEmbedder().encode(["invoice reminders"], "query")[0]
    vec = await r.vector_candidates(list(qvec), Filters(sources=("github",)), 10)
    assert vec and vec[0].chunk_id == f"{CARD}#c0"

    kw = await r.keyword_candidates("invoice reminders", Filters(niches=("fintech",)), 10)
    assert any(c.chunk_id == f"{CARD}#c0" for c in kw)

    # Multi-word natural query containing terms absent from the chunk must still recall it
    kw_multi = await r.keyword_candidates(
        "remind clients who pay my invoices late", Filters(niches=("fintech",)), 10
    )
    assert any(c.chunk_id == f"{CARD}#c0" for c in kw_multi)
    assert await r.keyword_candidates("the and or", Filters(), 10) == []

    none = await r.keyword_candidates("invoice", Filters(date_from=date(2026, 6, 1)), 10)
    assert all(c.card_id != CARD for c in none)
    other = await r.vector_candidates(list(qvec), Filters(sources=("nowhere",)), 10)
    assert other == []


async def test_pg_repo(engine):
    from src.repo import PgRepo

    repo = PgRepo(engine)
    ev = await repo.get_evidence(f"{CARD}#c1")
    assert ev is not None and ev.card_id == CARD
    assert await repo.get_evidence("card_nope#c0") is None
    counts = await repo.source_counts([f"{CARD}#c0", f"{CARD}#c1"])
    assert counts["n_sources"] == 1 and counts["n_platforms"] >= 1
    cov = await repo.coverage()
    assert cov["cards_total"] >= 1 and cov["chunks_total"] >= 2
    assert isinstance(await repo.index_version(), str)
