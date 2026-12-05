"""Minimal service built with create_app(). Copy this folder to start a new service:

cp -r services/_template services/<name>
# rename "template" below, add routes, requirements and tests
"""

from common.app import create_app
from fastapi import APIRouter

router = APIRouter()


@router.get("/info")
async def info() -> dict[str, str]:
    return {"service": "template"}


app = create_app("template")
app.include_router(router)
