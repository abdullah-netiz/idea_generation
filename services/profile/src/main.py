"""M2 Profile, Session & Cache service (layered: api routes -> services -> repositories).

Internal API used by the gateway (M1), orchestrator (M3) and agentops (M13). Owns the app
database schema (alembic, run `alembic -c /app/alembic.ini upgrade head` before start).
"""

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse

from common.app import create_app
from common.logging import run_id_var

from .api import routes_ideas, routes_misc, routes_profiles, routes_runs, routes_users
from .db.session import db_ready, dispose_engine
from .services.errors import ServiceError


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncIterator[None]:
    try:
        yield
    finally:
        await dispose_engine()


app = create_app("profile", ready_checks={"db": db_ready}, lifespan=lifespan)


@app.exception_handler(ServiceError)
async def service_error(request: Request, exc: ServiceError) -> JSONResponse:
    return JSONResponse(
        {"error": exc.code, "detail": exc.detail, "run_id": run_id_var.get()},
        status_code=exc.status_code,
    )


for _router in (
    routes_users.router,
    routes_profiles.router,
    routes_ideas.router,
    routes_runs.router,
    routes_misc.router,
):
    app.include_router(_router)
