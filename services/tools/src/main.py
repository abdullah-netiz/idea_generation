"""M5 Tool Layer: the only service allowed to reach the internet.

POST /fetch  {url, kind, run_id?, agent?, params?, headers?, llm_payload?}
  -> {status, url, content_type, body, from_cache, sanitised, removed_spans, bytes}
Errors: 403 domain_not_allowed | robots_disallowed, 429 budget_exceeded | rate_limited,
        502 upstream_error.
"""

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from functools import lru_cache

import httpx
from fastapi import APIRouter, Depends, FastAPI, HTTPException, Request

from common.app import create_app
from common.cache import get_redis as _shared_redis

from .allowlist import AllowList
from .pipeline import FetchPipeline, ToolError
from .schemas import FetchRequest, FetchResponse

router = APIRouter()


def get_redis():  # type: ignore[no-untyped-def]
    """Redis client dependency (overridden with fakeredis in tests)."""
    return _shared_redis()


@lru_cache
def _allowlist() -> AllowList:
    return AllowList.from_config()


def get_allowlist() -> AllowList:
    return _allowlist()


async def get_http_client(request: Request) -> AsyncIterator[httpx.AsyncClient]:
    client = getattr(request.app.state, "http", None)
    if client is not None:
        yield client
        return
    async with httpx.AsyncClient(follow_redirects=False) as fallback:  # lifespan not run
        yield fallback


def get_pipeline(
    redis=Depends(get_redis),  # type: ignore[no-untyped-def]
    http: httpx.AsyncClient = Depends(get_http_client),
    allowlist: AllowList = Depends(get_allowlist),
) -> FetchPipeline:
    return FetchPipeline(redis, http, allowlist)


@router.post("/fetch", response_model=FetchResponse)
async def fetch(
    req: FetchRequest, pipeline: FetchPipeline = Depends(get_pipeline)
) -> FetchResponse:
    try:
        return await pipeline.run(req)
    except ToolError as e:
        raise HTTPException(
            status_code=e.status,
            detail={"error": e.error, "detail": e.detail},
            headers=e.headers,
        ) from e


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncIterator[None]:
    app.state.http = httpx.AsyncClient(
        follow_redirects=False,
        limits=httpx.Limits(max_connections=50, max_keepalive_connections=10),
    )
    try:
        yield
    finally:
        await app.state.http.aclose()
        app.state.http = None


async def redis_ready() -> bool:
    provider = app.dependency_overrides.get(get_redis, get_redis)
    return bool(await provider().ping())


app = create_app("tools", ready_checks={"redis": redis_ready}, lifespan=lifespan)
app.include_router(router)
