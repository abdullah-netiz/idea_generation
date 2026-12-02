"""M5-specific Prometheus metrics (shared ones such as INJECTIONS_BLOCKED live in common)."""

from prometheus_client import Counter, Histogram

FETCH_REQUESTS = Counter(
    "fetch_requests_total", "Outbound fetch requests handled by M5", ["domain", "status"]
)
FETCH_LATENCY = Histogram(
    "fetch_latency_seconds",
    "End-to-end latency of M5 /fetch (including cache, robots and rate-limit waits)",
    ["domain"],
    buckets=(0.01, 0.05, 0.1, 0.25, 0.5, 1, 2, 5, 10, 30, 60),
)
