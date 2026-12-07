"""/health (process alive) and /ready (dependencies reachable) routes."""

import asyncio
import logging
from collections.abc import Awaitable, Callable

from fastapi import APIRouter
from fastapi.responses import JSONResponse

ReadyCheck = Callable[[], Awaitable[bool]]
log = logging.getLogger(__name__)


def health_router(ready_checks: dict[str, ReadyCheck] | None = None) -> APIRouter:
    checks = ready_checks or {}
    router = APIRouter()

    @router.get("/health", include_in_schema=False)
    async def health() -> dict[str, str]:
        return {"status": "ok"}

    @router.get("/ready", include_in_schema=False)
    async def ready() -> JSONResponse:
        results: dict[str, bool] = {}
        for name, check in checks.items():
            try:
                results[name] = bool(await asyncio.wait_for(check(), timeout=3))
            except Exception as e:  # a failing check means "not ready", never a crash
                log.warning("ready check %s failed: %r", name, e)
                results[name] = False
        ok = all(results.values())
        return JSONResponse(
            {"status": "ready" if ok else "not_ready", "checks": results},
            status_code=200 if ok else 503,
        )

    return router


def redis_check(redis_client) -> ReadyCheck:  # type: ignore[no-untyped-def]
    async def _check() -> bool:
        return bool(await redis_client.ping())

    return _check
