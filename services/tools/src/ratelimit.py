"""Per-domain token bucket stored in Redis (shared by every tools replica).

State lives in the hash `ratelimit:<domain>` = {tokens, ts}. The refill is computed in Python
(no Lua, so it also runs on fakeredis). Two replicas racing on the same bucket can, in the
worst case, both take the last token; for polite crawling of a handful of hosts that is
acceptable and much simpler than a WATCH/MULTI loop.
"""

import asyncio
import time
from collections.abc import Awaitable, Callable

BUCKET_TTL_S = 3600


def bucket_key(domain: str) -> str:
    return f"ratelimit:{domain}"


class RateLimiter:
    def __init__(
        self,
        redis,  # type: ignore[no-untyped-def]
        *,
        clock: Callable[[], float] = time.time,
        sleep: Callable[[float], Awaitable[None]] = asyncio.sleep,
    ) -> None:
        self.redis = redis
        self.clock = clock
        self.sleep = sleep

    async def try_acquire(self, domain: str, rate_per_s: float, burst: int) -> float:
        """Take one token if available. Returns 0.0 on success, else seconds until one is."""
        key = bucket_key(domain)
        now = self.clock()
        raw = await self.redis.hgetall(key)
        tokens = float(raw.get("tokens", burst)) if raw else float(burst)
        last = float(raw.get("ts", now)) if raw else now
        tokens = min(float(burst), tokens + max(0.0, now - last) * rate_per_s)
        if tokens >= 1.0:
            tokens -= 1.0
            wait = 0.0
        else:
            wait = (1.0 - tokens) / rate_per_s if rate_per_s > 0 else float("inf")
        await self.redis.hset(key, mapping={"tokens": f"{tokens:.6f}", "ts": f"{now:.6f}"})
        await self.redis.expire(key, BUCKET_TTL_S)
        return wait

    async def acquire(
        self, domain: str, rate_per_s: float, burst: int, max_wait_s: float
    ) -> tuple[bool, float]:
        """Wait (at most max_wait_s in total) for a token. Returns (acquired, next_wait_s)."""
        waited = 0.0
        while True:
            wait = await self.try_acquire(domain, rate_per_s, burst)
            if wait <= 0:
                return True, 0.0
            if waited + wait > max_wait_s:
                return False, wait
            await self.sleep(wait)
            waited += wait
