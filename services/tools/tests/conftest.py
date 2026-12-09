import os

# Unit tests never post traces over the network.
os.environ.setdefault("TRACE_SINK", "stdout")
os.environ.setdefault("SCOUT_USER_AGENT", "idea-gen-test/0.1")

import fakeredis  # noqa: E402
import fakeredis.aioredis  # noqa: E402
import pytest  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402
from src.allowlist import AllowList  # noqa: E402
from src.main import app, get_allowlist, get_redis  # noqa: E402

TEST_CONFIG = {
    "domains": {
        "example.com": {"rate_per_s": 100, "burst": 100, "robots": True},
        "api.github.com": {"rate_per_s": 100, "burst": 100, "robots": False},
        "api.producthunt.com": {"rate_per_s": 100, "burst": 100, "robots": False, "graphql": True},
        "oauth.reddit.com": {"rate_per_s": 100, "burst": 100, "robots": False},
        "slow.example.org": {"rate_per_s": 0.01, "burst": 1, "robots": False},
        "api.groq.com": {"rate_per_s": 100, "burst": 100, "robots": False, "llm": True},
    },
    "fetch": {
        "timeout_s": 5,
        "llm_timeout_s": 5,
        "retries": 2,
        "backoff_s": 0.01,
        "max_retry_after_s": 0.05,
        "max_bytes": 100_000,
        "rate_wait_max_s": 0.05,
        "cache_ttl_s": 60,
        "robots_ttl_s": 60,
    },
}


@pytest.fixture
def server():
    return fakeredis.FakeServer()


@pytest.fixture
def sync_redis(server):
    """Synchronous view of the same fake Redis (to seed data from sync tests)."""
    return fakeredis.FakeRedis(server=server, decode_responses=True)


@pytest.fixture
def redis(server):
    return fakeredis.aioredis.FakeRedis(server=server, decode_responses=True)


@pytest.fixture
def allowlist():
    return AllowList.from_dict(TEST_CONFIG)


@pytest.fixture
def client(redis, allowlist):
    app.dependency_overrides[get_redis] = lambda: redis
    app.dependency_overrides[get_allowlist] = lambda: allowlist
    try:
        with TestClient(app) as c:
            yield c
    finally:
        app.dependency_overrides.clear()
