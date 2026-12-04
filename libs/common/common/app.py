"""create_app(): every service is built the same way.

    app = create_app("kb", ready_checks={"db": db_ready}, lifespan=lifespan)

Gives JSON logging, request/run id propagation, metrics, /health, /ready, /metrics and
problem-style JSON errors: {"error": ..., "detail": ..., "run_id": ...}.
"""

import logging
import time
import uuid
from collections.abc import Callable
from typing import Any

from fastapi import FastAPI, HTTPException, Request
from fastapi.encoders import jsonable_encoder
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse

from .health import ReadyCheck, health_router
from .logging import request_id_var, run_id_var, setup_logging
from .metrics import REQUEST_LATENCY, REQUESTS, metrics_router
from .settings import get_settings

log = logging.getLogger(__name__)


def create_app(
    name: str,
    *,
    ready_checks: dict[str, ReadyCheck] | None = None,
    lifespan: Callable[[FastAPI], Any] | None = None,
    version: str = "0.1.0",
) -> FastAPI:
    setup_logging(name, get_settings().log_level)
    app = FastAPI(title=name, version=version, lifespan=lifespan)

    @app.middleware("http")
    async def context_and_metrics(request: Request, call_next):  # type: ignore[no-untyped-def]
        rid = request.headers.get("X-Request-Id") or uuid.uuid4().hex
        t_req = request_id_var.set(rid)
        t_run = run_id_var.set(request.headers.get("X-Run-Id"))
        start = time.perf_counter()
        status = 500
        try:
            response = await call_next(request)
            status = response.status_code
            response.headers["X-Request-Id"] = rid
            return response
        finally:
            route = request.scope.get("route")
            path = getattr(route, "path", "unmatched")
            REQUESTS.labels(name, request.method, path, str(status)).inc()
            REQUEST_LATENCY.labels(name, path).observe(time.perf_counter() - start)
            request_id_var.reset(t_req)
            run_id_var.reset(t_run)

    @app.exception_handler(HTTPException)
    async def http_error(request: Request, exc: HTTPException) -> JSONResponse:
        detail = exc.detail
        body: dict[str, Any]
        if isinstance(detail, dict):
            body = {"error": detail.get("error", "error"), **detail}
        else:
            body = {"error": _code(exc.status_code), "detail": detail}
        body["run_id"] = run_id_var.get()
        return JSONResponse(
            jsonable_encoder(body), status_code=exc.status_code, headers=exc.headers
        )

    @app.exception_handler(RequestValidationError)
    async def validation_error(request: Request, exc: RequestValidationError) -> JSONResponse:
        return JSONResponse(
            {
                "error": "invalid_input",
                "detail": jsonable_encoder(exc.errors()),
                "run_id": run_id_var.get(),
            },
            status_code=422,
        )

    app.include_router(health_router(ready_checks))
    app.include_router(metrics_router())
    return app


def _code(status: int) -> str:
    return {
        400: "bad_request",
        401: "unauthorized",
        403: "forbidden",
        404: "not_found",
        409: "conflict",
        422: "invalid_input",
        429: "rate_limited",
    }.get(status, "error")
