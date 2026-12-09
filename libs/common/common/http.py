"""HTTP client for calls between services (never for the internet: that goes through M5)."""

import asyncio
import logging
import uuid
from typing import Any

import httpx

from .logging import request_id_var, run_id_var
from .settings import get_settings

log = logging.getLogger(__name__)
RETRY_STATUS = {502, 503, 504}


class ServiceError(Exception):
    def __init__(self, service: str, status: int | None, detail: str) -> None:
        super().__init__(f"{service} -> {status}: {detail}")
        self.service = service
        self.status = status
        self.detail = detail


class ServiceClient:
    """Async JSON client with timeout, retries on 5xx/network errors and id propagation."""

    def __init__(
        self,
        base_url: str,
        *,
        timeout: float | None = None,
        retries: int | None = None,
        transport: httpx.AsyncBaseTransport | None = None,
        name: str | None = None,
    ) -> None:
        s = get_settings()
        self.base_url = base_url.rstrip("/")
        self.name = name or self.base_url
        self.retries = s.http_retries if retries is None else retries
        self._client = httpx.AsyncClient(
            base_url=self.base_url,
            timeout=timeout or s.http_timeout_s,
            transport=transport,
        )

    def _headers(self, extra: dict[str, str] | None) -> dict[str, str]:
        h = {"X-Request-Id": request_id_var.get() or uuid.uuid4().hex}
        if run_id := run_id_var.get():
            h["X-Run-Id"] = run_id
        if extra:
            h.update(extra)
        return h

    async def request(
        self,
        method: str,
        path: str,
        *,
        json: Any = None,
        params: dict[str, Any] | None = None,
        headers: dict[str, str] | None = None,
    ) -> httpx.Response:
        last_exc: Exception | None = None
        for attempt in range(self.retries + 1):
            try:
                resp = await self._client.request(
                    method, path, json=json, params=params, headers=self._headers(headers)
                )
                if resp.status_code in RETRY_STATUS and attempt < self.retries:
                    await asyncio.sleep(0.2 * 2**attempt)
                    continue
                return resp
            except (httpx.TransportError, httpx.TimeoutException) as e:
                last_exc = e
                log.warning("%s %s%s failed (attempt %d): %r", method, self.name, path, attempt, e)
                if attempt < self.retries:
                    await asyncio.sleep(0.2 * 2**attempt)
        raise ServiceError(self.name, None, repr(last_exc))

    async def get_json(self, path: str, **kw: Any) -> Any:
        resp = await self.request("GET", path, **kw)
        return self._json_or_raise(resp, path)

    async def post_json(self, path: str, body: Any = None, **kw: Any) -> Any:
        resp = await self.request("POST", path, json=body, **kw)
        return self._json_or_raise(resp, path)

    async def put_json(self, path: str, body: Any = None, **kw: Any) -> Any:
        resp = await self.request("PUT", path, json=body, **kw)
        return self._json_or_raise(resp, path)

    async def patch_json(self, path: str, body: Any = None, **kw: Any) -> Any:
        resp = await self.request("PATCH", path, json=body, **kw)
        return self._json_or_raise(resp, path)

    def _json_or_raise(self, resp: httpx.Response, path: str) -> Any:
        if resp.status_code >= 400:
            raise ServiceError(self.name, resp.status_code, resp.text[:500])
        if not resp.content:
            return None
        return resp.json()

    async def aclose(self) -> None:
        await self._client.aclose()


async def fetch_via_tools(
    tools: ServiceClient,
    url: str,
    *,
    kind: str = "json",
    run_id: str | None = None,
    agent: str = "unknown",
    params: dict[str, Any] | None = None,
    headers: dict[str, str] | None = None,
    graphql: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Ask M5 to fetch an external URL. Returns M5's /fetch response body as a dict.

    Raises ServiceError for 4xx/5xx (e.g. 403 domain_not_allowed, 429 budget_exceeded).
    """
    body = {
        "url": url,
        "kind": kind,
        "run_id": run_id,
        "agent": agent,
        "params": params or {},
        "headers": headers or {},
    }
    if graphql is not None:  # GraphQL read query, POSTed by M5 (hosts with graphql: true only)
        body["graphql"] = graphql
    result: dict[str, Any] = await tools.post_json("/fetch", body)
    return result
