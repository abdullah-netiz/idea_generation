import httpx
import pytest
from fakeredis import aioredis as fake_aioredis
from kb_fakes import SAMPLE_CARDS, FakeEmbedder, FakeReranker, card_id

from src.main import app, get_deps
from src.repo import InMemoryRepo
from src.retrieval import InMemoryRetriever
from src.service import Deps

INVOICELY = card_id("https://invoicely.example.com")


def make_deps(embedder=True, reranker=True) -> Deps:
    emb = FakeEmbedder()
    return Deps(
        retriever=InMemoryRetriever.from_cards(SAMPLE_CARDS, emb),
        repo=InMemoryRepo(SAMPLE_CARDS, index_version="v-test"),
        embedder=emb if embedder else None,
        reranker=FakeReranker() if reranker else None,
        redis=fake_aioredis.FakeRedis(decode_responses=True),
    )


@pytest.fixture
async def client():
    deps = make_deps()
    app.dependency_overrides[get_deps] = lambda: deps
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://kb") as c:
        yield c
    app.dependency_overrides.clear()


async def test_health(client):
    assert (await client.get("/health")).json() == {"status": "ok"}


async def test_ready_is_false_until_models_loaded(client):
    r = await client.get("/ready")
    assert r.status_code == 503
    assert r.json()["checks"]["models"] is False


async def test_search_and_cache_hit(client):
    body = {"query": "overdue invoices freelancers", "k": 3}
    r1 = await client.post("/search", json=body)
    assert r1.status_code == 200, r1.text
    d1 = r1.json()
    assert d1["cache_hit"] is False and d1["index_version"] == "v-test"
    assert 1 <= len(d1["items"]) <= 3
    r2 = await client.post("/search", json=body)
    assert r2.json()["cache_hit"] is True
    assert [i["evidence_id"] for i in r2.json()["items"]] == [
        i["evidence_id"] for i in d1["items"]
    ]


async def test_search_rejects_bad_mode(client):
    r = await client.post("/search", json={"query": "x", "mode": "magic"})
    assert r.status_code == 422
    assert r.json()["error"] == "invalid_input"


async def test_evidence_found_and_404(client):
    ok = await client.get(f"/evidence/{INVOICELY}%23c0")
    assert ok.status_code == 200, ok.text
    assert ok.json()["evidence_id"] == f"{INVOICELY}#c0"
    assert len(ok.json()["quote"]) <= 300

    missing = await client.get("/evidence/card_deadbeef%23c9")
    assert missing.status_code == 404
    body = missing.json()
    assert body["error"] == "not_found"
    assert "card_deadbeef#c9" in body["detail"]


async def test_card_found_and_404(client):
    r = await client.get(f"/cards/{INVOICELY}")
    assert r.status_code == 200 and r.json()["name"] == "Invoicely"
    assert (await client.get("/cards/card_00000000")).status_code == 404


async def test_source_counts(client):
    latepay = card_id("https://news.ycombinator.com/item?id=1001")
    r = await client.post(
        "/features/source-counts",
        json={"evidence_ids": [f"{INVOICELY}#c0", f"{latepay}#c0", "card_nope#c0"]},
    )
    d = r.json()
    assert d["n_sources"] == 2
    assert sorted(d["card_ids"]) == sorted([INVOICELY, latepay])
    # producthunt + hackernews (card_sources of Invoicely) + hackernews (LatePay)
    assert d["n_platforms"] == 2


async def test_embed_and_limit(client):
    r = await client.post("/embed", json={"texts": ["a b c", "d e"], "kind": "query"})
    d = r.json()
    assert r.status_code == 200 and d["dim"] == 384 and len(d["vectors"]) == 2
    assert len(d["vectors"][0]) == 384
    too_many = await client.post("/embed", json={"texts": ["x"] * 257})
    assert too_many.status_code == 422


async def test_meta_and_coverage(client):
    assert (await client.get("/meta")).json() == {"index_version": "v-test"}
    cov = (await client.get("/stats/coverage")).json()
    assert cov["cards_total"] == len(SAMPLE_CARDS)
    assert cov["cards_per_source"]["github"] == 2
    assert cov["chunks_total"] >= len(SAMPLE_CARDS)
    assert 0.0 <= cov["freshness_30d_share"] <= 1.0


async def test_models_loading_returns_503_for_vector_but_keyword_works():
    deps = make_deps(embedder=False, reranker=False)
    app.dependency_overrides[get_deps] = lambda: deps
    try:
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(transport=transport, base_url="http://kb") as c:
            r = await c.post("/search", json={"query": "invoice", "mode": "vector"})
            assert r.status_code == 503 and r.json()["error"] == "models_loading"
            r = await c.post("/search", json={"query": "invoice", "mode": "keyword"})
            assert r.status_code == 200 and r.json()["items"]
            r = await c.post("/embed", json={"texts": ["x"]})
            assert r.status_code == 503
    finally:
        app.dependency_overrides.clear()
