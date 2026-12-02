"""M7 Niche & Trend Analyst API.

GET  /niches                 niches with size, trend slope and status
GET  /niches/{id}/series     monthly launches / mentions
GET  /gaps?niche=&limit=     gaps (complaints no launched product answers)
POST /features               {idea_text, niche?, evidence_ids?} -> {features, most_similar_card}
Batch clustering: `python -m src.cluster`.
"""

import logging
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from functools import lru_cache
from typing import Any, Protocol

import numpy as np
from fastapi import APIRouter, Depends, FastAPI, HTTPException, Query
from pydantic import BaseModel, ConfigDict, Field

from common.app import create_app
from common.http import ServiceClient, ServiceError
from common.settings import get_settings

from .db import KbRepo, db_ready, dispose_engine, get_engine
from .features import compute_features

log = logging.getLogger(__name__)


class FeaturesRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    idea_text: str = Field(min_length=1, max_length=4000)
    niche: str | None = None
    evidence_ids: list[str] | None = None


class KbClient(Protocol):
    async def embed(self, text: str) -> np.ndarray: ...

    async def source_counts(self, evidence_ids: list[str]) -> tuple[int, int]: ...


class HttpKbClient:
    """M6 kb: POST /embed and POST /features/source-counts."""

    def __init__(self, client: ServiceClient) -> None:
        self.client = client

    async def embed(self, text: str) -> np.ndarray:
        r = await self.client.post_json("/embed", {"texts": [text], "kind": "passage"})
        return np.asarray(r["vectors"][0], dtype=float)

    async def source_counts(self, evidence_ids: list[str]) -> tuple[int, int]:
        r = await self.client.post_json("/features/source-counts",
                                        {"evidence_ids": evidence_ids})
        return int(r["n_sources"]), int(r["n_platforms"])


@lru_cache
def get_kb_client() -> KbClient:
    return HttpKbClient(ServiceClient(get_settings().kb_url, name="kb"))


def get_repo() -> KbRepo:
    return KbRepo(get_engine())


router = APIRouter()


@router.get("/niches")
async def niches(repo: KbRepo = Depends(get_repo)) -> list[dict[str, Any]]:
    return await repo.list_niches()


@router.get("/niches/{niche_id}/series")
async def niche_series(niche_id: str, repo: KbRepo = Depends(get_repo)) -> dict[str, Any]:
    if not await repo.niche_exists(niche_id):
        raise HTTPException(status_code=404, detail=f"niche {niche_id} not found")
    return {"niche_id": niche_id, "series": await repo.niche_series(niche_id)}


@router.get("/gaps")
async def gaps(
    niche: str | None = None,
    limit: int = Query(default=20, ge=1, le=200),
    repo: KbRepo = Depends(get_repo),
) -> list[dict[str, Any]]:
    return await repo.list_gaps(niche, limit)


@router.post("/features")
async def features(
    req: FeaturesRequest,
    repo: KbRepo = Depends(get_repo),
    kb: KbClient = Depends(get_kb_client),
) -> dict[str, Any]:
    try:
        q = await kb.embed(req.idea_text)
        counts = await kb.source_counts(req.evidence_ids) if req.evidence_ids else None
    except ServiceError as e:
        log.warning("kb call failed: %s", e)
        raise HTTPException(status_code=502, detail={"error": "upstream_error",
                                                     "detail": f"kb: {e.detail}"}) from e
    cards = await repo.near_cards(q)
    complaints = await repo.near_complaints(q)
    trends = await repo.niche_trends()
    result = compute_features(cards, complaints, trends, [], niche=req.niche,
                              source_counts=counts)
    matched = result["niche"]
    if matched:
        gap_cands = await repo.gaps_near(q, matched)
        result = compute_features(cards, complaints, trends, gap_cands, niche=matched,
                                  source_counts=counts)
    return {"features": result["features"], "most_similar_card": result["most_similar_card"]}


@asynccontextmanager
async def lifespan(_: FastAPI) -> AsyncIterator[None]:
    yield
    await dispose_engine()


app = create_app("analyst", ready_checks={"kb_db": db_ready}, lifespan=lifespan)
app.include_router(router)
