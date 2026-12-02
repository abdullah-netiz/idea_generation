from common.metrics import CACHE_HITS, CACHE_MISSES
from src.services.cache_service import CacheStatsService, counter_values


class StubRedis:
    def __init__(self, keys: list[str], fail: bool = False) -> None:
        self.keys = keys
        self.fail = fail

    async def info(self, section: str) -> dict:
        if self.fail:
            raise ConnectionError("down")
        assert section == "stats"
        return {"keyspace_hits": 30, "keyspace_misses": 10}

    async def scan_iter(self, match: str, count: int = 10):
        prefix = match.rstrip("*")
        for k in self.keys:
            if k.startswith(prefix):
                yield k


async def test_stats_reads_redis_and_counters():
    CACHE_HITS.labels("verdict_unit").inc(3)
    CACHE_MISSES.labels("verdict_unit").inc(1)
    svc = CacheStatsService(StubRedis(["verdict:a:1", "verdict:b:2", "fetch:x", "kb:search:q:v1"]))
    out = await svc.stats()
    assert out["redis"]["keyspace_hits"] == 30
    assert out["redis"]["hit_rate"] == 0.75
    assert out["redis"]["keys"] == {"verdict": 2, "kb_search": 1, "fetch": 1, "budget": 0}
    unit = out["process"]["verdict_unit"]
    assert unit["hits"] >= 3 and unit["misses"] >= 1


async def test_stats_survive_redis_failure():
    out = await CacheStatsService(StubRedis([], fail=True)).stats()
    assert out["redis"] == {"available": False}


def test_counter_values_only_totals():
    CACHE_HITS.labels("only_totals").inc()
    values = counter_values(CACHE_HITS)
    assert values["only_totals"] >= 1
