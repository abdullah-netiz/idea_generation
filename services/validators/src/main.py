"""M9 Validation Agents service: runs 4 parallel scorers with strict evidence rule."""

from __future__ import annotations

from typing import Any

from common.app import create_app
from contracts import StudentProfile
from fastapi import APIRouter, Header
from pydantic import BaseModel

from .orchestrate import score_all_dimensions


class ScoreAllRequest(BaseModel):
    run_id: str | None = None
    idea: str
    profile: StudentProfile


router = APIRouter()


@router.post("/score-all")
async def score_all_route(
    req: ScoreAllRequest,
    x_run_id: str | None = Header(default=None),
) -> dict[str, Any]:
    return await score_all_dimensions(
        run_id=req.run_id or x_run_id,
        idea=req.idea,
        profile=req.profile,
    )


app = create_app("validators")
app.include_router(router)
