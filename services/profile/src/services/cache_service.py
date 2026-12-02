"""GET /cache/stats: Redis keyspace hit/miss counters, key counts per cache, and this process's
Prometheus cache counters (cache_hits_total / cache_misses_total from libs/common)."""

import logging
from typing import Any

from prometheus_client import Counter

from common.metrics import CACHE_HITS, CACHE_MISSES

log = logging.getLogger(__name__)

# cache name -> key pattern (02_SHARED_CONTRACTS §4)
KEY_PATTERNS: dict[str, str] = {
    "verdict": "verdict:*",
    "kb_search": "kb:search:*",
    "fetch": "fetch:*",
    "budget": "budget:*",
}
MAX_KEYS_COUNTED = 10_000


def counter_values(counter: Counter) -> dict[str, float]:
    """{label value of "cache": count} for a Counter with a single `cache` label."""
    out: dict[str, float] = {}
    for metric in counter.collect():
        for sample in metric.samples:
            if sample.name.endswith("_total"):
                out[sample.labels.get("cache", "")] = sample.value
    return out


def _rate(hits: float, misses: float) -> float | None:
    total = hits + misses
    return round(hits / total, 4) if total else None


class CacheStatsService:
    def __init__(self, redis) -> None:  # type: ignore[no-untyped-def]
        self.redis = redis

    async def _redis_stats(self) -> dict[str, Any]:
        try:
            info = await self.redis.info("stats")
        except Exception as e:  # stats must never fail the endpoint
            log.warning("redis INFO failed: %r", e)
            return {"available": False}
        hits = int(info.get("keyspace_hits", 0))
        misses = int(info.get("keyspace_misses", 0))
        keys: dict[str, int] = {}
        try:
            for name, pattern in KEY_PATTERNS.items():
                n = 0
                async for _ in self.redis.scan_iter(match=pattern, count=500):
                    n += 1
                    if n >= MAX_KEYS_COUNTED:
                        break
                keys[name] = n
        except Exception as e:
            log.warning("redis SCAN failed: %r", e)
        return {
            "available": True,
            "keyspace_hits": hits,
            "keyspace_misses": misses,
            "hit_rate": _rate(hits, misses),
            "keys": keys,
        }

    async def stats(self) -> dict[str, Any]:
        hits = counter_values(CACHE_HITS)
        misses = counter_values(CACHE_MISSES)
        caches = sorted(set(hits) | set(misses))
        process = {
            c: {
                "hits": hits.get(c, 0.0),
                "misses": misses.get(c, 0.0),
                "hit_rate": _rate(hits.get(c, 0.0), misses.get(c, 0.0)),
            }
            for c in caches
        }
        return {"redis": await self._redis_stats(), "process": process}
