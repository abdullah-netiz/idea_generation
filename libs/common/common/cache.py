"""Redis cache helpers and key builders (02_SHARED_CONTRACTS §4).

Every verdict key contains the profile version and the rubric/engine/weights versions, so a
rule change or a profile edit can never return an old answer (Guide §12).
"""

import hashlib
import json
from functools import lru_cache
from typing import Any

import redis.asyncio as aioredis

from .metrics import CACHE_HITS, CACHE_MISSES
from .settings import get_settings

TTL_VERDICT_S = 24 * 3600
TTL_SEARCH_S = 3600
TTL_FETCH_S = 6 * 3600
TTL_EVENTS_S = 7 * 24 * 3600


def sha1(text: str) -> str:
    return hashlib.sha1(text.encode("utf-8")).hexdigest()


def normalise_idea(text: str) -> str:
    return " ".join(text.lower().split())


def profile_fingerprint(profile: dict[str, Any] | None) -> str:
    """Short hash of the profile fields that change a verdict (not user_id / profile_version).

    Two requests with the same user and profile_version can still carry different profiles
    (the evaluation job sends every labelled idea as one user), so cache keys use this.
    """
    if not profile:
        return "none"
    fields = {k: v for k, v in profile.items() if k not in ("user_id", "profile_version")}
    return sha1(json.dumps(fields, sort_keys=True, default=str))[:12]


def verdict_key(
    idea_text: str,
    profile_id: str,
    profile_version: int,
    rubrics_version: str,
    engine_version: str,
    weights_version: str,
    profile_fp: str = "",
) -> str:
    key = (
        f"verdict:{sha1(normalise_idea(idea_text))[:16]}:{profile_id}:{profile_version}:"
        f"{rubrics_version}:{engine_version}:{weights_version}"
    )
    return f"{key}:{profile_fp}" if profile_fp else key


def search_key(request: dict[str, Any], index_version: str) -> str:
    canonical = json.dumps(request, sort_keys=True, default=str)
    return f"kb:search:{sha1(canonical)}:{index_version}"


def fetch_key(url: str) -> str:
    return f"fetch:{sha1(url)}"


def events_list_key(run_id: str) -> str:
    return f"run:{run_id}:events"


def events_channel(run_id: str) -> str:
    return f"run:{run_id}"


def budget_key(run_id: str) -> str:
    return f"budget:{run_id}"


@lru_cache
def get_redis(url: str | None = None) -> aioredis.Redis:
    return aioredis.from_url(url or get_settings().redis_url, decode_responses=True)


async def get_json(redis: aioredis.Redis, key: str, cache: str) -> Any | None:
    raw = await redis.get(key)
    if raw is None:
        CACHE_MISSES.labels(cache).inc()
        return None
    CACHE_HITS.labels(cache).inc()
    return json.loads(raw)


async def set_json(redis: aioredis.Redis, key: str, value: Any, ttl_s: int) -> None:
    await redis.set(key, json.dumps(value, default=str), ex=ttl_s)
