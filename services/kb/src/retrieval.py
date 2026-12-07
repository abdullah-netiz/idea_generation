"""Hybrid retrieval: vector + keyword candidates -> RRF fusion -> optional cross-encoder rerank.

Ranking logic is made of pure functions (`rrf_fuse`, `best_quote`, `tokenize`) and a
`Retriever` protocol, so everything is testable without Postgres or models:

* `PgRetriever`      - production, SQL against kb-db (pgvector HNSW + tsvector GIN).
* `InMemoryRetriever` - numpy cosine + a small BM25; used by unit tests and the CI retrieval gate.
"""

import asyncio
import logging
import math
import re
from collections import Counter
from collections.abc import Iterable, Sequence
from dataclasses import dataclass, field, replace
from datetime import UTC, date, datetime
from typing import Any, Protocol

import numpy as np
from contracts import EvidenceItem, SearchRequest
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine

from .db import to_pgvector
from .embedder import EmbedderLike
from .reranker import RerankerLike

log = logging.getLogger(__name__)

N_CANDIDATES = 50  # per retriever (vector, keyword)
N_RERANK = 30  # head of the fused list given to the cross-encoder
RRF_K = 60
QUOTE_MAX_CHARS = 300

STOPWORDS = frozenset(
    """a an and are as at be but by can do does for from has have how i if in into is it its
    me my no not of on or our so than that the their them then there these they this to too
    us was we what when where which who why will with you your""".split()
)
_WORD = re.compile(r"[a-z0-9]+")
_SENTENCE_SPLIT = re.compile(r"(?<=[.!?])\s+")


class ModelsNotReady(RuntimeError):
    """A mode needs the embedder but the model is still loading."""


# --------------------------------------------------------------------------- data types


@dataclass(frozen=True)
class Candidate:
    chunk_id: str
    card_id: str
    text: str
    source: str
    url: str
    published_at: date | None
    score: float


@dataclass(frozen=True)
class Filters:
    sources: tuple[str, ...] | None = None
    niches: tuple[str, ...] | None = None
    date_from: date | None = None
    date_to: date | None = None

    @classmethod
    def from_request(cls, req: SearchRequest) -> "Filters":
        return cls(
            sources=tuple(req.sources) if req.sources else None,
            niches=tuple(req.niches) if req.niches else None,
            date_from=req.date_from,
            date_to=req.date_to,
        )


class Retriever(Protocol):
    async def vector_candidates(
        self, qvec: Sequence[float], filters: Filters, n: int
    ) -> list[Candidate]: ...

    async def keyword_candidates(self, query: str, filters: Filters, n: int) -> list[Candidate]: ...


# --------------------------------------------------------------------------- pure functions


def _stem(word: str) -> str:
    """Very small suffix stripper so 'invoices'/'invoice', 'tracking'/'track' match in BM25."""
    if word.endswith("ies") and len(word) >= 5:
        return word[:-3] + "y"
    if word.endswith("ing") and len(word) >= 7:
        return word[:-3]
    if word.endswith("ed") and len(word) >= 6:
        return word[:-2]
    if word.endswith("s") and not word.endswith(("ss", "us", "is")) and len(word) >= 4:
        return word[:-1]
    return word


def tokenize(text_: str, *, stem: bool = True) -> list[str]:
    words = [w for w in _WORD.findall(text_.lower()) if w not in STOPWORDS]
    return [_stem(w) for w in words] if stem else words


def query_terms(query: str) -> list[str]:
    """Distinct non-stopword terms of a query, in order (used to pick quotes)."""
    seen: dict[str, None] = {}
    for w in tokenize(query, stem=False):
        seen.setdefault(w, None)
    return list(seen)


def rrf_fuse(rank_lists: Sequence[Sequence[str]], k: int = RRF_K) -> list[tuple[str, float]]:
    """Reciprocal Rank Fusion: score(d) = sum over lists of 1 / (k + rank), rank starting at 1.

    Returns (id, score) sorted by score desc; ties keep the order of first appearance.
    Duplicates inside one list only count at their best (first) rank.
    """
    scores: dict[str, float] = {}
    first_seen: dict[str, int] = {}
    order = 0
    for ranking in rank_lists:
        seen_here: set[str] = set()
        for rank, doc_id in enumerate(ranking, start=1):
            if doc_id in seen_here:
                continue
            seen_here.add(doc_id)
            scores[doc_id] = scores.get(doc_id, 0.0) + 1.0 / (k + rank)
            if doc_id not in first_seen:
                first_seen[doc_id] = order
                order += 1
    return sorted(scores.items(), key=lambda kv: (-kv[1], first_seen[kv[0]]))


