"""Search with a Redis cache keyed by the request and the current index_version."""

import logging
import time
from dataclasses import dataclass
from typing import Any

from common.cache import TTL_SEARCH_S, get_json, search_key, set_json
from contracts import EvidenceItem, SearchRequest, SearchResponse

from .embedder import EmbedderLike
from .repo import Repo
from .reranker import RerankerLike
from .retrieval import Retriever, search

log = logging.getLogger(__name__)
CACHE_NAME = "kb_search"


@dataclass
class Deps:
    retriever: Retriever
    repo: Repo
    embedder: EmbedderLike | None
    reranker: RerankerLike | None
    redis: Any | None = None


async def cached_search(req: SearchRequest, deps: Deps) -> SearchResponse:
    start = time.perf_counter()
    index_version = await deps.repo.index_version()
    key = search_key(req.model_dump(mode="json"), index_version)

    if deps.redis is not None:
        try:
            cached = await get_json(deps.redis, key, CACHE_NAME)
        except Exception as e:  # the cache is an optimisation, never a failure
            log.warning("search cache read failed: %r", e)
            cached = None
        if cached is not None:
            return SearchResponse(
                items=[EvidenceItem.model_validate(i) for i in cached["items"]],
                took_ms=int((time.perf_counter() - start) * 1000),
                cache_hit=True,
                index_version=index_version,
            )

    items = await search(req, deps.retriever, deps.embedder, deps.reranker)
    response = SearchResponse(
        items=items,
        took_ms=int((time.perf_counter() - start) * 1000),
        cache_hit=False,
        index_version=index_version,
    )
    if deps.redis is not None:
        try:
            await set_json(
                deps.redis,
                key,
                {"items": [i.model_dump(mode="json") for i in items]},
                TTL_SEARCH_S,
            )
        except Exception as e:
            log.warning("search cache write failed: %r", e)
    return response
