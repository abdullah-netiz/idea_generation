"""M10 Scoring Model service: FastAPI wrapper around llama.cpp + hosted fallback."""

from __future__ import annotations

import httpx
from common.app import create_app
from contracts import DimensionScore, ScoreRequest
from fastapi import APIRouter, Header, HTTPException, Query

from .engine import llama_base_url, score_request, scorer_mode


async def backend_ready() -> bool:
    if scorer_mode() != "local":
        return True
    try:
        async with httpx.AsyncClient(timeout=2.0) as client:
            resp = await client.get(f"{llama_base_url()}/health")
            if resp.status_code == 404:
                # Ollama (GPU, local overlay) has no /health; its OpenAI API lists models.
                resp = await client.get(f"{llama_base_url()}/v1/models")
            return resp.status_code == 200
    except Exception:
        return False


router = APIRouter()


@router.post("/score", response_model=DimensionScore)
async def score_route(
    req: ScoreRequest,
    x_run_id: str | None = Header(default=None),
    run_id: str | None = Query(default=None),
) -> DimensionScore:
    try:
        return await score_request(req, run_id=run_id or x_run_id)
    except FileNotFoundError as exc:
        raise HTTPException(422, {"error": "unknown_rubric", "detail": str(exc)}) from exc
    except Exception as exc:
        raise HTTPException(502, {"error": "scorer_failed", "detail": str(exc)}) from exc


@router.get("/info")
async def info_route() -> dict[str, str]:
    return {"service": "scorer", "mode": scorer_mode()}


app = create_app("scorer", ready_checks={"backend": backend_ready})
app.include_router(router)
