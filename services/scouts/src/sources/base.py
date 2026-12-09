"""RawItem schema, the Source protocol and the shared HTTP helper (everything goes via M5)."""

import asyncio
import json
import logging
import time
from collections.abc import AsyncIterator
from datetime import UTC, date, datetime
from typing import Any, Literal, Protocol

from common.http import ServiceClient, fetch_via_tools
from common.tracing import Tracer
from pydantic import BaseModel, ConfigDict, Field

log = logging.getLogger(__name__)

CardSource = Literal["hackernews", "github", "yc", "producthunt", "reddit", "devto"]
RawKind = Literal["launch", "product", "repo", "comment", "issue", "post"]


class RawItem(BaseModel):
    """One scraped record, written as a JSONL line to $DATA_DIR/raw/<source>/<date>.jsonl."""

    model_config = ConfigDict(extra="forbid")

    source: CardSource
    external_id: str
    url: str
    title: str
    text: str = ""
    published_at: str | None = None  # ISO date YYYY-MM-DD
    kind: RawKind
    parent_url: str | None = None
    points: int | None = None
    extra: dict[str, Any] = Field(default_factory=dict)


class Source(Protocol):
    name: str  # CLI / directory name: hn | github | yc | producthunt | reddit | devto

    def fetch(
        self, since: date | None, query: str | None, limit: int | None
    ) -> AsyncIterator[RawItem]: ...


class SourceError(RuntimeError):
    pass


def iso_date_from_ts(ts: float | int | None) -> str | None:
    if ts is None:
        return None
    try:
        return datetime.fromtimestamp(float(ts), tz=UTC).date().isoformat()
    except (ValueError, OverflowError, OSError):
        return None


def iso_date_from_str(value: str | None) -> str | None:
    """'2025-03-04T10:00:00Z' -> '2025-03-04'; anything unparsable -> None."""
    if not value:
        return None
    try:
        return date.fromisoformat(str(value)[:10]).isoformat()
    except ValueError:
        return None


class HttpSource:
    """Base class: JSON GET through M5 with a trace step and optional spacing between calls."""

    name = "base"
    card_source: CardSource = "hackernews"

    def __init__(
        self,
        tools: ServiceClient,
        config: dict[str, Any],
        *,
        run_id: str | None = None,
        tracer: Tracer | None = None,
        min_interval_s: float = 0.0,
    ) -> None:
        self.tools = tools
        self.config = config
        self.run_id = run_id
        self.agent = f"scout_{self.name}"
        self.tracer = tracer or Tracer(run_id, self.agent)
        self.min_interval_s = min_interval_s
        self._last_call = 0.0
        self.requests = 0

    async def _space_calls(self) -> None:
        if self.min_interval_s <= 0:
            return
        wait = self._last_call + self.min_interval_s - time.monotonic()
        if wait > 0:
            await asyncio.sleep(wait)
        self._last_call = time.monotonic()

    async def get_json(
        self,
        url: str,
        params: dict[str, Any] | None = None,
        headers: dict[str, str] | None = None,
        graphql: dict[str, Any] | None = None,
    ) -> Any:
        await self._space_calls()
        self.requests += 1
        shown = url + ("?" + "&".join(f"{k}={v}" for k, v in params.items()) if params else "")
        async with self.tracer.step("tool_call", tool="fetch", input=shown) as rec:
            resp = await fetch_via_tools(
                self.tools,
                url,
                kind="json",
                run_id=self.run_id,
                agent=self.agent,
                params={k: str(v) for k, v in (params or {}).items()},
                headers=headers,
                graphql=graphql,
            )
            status = int(resp.get("status", 200))
            rec.cache_hit = bool(resp.get("from_cache", False))
            rec.output = f"status={status} bytes={resp.get('bytes')}"
            if status >= 400:
                raise SourceError(f"{url} returned {status}")
            body = resp.get("body")
            if isinstance(body, str):
                return json.loads(body) if body.strip() else None
            return body

    def fetch(
        self, since: date | None, query: str | None, limit: int | None
    ) -> AsyncIterator[RawItem]:
        raise NotImplementedError
