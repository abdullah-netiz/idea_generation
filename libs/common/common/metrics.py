"""Prometheus metrics shared by all services. Exposed on GET /metrics."""

from fastapi import APIRouter, Response
from prometheus_client import (
    CONTENT_TYPE_LATEST,
    Counter,
    Histogram,
    generate_latest,
)

REQUESTS = Counter(
    "http_requests_total", "HTTP requests served", ["service", "method", "path", "status"]
)
REQUEST_LATENCY = Histogram(
    "http_request_duration_seconds", "HTTP request latency", ["service", "path"]
)
CACHE_HITS = Counter("cache_hits_total", "Cache hits", ["cache"])
CACHE_MISSES = Counter("cache_misses_total", "Cache misses", ["cache"])
AGENT_STEPS = Counter("agent_steps_total", "Traced agent steps", ["agent", "kind", "status"])
AGENT_LATENCY = Histogram(
    "agent_step_latency_seconds",
    "Latency of traced steps",
    ["agent", "kind"],
    buckets=(0.05, 0.1, 0.25, 0.5, 1, 2, 5, 10, 30, 60),
)
COST_USD = Counter("llm_cost_usd_total", "Money spent on model calls", ["agent", "model"])
TOKENS = Counter("llm_tokens_total", "Tokens used", ["agent", "direction"])
FALLBACKS = Counter("scorer_fallbacks_total", "Fallbacks from local to hosted model", ["reason"])
APPROVALS = Counter("approvals_total", "Approval prompts", ["decision"])
INJECTIONS_BLOCKED = Counter(
    "injections_blocked_total", "Instruction-like spans removed from fetched text", ["source"]
)
BUDGET_EXCEEDED = Counter("budget_exceeded_total", "Runs stopped or paused by budget", ["kind"])


def metrics_router() -> APIRouter:
    router = APIRouter()

    @router.get("/metrics", include_in_schema=False)
    def metrics() -> Response:
        return Response(generate_latest(), media_type=CONTENT_TYPE_LATEST)

    return router
