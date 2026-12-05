"""Unit tests for the rate limiter, allow-list and Retry-After parsing."""

from datetime import UTC, datetime, timedelta
from email.utils import format_datetime

from src.allowlist import AllowList, host_of
from src.fetcher import parse_retry_after
from src.pipeline import effective_url
from src.ratelimit import RateLimiter


class FakeClock:
    def __init__(self) -> None:
        self.now = 1000.0
        self.slept: list[float] = []

    def __call__(self) -> float:
        return self.now

    async def sleep(self, s: float) -> None:
        self.slept.append(s)
        self.now += s


async def test_token_bucket_burst_then_refill(redis):
    clock = FakeClock()
    rl = RateLimiter(redis, clock=clock, sleep=clock.sleep)
    assert await rl.try_acquire("d", 1.0, 2) == 0.0
    assert await rl.try_acquire("d", 1.0, 2) == 0.0
    wait = await rl.try_acquire("d", 1.0, 2)
    assert 0.99 <= wait <= 1.0
    clock.now += 1.0
    assert await rl.try_acquire("d", 1.0, 2) == 0.0


async def test_acquire_waits_within_limit(redis):
    clock = FakeClock()
    rl = RateLimiter(redis, clock=clock, sleep=clock.sleep)
    assert (await rl.acquire("d", 2.0, 1, max_wait_s=2.0))[0] is True
    ok, _ = await rl.acquire("d", 2.0, 1, max_wait_s=2.0)  # needs 0.5 s
    assert ok is True
    assert clock.slept and abs(sum(clock.slept) - 0.5) < 1e-6


async def test_acquire_gives_up_when_wait_too_long(redis):
    clock = FakeClock()
    rl = RateLimiter(redis, clock=clock, sleep=clock.sleep)
    assert (await rl.acquire("d", 0.1, 1, max_wait_s=2.0))[0] is True
    ok, wait = await rl.acquire("d", 0.1, 1, max_wait_s=2.0)  # needs 10 s
    assert ok is False
    assert wait > 2.0
    assert clock.slept == []


async def test_buckets_are_per_domain(redis):
    clock = FakeClock()
    rl = RateLimiter(redis, clock=clock, sleep=clock.sleep)
    assert await rl.try_acquire("a", 0.1, 1) == 0.0
    assert await rl.try_acquire("b", 0.1, 1) == 0.0
    assert await rl.try_acquire("a", 0.1, 1) > 0


def test_allowlist_exact_hosts_only(allowlist: AllowList):
    assert allowlist.policy_for("https://api.github.com/x") is not None
    assert allowlist.policy_for("https://API.GITHUB.COM/x") is not None
    assert allowlist.policy_for("https://evil.api.github.com/x") is None
    assert allowlist.policy_for("https://api.github.com.evil.net/x") is None
    assert allowlist.policy_for("ftp://api.github.com/x") is None
    assert allowlist.policy_for("not a url") is None
    assert allowlist.settings.rate_wait_max_s == 0.05


def test_real_config_loads():
    real = AllowList.from_config()
    assert real.policy_for("https://api.groq.com/openai/v1/chat/completions").llm is True
    assert real.policy_for("https://www.ycombinator.com/companies").robots is True
    yc_oss = real.policy_for("https://yc-oss.github.io/api/companies/all.json")
    assert yc_oss is not None and yc_oss.max_bytes is not None and yc_oss.max_bytes >= 20_000_000
    assert real.settings.max_bytes > 0


def test_host_of():
    assert host_of("https://user@Example.com:8443/p") == "example.com"
    assert host_of("javascript:alert(1)") is None


def test_parse_retry_after():
    assert parse_retry_after(None) is None
    assert parse_retry_after("3") == 3.0
    assert parse_retry_after("garbage") is None
    future = datetime.now(UTC) + timedelta(seconds=30)
    secs = parse_retry_after(format_datetime(future, usegmt=True))
    assert secs is not None and 25 <= secs <= 31


def test_effective_url_sorts_and_merges_params():
    a = effective_url("https://h.com/s?x=1", {"b": "2", "a": "1"})
    b = effective_url("https://h.com/s?x=1", {"a": "1", "b": "2"})
    assert a == b
    assert "x=1" in a and "a=1" in a and "b=2" in a
    assert effective_url("https://h.com/s", {}) == "https://h.com/s"
