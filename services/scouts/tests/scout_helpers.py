"""respx helpers: answer M5 POST /fetch with recorded fixture JSON chosen by URL/params."""

import json
from collections.abc import Callable
from pathlib import Path
from typing import Any

import httpx

from common.http import ServiceClient

FIXTURES = Path(__file__).resolve().parent / "fixtures"
TOOLS_URL = "http://tools:8000"


def fixture(name: str) -> Any:
    return json.loads((FIXTURES / name).read_text(encoding="utf-8"))


def tools_client() -> ServiceClient:
    return ServiceClient(TOOLS_URL, retries=0, name="tools")


def m5_response(url: str, payload: Any, status: int = 200) -> httpx.Response:
    body = json.dumps(payload)
    return httpx.Response(
        200,
        json={
            "status": status,
            "url": url,
            "content_type": "application/json",
            "body": body,
            "from_cache": False,
            "sanitised": True,
            "removed_spans": 0,
            "bytes": len(body),
        },
    )


def tools_handler(
    route: Callable[[str, dict[str, Any]], Any], calls: list[dict[str, Any]] | None = None
) -> Callable[[httpx.Request], httpx.Response]:
    """route(url, params) -> payload, or an httpx.Response to return as-is."""

    def handler(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content)
        if calls is not None:
            calls.append(body)
        result = route(body["url"], body.get("params") or {})
        if isinstance(result, httpx.Response):
            return result
        return m5_response(body["url"], result)

    return handler
