"""Prometheus gauges mirroring the dashboard panels (exposed on the normal GET /metrics)."""

from typing import Any

from prometheus_client import Gauge

RUNS = Gauge("agentops_runs", "Runs with traces (dashboard window)")
COST_PER_VERDICT = Gauge("agentops_cost_per_verdict_usd", "Mean cost of runs with a verdict")
AGENT_LATENCY_MS = Gauge(
    "agentops_agent_latency_ms", "Per-agent step latency from traces", ["agent", "quantile"]
)
CACHE_HIT_RATE = Gauge("agentops_cache_hit_rate", "Share of traced calls served from cache")
SCORER_FALLBACKS = Gauge("agentops_scorer_fallbacks", "Scorer calls that fell back to hosted LLM")
APPROVALS = Gauge("agentops_approvals", "Approval decisions recorded in traces", ["decision"])
BLOCKED_INJECTIONS = Gauge("agentops_blocked_injections", "Instruction-like spans removed")
OVER_BUDGET_RUNS = Gauge("agentops_over_budget_runs", "Runs that hit a budget limit")


def update_gauges(data: dict[str, Any]) -> None:
    RUNS.set(data["runs"])
    COST_PER_VERDICT.set(data["cost_per_verdict"]["mean_usd"] or 0.0)
    AGENT_LATENCY_MS.clear()
    for agent, v in data["latency_per_agent"].items():
        if v["p50_ms"] is not None:
            AGENT_LATENCY_MS.labels(agent, "0.5").set(v["p50_ms"])
        if v["p95_ms"] is not None:
            AGENT_LATENCY_MS.labels(agent, "0.95").set(v["p95_ms"])
    CACHE_HIT_RATE.set(data["cache"]["hit_rate"] or 0.0)
    SCORER_FALLBACKS.set(data["scorer_fallbacks"])
    APPROVALS.clear()
    for decision, n in data["approvals"]["by_decision"].items():
        APPROVALS.labels(decision).set(n)
    BLOCKED_INJECTIONS.set(data["blocked_injections"]["total"])
    OVER_BUDGET_RUNS.set(data["over_budget_runs"]["count"])
