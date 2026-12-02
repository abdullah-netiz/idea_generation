"""robots.txt checks for hosts marked `robots: true` in config/tools.yaml.

The robots.txt text is fetched once per host and kept in Redis for `robots_ttl_s`.
If robots.txt cannot be fetched (network error, 4xx, 5xx) the host is treated as allowing
everything, so a flaky robots.txt never blocks a scout.
"""

import logging
from urllib.parse import urlsplit
from urllib.robotparser import RobotFileParser

import httpx

log = logging.getLogger(__name__)

MAX_ROBOTS_CHARS = 500_000


def robots_key(netloc: str) -> str:
    return f"robots:{netloc.lower()}"


class RobotsChecker:
    def __init__(
        self,
        redis,  # type: ignore[no-untyped-def]
        client: httpx.AsyncClient,
        *,
        user_agent: str,
        ttl_s: int,
        timeout_s: float = 10.0,
    ) -> None:
        self.redis = redis
        self.client = client
        self.user_agent = user_agent
        self.ttl_s = ttl_s
        self.timeout_s = timeout_s

    async def robots_text(self, url: str) -> str:
        parts = urlsplit(url)
        key = robots_key(parts.netloc)
        cached = await self.redis.get(key)
        if cached is not None:
            return str(cached)
        text = await self._download(f"{parts.scheme}://{parts.netloc}/robots.txt")
        await self.redis.set(key, text, ex=self.ttl_s)
        return text

    async def _download(self, robots_url: str) -> str:
        try:
            resp = await self.client.get(
                robots_url,
                headers={"User-Agent": self.user_agent},
                timeout=self.timeout_s,
                follow_redirects=False,
            )
        except httpx.HTTPError as e:
            log.info("robots.txt fetch failed for %s: %r (allowing)", robots_url, e)
            return ""
        if resp.status_code != 200:
            return ""  # missing / unavailable robots.txt -> everything allowed
        return resp.text[:MAX_ROBOTS_CHARS]

    async def allowed(self, url: str) -> bool:
        text = await self.robots_text(url)
        parser = RobotFileParser()
        parser.parse(text.splitlines())
        return parser.can_fetch(self.user_agent, url)