def _term_hits(window: str, terms: set[str]) -> float:
    if not terms:
        return 0.0
    words = _WORD.findall(window.lower())
    stems = {_stem(w) for w in words}
    distinct = sum(1 for t in terms if t in stems or _stem(t) in stems)
    total = sum(1 for w in words if w in terms or _stem(w) in {_stem(t) for t in terms})
    return distinct + 0.01 * total


def best_quote(text_: str, query_terms_: Iterable[str], max_chars: int = QUOTE_MAX_CHARS) -> str:
    """The run of whole sentences (<= max_chars) that covers the most query terms.

    Falls back to a max_chars slice around the first matching term when every sentence is
    longer than max_chars. The result is never longer than max_chars.
    """
    clean = " ".join(text_.split())
    if len(clean) <= max_chars:
        return clean
    terms = {t.lower() for t in query_terms_ if t}
    sentences = [s for s in _SENTENCE_SPLIT.split(clean) if s]
    best, best_score = "", -1.0
    for i in range(len(sentences)):
        window = ""
        for j in range(i, len(sentences)):
            candidate = sentences[j] if j == i else f"{window} {sentences[j]}"
            if len(candidate) > max_chars:
                break
            window = candidate
            # tiny length bonus: among equal matches prefer the fuller quote (< one term hit)
            s = _term_hits(window, terms) + len(window) / 1e6
            if s > best_score:
                best, best_score = window, s
    if not best:
        low = clean.lower()
        positions = [p for p in (low.find(t) for t in terms) if p >= 0]
        pos = min(positions) if positions else 0
        start = max(0, pos - max_chars // 3)
        best = clean[start : start + max_chars].strip()
    return best[:max_chars]


def to_evidence(c: Candidate, terms: list[str], retrieved_at: datetime) -> EvidenceItem:
    return EvidenceItem(
        evidence_id=c.chunk_id,
        card_id=c.card_id,
        quote=best_quote(c.text, terms, QUOTE_MAX_CHARS),
        source=c.source,
        url=c.url,  # type: ignore[arg-type]  # validated to HttpUrl by pydantic
        published_at=c.published_at,
        retrieved_at=retrieved_at,
        score=round(float(c.score), 6),
    )


# --------------------------------------------------------------------------- search


async def search(
    req: SearchRequest,
    retriever: Retriever,
    embedder: EmbedderLike | None,
    reranker: RerankerLike | None,
    *,
    n_candidates: int = N_CANDIDATES,
    n_rerank: int = N_RERANK,
) -> list[EvidenceItem]:
    """vector | keyword | hybrid | hybrid_rerank -> top-k EvidenceItems."""
    filters = Filters.from_request(req)
    mode = req.mode
    vec: list[Candidate] = []
    kw: list[Candidate] = []

    if mode in ("vector", "hybrid", "hybrid_rerank"):
        if embedder is None:
            raise ModelsNotReady("embedding model is not loaded yet")
        qmat = await asyncio.to_thread(embedder.encode, [req.query], "query")
        qvec = [float(x) for x in np.asarray(qmat)[0]]
        vec = await retriever.vector_candidates(qvec, filters, n_candidates)
    if mode in ("keyword", "hybrid", "hybrid_rerank"):
        kw = await retriever.keyword_candidates(req.query, filters, n_candidates)

    ranked: list[Candidate]
    if mode == "vector":
        ranked = vec
    elif mode == "keyword":
        ranked = kw
    else:
        by_id: dict[str, Candidate] = {c.chunk_id: c for c in kw}
        by_id.update({c.chunk_id: c for c in vec})
        fused = rrf_fuse([[c.chunk_id for c in vec], [c.chunk_id for c in kw]])
        ranked = [replace(by_id[cid], score=s) for cid, s in fused]
        if mode == "hybrid_rerank":
            if reranker is None:
                log.warning("reranker not loaded; falling back to hybrid ranking")
            elif ranked:
                head = ranked[:n_rerank]
                scores = await asyncio.to_thread(reranker.score, req.query, [c.text for c in head])
                rescored = [replace(c, score=float(s)) for c, s in zip(head, scores, strict=True)]
                rescored.sort(key=lambda c: c.score, reverse=True)
                ranked = rescored + ranked[n_rerank:]

    terms = query_terms(req.query)
    now = datetime.now(UTC)
    return [to_evidence(c, terms, now) for c in ranked[: req.k]]


# --------------------------------------------------------------------------- Postgres


def _filter_sql(filters: Filters, params: dict[str, Any]) -> str:
    clauses: list[str] = []
    if filters.sources:
        clauses.append("ch.source = ANY(:sources)")
        params["sources"] = list(filters.sources)
    if filters.niches:
        clauses.append("ch.niche_tags && CAST(:niches AS text[])")
        params["niches"] = list(filters.niches)
    if filters.date_from:
        clauses.append("ch.published_at >= :date_from")
        params["date_from"] = filters.date_from
    if filters.date_to:
        clauses.append("ch.published_at <= :date_to")
        params["date_to"] = filters.date_to
    return "".join(f" AND {c}" for c in clauses)


def _row_to_candidate(row: Any) -> Candidate:
    m = row._mapping
    return Candidate(
        chunk_id=m["chunk_id"],
        card_id=m["card_id"],
        text=m["text"],
        source=m["source"],
        url=m["url"],
        published_at=m["published_at"],
        score=float(m["score"] or 0.0),
    )


class PgRetriever:
    def __init__(self, engine: AsyncEngine, ef_search: int = 100) -> None:
        self.engine = engine
        self.ef_search = ef_search

    async def vector_candidates(
        self, qvec: Sequence[float], filters: Filters, n: int
    ) -> list[Candidate]:
        params: dict[str, Any] = {"q": to_pgvector(qvec), "n": n}
        where = _filter_sql(filters, params)
        sql = text(
            "SELECT ch.chunk_id, ch.card_id, ch.text, ch.source, c.url, ch.published_at, "
            "1 - (ch.embedding <=> CAST(:q AS vector)) AS score "
            "FROM chunks ch JOIN cards c ON c.id = ch.card_id "
            f"WHERE ch.embedding IS NOT NULL{where} "
            "ORDER BY ch.embedding <=> CAST(:q AS vector) "
            "LIMIT :n"
        )
        async with self.engine.connect() as conn:
            # filtered HNSW scans need a larger candidate list to return n rows
            await conn.execute(text(f"SET LOCAL hnsw.ef_search = {int(self.ef_search)}"))
            rows = (await conn.execute(sql, params)).fetchall()
        return [_row_to_candidate(r) for r in rows]

    async def keyword_candidates(self, query: str, filters: Filters, n: int) -> list[Candidate]:
        params: dict[str, Any] = {"q": query, "n": n}
        where = _filter_sql(filters, params)
        # OR stemmed query terms instead of websearch AND so multi-word prose queries
        # match partial lexical overlaps consistently with InMemoryRetriever BM25.
        tsq = "replace(plainto_tsquery('english', :q)::text, ' & ', ' | ')::tsquery"
        sql = text(
            "SELECT ch.chunk_id, ch.card_id, ch.text, ch.source, c.url, ch.published_at, "
            f"ts_rank(ch.tsv, {tsq}, 1) AS score "
            "FROM chunks ch JOIN cards c ON c.id = ch.card_id "
            f"WHERE ch.tsv @@ {tsq}{where} "
            "ORDER BY score DESC, ch.chunk_id "
            "LIMIT :n"
        )
        async with self.engine.connect() as conn:
            rows = (await conn.execute(sql, params)).fetchall()
        return [_row_to_candidate(r) for r in rows]


# --------------------------------------------------------------------------- in memory


@dataclass(frozen=True)
class Doc:
    """One indexable chunk for the in-memory retriever."""

    chunk_id: str
    card_id: str
    text: str
    source: str
    url: str
    published_at: date | None = None
    niche_tags: tuple[str, ...] = ()


def card_document_text(card: dict[str, Any]) -> str:
    """Text that is chunked for a card: name, summary, problem, then the body text.

    The ingestion job builds chunk text the same way.
    """
    parts = [str(card.get("name") or "").strip(), str(card.get("summary") or "").strip()]
    if card.get("problem"):
        parts.append(str(card["problem"]).strip())
    head = ". ".join(p.rstrip(".") for p in parts if p)
    body = str(card.get("text") or "").strip()
    if body and body not in head:
        return f"{head}. {body}" if head else body
    return head


def chunk_words(text_: str, size: int = 350, overlap: int = 50) -> list[str]:
    words = text_.split()
    if not words:
        return []
    if len(words) <= size:
        return [" ".join(words)]
    step = size - overlap
    out = []
    for start in range(0, len(words), step):
        out.append(" ".join(words[start : start + size]))
        if start + size >= len(words):
            break
    return out


def docs_from_cards(cards: Iterable[dict[str, Any]]) -> list[Doc]:
    docs: list[Doc] = []
    for card in cards:
        published = card.get("published_at")
        if isinstance(published, str):
            published = date.fromisoformat(published[:10])
        for n, chunk in enumerate(chunk_words(card_document_text(card))):
            docs.append(
                Doc(
                    chunk_id=f"{card['id']}#c{n}",
                    card_id=card["id"],
                    text=chunk,
                    source=card["source"],
                    url=str(card["url"]),
                    published_at=published,
                    niche_tags=tuple(card.get("niche_tags") or ()),
                )
            )
    return docs


@dataclass
class BM25:
    corpus: list[list[str]]
    k1: float = 1.5
    b: float = 0.75
    _tf: list[Counter[str]] = field(init=False, default_factory=list)
    _df: Counter[str] = field(init=False, default_factory=Counter)
    _len: list[int] = field(init=False, default_factory=list)
    _avgdl: float = field(init=False, default=0.0)

    def __post_init__(self) -> None:
        for doc in self.corpus:
            tf = Counter(doc)
            self._tf.append(tf)
            self._df.update(tf.keys())
            self._len.append(len(doc))
        self._avgdl = (sum(self._len) / len(self._len)) if self._len else 0.0

    def idf(self, term: str) -> float:
        n = len(self.corpus)
        df = self._df.get(term, 0)
        return math.log(1.0 + (n - df + 0.5) / (df + 0.5))

    def scores(self, query_tokens: list[str]) -> list[float]:
        out = [0.0] * len(self.corpus)
        if not self._avgdl:
            return out
        for term in set(query_tokens):
            if term not in self._df:
                continue
            idf = self.idf(term)
            for i, tf in enumerate(self._tf):
                f = tf.get(term, 0)
                if not f:
                    continue
                denom = f + self.k1 * (1 - self.b + self.b * self._len[i] / self._avgdl)
                out[i] += idf * f * (self.k1 + 1) / denom
        return out


class InMemoryRetriever:
    def __init__(self, docs: Sequence[Doc], embeddings: np.ndarray) -> None:
        self.docs = list(docs)
        emb = np.asarray(embeddings, dtype=np.float32)
        if len(self.docs) and emb.shape[0] != len(self.docs):
            raise ValueError("one embedding per doc is required")
        if emb.size:
            norms = np.linalg.norm(emb, axis=1, keepdims=True)
            norms[norms == 0] = 1.0
            emb = emb / norms
        self.emb = emb
        self.bm25 = BM25([tokenize(d.text) for d in self.docs])

    @classmethod
    def build(cls, docs: Sequence[Doc], embedder: EmbedderLike) -> "InMemoryRetriever":
        if not docs:
            return cls([], np.zeros((0, embedder.dim), dtype=np.float32))
        return cls(docs, embedder.encode([d.text for d in docs], "passage"))

    @classmethod
    def from_cards(
        cls, cards: Iterable[dict[str, Any]], embedder: EmbedderLike
    ) -> "InMemoryRetriever":
        return cls.build(docs_from_cards(cards), embedder)

    def _allowed(self, filters: Filters) -> list[int]:
        out = []
        for i, d in enumerate(self.docs):
            if filters.sources and d.source not in filters.sources:
                continue
            if filters.niches and not set(d.niche_tags) & set(filters.niches):
                continue
            if filters.date_from and (d.published_at is None or d.published_at < filters.date_from):
                continue
            if filters.date_to and (d.published_at is None or d.published_at > filters.date_to):
                continue
            out.append(i)
        return out

    def _candidate(self, i: int, score: float) -> Candidate:
        d = self.docs[i]
        return Candidate(d.chunk_id, d.card_id, d.text, d.source, d.url, d.published_at, score)

    async def vector_candidates(
        self, qvec: Sequence[float], filters: Filters, n: int
    ) -> list[Candidate]:
        idx = self._allowed(filters)
        if not idx:
            return []
        q = np.asarray(qvec, dtype=np.float32)
        norm = float(np.linalg.norm(q))
        if norm:
            q = q / norm
        sims = self.emb[idx] @ q
        order = np.argsort(-sims, kind="stable")[:n]
        return [self._candidate(idx[int(j)], float(sims[int(j)])) for j in order]

    async def keyword_candidates(self, query: str, filters: Filters, n: int) -> list[Candidate]:
        idx = self._allowed(filters)
        if not idx:
            return []
        scores = self.bm25.scores(tokenize(query))
        hits = [(i, scores[i]) for i in idx if scores[i] > 0]
        hits.sort(key=lambda p: (-p[1], p[0]))
        return [self._candidate(i, s) for i, s in hits[:n]]
