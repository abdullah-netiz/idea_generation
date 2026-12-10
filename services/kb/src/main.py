"""M6 Knowledge Base: hybrid search with rerank, citations, embeddings and coverage stats."""

import asyncio
import logging
import os
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from dataclasses import dataclass
from typing import Any, Literal

from common.app import create_app
from common.cache import get_redis
from contracts import EvidenceItem, IdeaCard, SearchRequest, SearchResponse
from fastapi import APIRouter, Depends, FastAPI, HTTPException, Query
from pydantic import BaseModel, Field
from sqlalchemy.ext.asyncio import AsyncEngine

from .db import get_engine, ping
from .embedder import Embedder
from .repo import PgRepo
from .reranker import Reranker
from .retrieval import ModelsNotReady, PgRetriever
from .service import Deps, cached_search

log = logging.getLogger(__name__)
MAX_EMBED_TEXTS = 256


@dataclass
class KBState:
    engine: AsyncEngine | None = None
    redis: Any = None
    embedder: Embedder | None = None
    reranker: Reranker | None = None
    retriever: PgRetriever | None = None
    repo: PgRepo | None = None
    load_error: str | None = None


state = KBState()


def _load_models() -> None:
    try:
        assert state.embedder is not None and state.reranker is not None
        state.embedder.load()
        state.reranker.load()
    except Exception as e:  # keep serving /health; /ready stays false
        state.load_error = repr(e)
        log.exception("model loading failed")


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncIterator[None]:
    state.engine = get_engine()
    state.retriever = PgRetriever(state.engine)
    state.repo = PgRepo(state.engine)
    state.redis = get_redis()
    state.embedder = Embedder()
    state.reranker = Reranker()
    loader: asyncio.Future[None] | None = None
    if os.environ.get("KB_SKIP_MODEL_LOAD") != "1":
        loader = asyncio.ensure_future(asyncio.to_thread(_load_models))
    try:
        yield
    finally:
        if loader is not None and not loader.done():
            log.info("shutting down while models are still loading")
        await state.engine.dispose()


async def models_ready() -> bool:
    return bool(
        state.embedder is not None
        and state.embedder.ready
        and state.reranker is not None
        and state.reranker.ready
    )


async def db_ready() -> bool:
    return state.engine is not None and await ping(state.engine)


async def redis_ready() -> bool:
    return state.redis is not None and bool(await state.redis.ping())


def get_deps() -> Deps:
    if state.retriever is None or state.repo is None:
        raise HTTPException(503, {"error": "not_ready", "detail": "kb is starting"})
    embedder = state.embedder if state.embedder is not None and state.embedder.ready else None
    reranker = state.reranker if state.reranker is not None and state.reranker.ready else None
    return Deps(state.retriever, state.repo, embedder, reranker, state.redis)


class EmbedRequest(BaseModel):
    texts: list[str] = Field(min_length=1, max_length=MAX_EMBED_TEXTS)
    kind: Literal["query", "passage"] = "passage"


class EmbedResponse(BaseModel):
    vectors: list[list[float]]
    model: str
    dim: int


class SourceCountsRequest(BaseModel):
    evidence_ids: list[str] = Field(default_factory=list, max_length=500)


class SourceCountsResponse(BaseModel):
    n_sources: int
    n_platforms: int
    card_ids: list[str]


router = APIRouter()


@router.post("/search", response_model=SearchResponse)
async def search_route(req: SearchRequest, deps: Deps = Depends(get_deps)) -> SearchResponse:
    try:
        return await cached_search(req, deps)
    except ModelsNotReady as e:
        raise HTTPException(503, {"error": "models_loading", "detail": str(e)}) from e


@router.post("/embed", response_model=EmbedResponse)
async def embed_route(req: EmbedRequest, deps: Deps = Depends(get_deps)) -> EmbedResponse:
    if deps.embedder is None:
        raise HTTPException(503, {"error": "models_loading", "detail": "embedder not loaded"})
    vecs = await asyncio.to_thread(deps.embedder.encode, req.texts, req.kind)
    return EmbedResponse(
        vectors=[[float(x) for x in row] for row in vecs],
        model=deps.embedder.name,
        dim=deps.embedder.dim,
    )


@router.get("/cards/{card_id}", response_model=IdeaCard)
async def card_route(card_id: str, deps: Deps = Depends(get_deps)) -> IdeaCard:
    card = await deps.repo.get_card(card_id)
    if card is None:
        raise HTTPException(404, {"error": "not_found", "detail": f"card {card_id} not found"})
    return card


@router.get("/evidence/{evidence_id}", response_model=EvidenceItem)
async def evidence_route(
    evidence_id: str,
    q: str | None = Query(default=None, max_length=2000),
    deps: Deps = Depends(get_deps),
) -> EvidenceItem:
    """One chunk as evidence. With `q`, the quote is the part of the chunk that best matches `q`
    (same rule as /search); without it, the longest run of whole sentences that fits."""
    item = await deps.repo.get_evidence(evidence_id, q)
    if item is None:
        raise HTTPException(
            404, {"error": "not_found", "detail": f"evidence {evidence_id} not found"}
        )
    return item


@router.get("/stats/coverage")
async def coverage_route(deps: Deps = Depends(get_deps)) -> dict[str, Any]:
    return await deps.repo.coverage()


@router.post("/features/source-counts", response_model=SourceCountsResponse)
async def source_counts_route(
    req: SourceCountsRequest, deps: Deps = Depends(get_deps)
) -> SourceCountsResponse:
    return SourceCountsResponse(**await deps.repo.source_counts(req.evidence_ids))


@router.get("/meta")
async def meta_route(deps: Deps = Depends(get_deps)) -> dict[str, str]:
    return {"index_version": await deps.repo.index_version()}


app = create_app(
    "kb",
    ready_checks={"models": models_ready, "db": db_ready, "redis": redis_ready},
    lifespan=lifespan,
)
app.include_router(router)
