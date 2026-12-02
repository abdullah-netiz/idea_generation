"""Outbound HTTP with timeout, retries, exponential back-off, Retry-After and a size cap."""

import asyncio
import email.utils
import logging
import time
from collections.abc import Awaitable, Callable, Mapping
from dataclasses import dataclass, field
from datetime import UTC
from typing import Any

import httpx

log = logging.getLogger(__name__)

RETRY_STATUS = frozenset({429, 500, 502, 503, 504})


class UpstreamError(Exception):
    """The upstream host could not be reached (after all retries)."""


@dataclass
class Upstream:
    status: int
    url: str
    content_type: str
    content: bytes
    headers: dict[str, str] = field(default_factory=dict)
    truncated: bool = False
    retries: int = 0

    def text(self) -> str:
        charset = None
        ctype = self.content_type.lower()
        if "charset=" in ctype:
            charset = ctype.split("charset=", 1)[1].split(";", 1)[0].strip().strip('"')
        try:
            return self.content.decode(charset or "utf-8", errors="replace")
        except LookupError:  # unknown charset name
            return self.content.decode("utf-8", errors="replace")


def parse_retry_after(value: str | None, now: float | None = None) -> float | None:
    """Retry-After as seconds (delta-seconds or HTTP-date), or None if absent / invalid."""
    if not value:
        return None
    value = value.strip()
    try:
        return max(0.0, float(value))
    except ValueError:
        pass
    try:
        when = email.utils.parsedate_to_datetime(value)
    except (TypeError, ValueError):
        return None
    if when.tzinfo is None:
        when = when.replace(tzinfo=UTC)
    current = now if now is not None else time.time()
    return max(0.0, when.timestamp() - current)


async def fetch_once(
    client: httpx.AsyncClient,
    method: str,
    url: str,
    *,
    headers: Mapping[str, str],
    json_body: Any = None,
    timeout: float,
    max_bytes: int,
) -> Upstream:
    async with client.stream(
        method,
        url,
        headers=dict(headers),
        json=json_body,
        timeout=timeout,
        follow_redirects=False,
    ) as resp:
        chunks: list[bytes] = []
        size = 0
        truncated = False
        async for chunk in resp.aiter_bytes():
            remaining = max_bytes - size
            if len(chunk) > remaining:
                chunks.append(chunk[:remaining])
                size += remaining
                truncated = True
                break
            chunks.append(chunk)
            size += len(chunk)
        return Upstream(
            status=resp.status_code,
            url=str(resp.url),
            content_type=resp.headers.get("content-type", ""),
            content=b"".join(chunks),
            headers={k.lower(): v for k, v in resp.headers.items()},
            truncated=truncated,
        )


async def fetch_with_retries(
    client: httpx.AsyncClient,
    method: str,
    url: str,
    *,
    headers: Mapping[str, str],
    json_body: Any = None,
    timeout: float,
    retries: int,
    backoff_s: float,
    max_retry_after_s: float,
    max_bytes: int,
    sleep: Callable[[float], Awaitable[None]] = asyncio.sleep,
) -> Upstream:
    """Retry on 429/5xx and transport errors with exponential back-off.

    A Retry-After header replaces the back-off delay (capped at max_retry_after_s).
    The last response is returned even if it is still a retryable status.
    """
    for attempt in range(retries + 1):
        last_attempt = attempt >= retries
        try:
            up = await fetch_once(
                client,
                method,
                url,
                headers=headers,
                json_body=json_body,
                timeout=timeout,
                max_bytes=max_bytes,
            )
        except httpx.TransportError as e:  # includes timeouts
            log.warning("%s %s failed (attempt %d): %s", method, url, attempt, type(e).__name__)
            if last_attempt:
                raise UpstreamError(f"{type(e).__name__} after {attempt + 1} attempts") from e
            await sleep(backoff_s * 2**attempt)
            continue
        if up.status in RETRY_STATUS and not last_attempt:
            retry_after = parse_retry_after(up.headers.get("retry-after"))
            delay = (
                min(retry_after, max_retry_after_s)
                if retry_after is not None
                else backoff_s * 2**attempt
            )
            log.info("%s %s -> %d, retrying in %.2fs", method, url, up.status, delay)
            await sleep(delay)
            continue
        up.retries = attempt
        return up
    raise UpstreamError("unreachable")  # pragma: no cover
