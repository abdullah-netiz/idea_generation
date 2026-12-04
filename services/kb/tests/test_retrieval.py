import re
from datetime import date

import pytest
from contracts import SearchRequest
from fakeredis import aioredis as fake_aioredis
from kb_fakes import SAMPLE_CARDS, FakeEmbedder, FakeReranker, card_id
from src.repo import InMemoryRepo
from src.retrieval import (
    BM25,
    Filters,
    InMemoryRetriever,
    ModelsNotReady,
    best_quote,
    chunk_words,
    rrf_fuse,
    search,
    tokenize,
)
from src.service import Deps, cached_search

EVIDENCE_ID = re.compile(r"^card_[0-9a-f]{8}#c\d+$")
INVOICELY = card_id("https://invoicely.example.com")
LATEPAY = card_id("https://news.ycombinator.com/item?id=1001")
STUDYBUDDY = card_id("https://github.com/acme/studybuddy")


@pytest.fixture
def retriever() -> InMemoryRetriever:
    return InMemoryRetriever.from_cards(SAMPLE_CARDS, FakeEmbedder())


# ------------------------------------------------------------------ pure functions


def test_rrf_fuse_scores_and_order():
    fused = rrf_fuse([["a", "b", "c"], ["b", "c", "d"]], k=60)
    ids = [i for i, _ in fused]
    assert ids == ["b", "c", "a", "d"]
    scores = dict(fused)
    assert scores["b"] == pytest.approx(1 / 62 + 1 / 61)
    assert scores["c"] == pytest.approx(1 / 63 + 1 / 62)
    assert scores["a"] == pytest.approx(1 / 61)
    assert scores["d"] == pytest.approx(1 / 63)


def test_rrf_fuse_ties_keep_first_appearance_and_ignore_duplicates():
    assert [i for i, _ in rrf_fuse([["x"], ["y"]])] == ["x", "y"]
    fused = dict(rrf_fuse([["x", "x", "y"]], k=1))
    assert fused["x"] == pytest.approx(1 / 2)
    assert fused["y"] == pytest.approx(1 / 4)
    assert rrf_fuse([]) == []


def test_best_quote_short_text_is_returned_whole():
    assert best_quote("  Short   text. ", ["text"]) == "Short text."


def test_best_quote_respects_length_and_prefers_matching_sentences():
    filler = "This sentence talks about nothing in particular and is padding. " * 10
    target = "Freelancers hate chasing overdue invoices every month."
    text = filler + target + " " + filler
    q = best_quote(text, ["overdue", "invoices"], max_chars=300)
    assert len(q) <= 300
    assert "overdue invoices" in q


def test_best_quote_single_long_sentence_is_cut_to_max_chars():
    text = ("word " * 200) + "invoice " + ("word " * 200)
    q = best_quote(text, ["invoice"], max_chars=300)
    assert len(q) <= 300
    assert "invoice" in q


def test_chunk_words_overlap():
    words = [f"w{i}" for i in range(800)]
    chunks = chunk_words(" ".join(words), size=350, overlap=50)
    assert len(chunks) == 3
    first, second = chunks[0].split(), chunks[1].split()
    assert len(first) == 350
    assert first[-50:] == second[:50]
    assert chunks[-1].split()[-1] == "w799"


def test_bm25_prefers_documents_with_the_term():
    bm = BM25([tokenize("invoice reminders"), tokenize("flashcards for students")])
    s = bm.scores(tokenize("invoices"))
    assert s[0] > 0 and s[1] == 0


# ------------------------------------------------------------------ retriever + modes


@pytest.mark.parametrize("mode", ["vector", "keyword", "hybrid", "hybrid_rerank"])
async def test_every_mode_returns_cited_evidence(retriever, mode):
    req = SearchRequest(query="late invoice reminders for freelancers", k=3, mode=mode)
    items = await search(req, retriever, FakeEmbedder(), FakeReranker())
    assert 1 <= len(items) <= 3
    for it in items:
        assert EVIDENCE_ID.match(it.evidence_id)
        assert it.evidence_id.startswith(it.card_id + "#c")
        assert len(it.quote) <= 300
    assert {items[0].card_id} <= {INVOICELY, LATEPAY}


