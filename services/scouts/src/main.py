"""M4 Scouts service: on-demand scouting (POST /scout) and source status (GET /status)."""

import logging
import os
from datetime import date
from typing import Any

from fastapi import APIRouter, HTTPException
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field

from common.app import create_app

from . import runner
from .runner import StatusStore, data_dir
from .sources import SOURCE_CLASSES

log = logging.getLogger(__name__)
status_store = StatusStore()


class ScoutRequest(BaseModel):
    source: str
    query: str | None = Field(default=None, max_length=200)
    run_id: str | None = None
    limit: int | None = Field(default=50, ge=1, le=2000)
    since: date | None = None


class ScoutResponse(BaseModel):
    source: str
    fetched: int
    written: int
    errors: int


router = APIRouter()


@router.post("/scout", response_model=ScoutResponse)
async def scout(req: ScoutRequest) -> ScoutResponse:
    if req.source != "all" and req.source not in SOURCE_CLASSES:
        raise HTTPException(
            422,
            {"error": "invalid_input", "detail": f"unknown source {req.source!r}"},
        )
    results = await runner.run(
        req.source,
        since=req.since,
        query=req.query,
        limit=req.limit,
        run_id=req.run_id,
        status=status_store,
    )
    return ScoutResponse(
        source=req.source,
        fetched=sum(r.fetched for r in results),
        written=sum(r.written for r in results),
        errors=sum(r.errors for r in results),
    )


@router.get("/status")
async def status() -> dict[str, Any]:
    return {"sources": status_store.snapshot(), "degraded": status_store.degraded()}


def _data_dir_writable() -> bool:
    d = data_dir()
    try:
        d.mkdir(parents=True, exist_ok=True)
    except OSError:
        return False
    return os.access(d, os.W_OK)


app = create_app("scouts")
# Replace the generic /ready with one that also reports degraded sources (ready stays true).
app.router.routes = [r for r in app.router.routes if getattr(r, "path", None) != "/ready"]


@app.get("/ready", include_in_schema=False)
async def ready() -> JSONResponse:
    checks = {"data_dir": _data_dir_writable()}
    ok = all(checks.values())
    return JSONResponse(
        {
            "status": "ready" if ok else "not_ready",
            "checks": checks,
            "detail": {"degraded": status_store.degraded(), "sources": status_store.snapshot()},
        },
        status_code=200 if ok else 503,
    )


app.include_router(router)
