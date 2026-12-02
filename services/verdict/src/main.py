"""M11 Verdict Engine API.

POST /verdict          VerdictRequest -> Verdict
POST /whatif           WhatIfRequest  -> Verdict (explicit changes applied, or search filled)
POST /sensitivity      VerdictRequest -> {runs, flipped, flips}
POST /challenge-apply  VerdictRequest (with accepted_objections) -> Verdict
GET  /config           the loaded config/verdict.yaml
"""

import logging
from collections.abc import Callable
from functools import lru_cache
from typing import Any, TypeVar

from fastapi import APIRouter, Depends, HTTPException

from common.app import create_app
from common.config import load_config
from contracts import Verdict, VerdictRequest, WhatIfRequest

from .engine import EngineConfig, EngineInputError, decide, decide_whatif, sensitivity_report

log = logging.getLogger(__name__)
T = TypeVar("T")


@lru_cache
def get_engine_config() -> EngineConfig:
    return EngineConfig.from_dict(load_config("verdict"))


def _run(fn: Callable[[], T]) -> T:
    try:
        return fn()
    except EngineInputError as e:
        raise HTTPException(
            status_code=422, detail={"error": "invalid_input", "detail": str(e)}
        ) from e


router = APIRouter()


@router.post("/verdict", response_model=Verdict)
def verdict(req: VerdictRequest, cfg: EngineConfig = Depends(get_engine_config)) -> Verdict:
    v = _run(lambda: decide(req, cfg))
    log.info("verdict %s idea=%s v=%s score=%s", v.verdict, v.idea_id, v.version, v.score)
    return v


@router.post("/whatif", response_model=Verdict)
def whatif(req: WhatIfRequest, cfg: EngineConfig = Depends(get_engine_config)) -> Verdict:
    return _run(lambda: decide_whatif(req, cfg))


@router.post("/sensitivity")
def sensitivity(
    req: VerdictRequest, cfg: EngineConfig = Depends(get_engine_config)
) -> dict[str, Any]:
    r = _run(lambda: sensitivity_report(req, cfg))
    return {"runs": r.runs, "flipped": r.flipped, "flips": list(r.flips)}


@router.post("/challenge-apply", response_model=Verdict)
def challenge_apply(
    req: VerdictRequest, cfg: EngineConfig = Depends(get_engine_config)
) -> Verdict:
    return _run(lambda: decide(req, cfg))


@router.get("/config")
def config(cfg: EngineConfig = Depends(get_engine_config)) -> dict[str, Any]:
    return cfg.to_dict()


async def _config_ready() -> bool:
    get_engine_config()
    return True


app = create_app("verdict", ready_checks={"config": _config_ready})
app.include_router(router)