async def test_hybrid_rerank_calls_reranker_and_orders_by_its_score(retriever):
    reranker = FakeReranker()
    req = SearchRequest(query="spaced repetition flashcards", k=5, mode="hybrid_rerank")
    items = await search(req, retriever, FakeEmbedder(), reranker)
    assert reranker.calls == 1
    assert items[0].card_id == STUDYBUDDY
    scores = [i.score for i in items]
    assert scores == sorted(scores, reverse=True)


async def test_source_filter(retriever):
    req = SearchRequest(query="tool", k=10, mode="hybrid", sources=["github"])
    items = await search(req, retriever, FakeEmbedder(), FakeReranker())
    assert items and all(i.source == "github" for i in items)


async def test_niche_filter(retriever):
    req = SearchRequest(query="students", k=10, mode="vector", niches=["edtech"])
    items = await search(req, retriever, FakeEmbedder(), None)
    cards = {c["id"]: c for c in SAMPLE_CARDS}
    assert items and all("edtech" in cards[i.card_id]["niche_tags"] for i in items)


async def test_date_filter(retriever):
    req = SearchRequest(
        query="invoices",
        k=10,
        mode="keyword",
        date_from=date(2026, 1, 1),
        date_to=date(2026, 12, 31),
    )
    items = await search(req, retriever, FakeEmbedder(), None)
    assert [i.card_id for i in items] == [INVOICELY]


async def test_filters_object_from_request():
    req = SearchRequest(query="x", sources=["github"], niches=["edtech"])
    f = Filters.from_request(req)
    assert f.sources == ("github",) and f.niches == ("edtech",) and f.date_from is None


async def test_keyword_no_match_is_empty(retriever):
    req = SearchRequest(query="zzzqqq", mode="keyword")
    assert await search(req, retriever, FakeEmbedder(), None) == []


async def test_empty_index():
    r = InMemoryRetriever.from_cards([], FakeEmbedder())
    for mode in ("vector", "keyword", "hybrid", "hybrid_rerank"):
        req = SearchRequest(query="anything", mode=mode)
        assert await search(req, r, FakeEmbedder(), FakeReranker()) == []


async def test_vector_mode_needs_embedder(retriever):
    with pytest.raises(ModelsNotReady):
        await search(SearchRequest(query="x", mode="vector"), retriever, None, None)


async def test_hybrid_rerank_without_reranker_falls_back_to_hybrid(retriever):
    req = SearchRequest(query="invoice", k=3, mode="hybrid_rerank")
    items = await search(req, retriever, FakeEmbedder(), None)
    assert items


# ------------------------------------------------------------------ cache


async def test_second_identical_search_is_a_cache_hit(retriever):
    redis = fake_aioredis.FakeRedis(decode_responses=True)
    repo = InMemoryRepo(SAMPLE_CARDS)
    reranker = FakeReranker()
    deps = Deps(retriever, repo, FakeEmbedder(), reranker, redis)
    req = SearchRequest(query="overdue invoices", k=3)

    first = await cached_search(req, deps)
    second = await cached_search(req, deps)
    assert first.cache_hit is False
    assert second.cache_hit is True
    assert [i.evidence_id for i in first.items] == [i.evidence_id for i in second.items]
    assert second.index_version == "test-v1"
    assert reranker.calls == 1

    repo.set_index_version("test-v2")  # a re-index invalidates the cache
    third = await cached_search(req, deps)
    assert third.cache_hit is False
    assert reranker.calls == 2


async def test_search_works_without_redis(retriever):
    deps = Deps(retriever, InMemoryRepo(SAMPLE_CARDS), FakeEmbedder(), FakeReranker(), None)
    res = await cached_search(SearchRequest(query="kitchen inventory", k=2), deps)
    assert res.cache_hit is False and res.items
