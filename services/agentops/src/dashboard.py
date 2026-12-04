"""Dashboard numbers computed from trace records (pure functions).

Panels: cost per verdict, latency per agent p50/p95, cache hit rate, scorer fallbacks,
approvals, blocked injections, over-budget runs.

Conventions:
- latency per agent uses tool_call and llm_call steps (decisions/events are instantaneous).
- cache hit rate = share of tool_call + llm_call steps with cache_hit == true.
- scorer fallback = llm_call step whose agent contains "scorer" and whose model starts "hosted:".
- approval = decision step with tool "approval"; its output may be JSON {"decision": ...} or text.
- blocked injections = sum of "removed_spans" (int or list) in tool_call outputs that are M5
  /fetch response JSON, and/or injections_blocked_total scraped from tools /metrics.
- over-budget run = a run with any step whose error mentions "budget" (BudgetExceeded,
  429 budget_exceeded, ...).
"""

import math
from collections.abc import Mapping, Sequence
from typing import Any

from contracts import TraceRecord

from .aggregate import VERDICT_LABELS, final_verdict, parse_json_obj

TIMED_KINDS = ("tool_call", "llm_call")


def percentile(values: Sequence[float], q: float) -> float | None:
    """Linear-interpolated percentile, q in [0, 1]."""
    if not values:
        return None
    v = sorted(values)
    k = (len(v) - 1) * q
    lo = math.floor(k)
    hi = min(lo + 1, len(v) - 1)
    return v[lo] + (v[hi] - v[lo]) * (k - lo)


def removed_spans(record: TraceRecord) -> int:
    if record.kind != "tool_call":
        return 0
    obj = parse_json_obj(record.output)
    if not obj:
        return 0
    rs = obj.get("removed_spans")
    if isinstance(rs, bool):
        return 0
    if isinstance(rs, int):
        return max(rs, 0)
    if isinstance(rs, list):
        return len(rs)
    return 0


def parse_prom_counter(text: str, name: str) -> float | None:
    """Sum every sample of counter `name` in Prometheus text format; None if absent."""
    total, found = 0.0, False
    for line in text.splitlines():
        line = line.strip()
        if not line or line.startswith("#"):
            continue
        metric = line.split("{", 1)[0].split(" ", 1)[0]
        if metric != name:
            continue
        rest = line[line.rindex("}") + 1 :] if "}" in line else line[len(metric) :]
        parts = rest.split()
        if not parts:
            continue
        try:
            total += float(parts[0])
            found = True
        except ValueError:
            continue
    return total if found else None


def _approval_decision(record: TraceRecord) -> str:
    obj = parse_json_obj(record.output)
    if obj and isinstance(obj.get("decision"), str):
        return obj["decision"]
    text = record.output.strip().lower()
    return text.split()[0][:32] if text else "unknown"


def dashboard_data(
    runs: Mapping[str, Sequence[TraceRecord]], injections_from_metrics: float | None = None
) -> dict[str, Any]:
    run_costs_with_verdict: list[float] = []
    cost_by_verdict: dict[str, list[float]] = {label: [] for label in VERDICT_LABELS}
    latencies: dict[str, list[float]] = {}
    cache_hits = cache_total = 0
    fallbacks = 0
    approvals: dict[str, int] = {}
    injections_traces = 0
    over_budget: list[str] = []
    total_cost = 0.0
    total_steps = 0

    for run_id, records in runs.items():
        cost = sum(r.cost_usd for r in records)
        total_cost += cost
        total_steps += len(records)
        fv = final_verdict(records)
        if fv is not None:
            run_costs_with_verdict.append(cost)
            cost_by_verdict[fv[0]].append(cost)
        budget_hit = False
        for r in records:
            if r.kind in TIMED_KINDS:
                latencies.setdefault(r.agent, []).append(float(r.latency_ms))
                cache_total += 1
                cache_hits += 1 if r.cache_hit else 0
            if (
                r.kind == "llm_call"
                and "scorer" in r.agent
                and (r.model or "").startswith("hosted:")
            ):
                fallbacks += 1
            if r.kind == "decision" and r.tool == "approval":
                d = _approval_decision(r)
                approvals[d] = approvals.get(d, 0) + 1
            injections_traces += removed_spans(r)
            if r.error and "budget" in r.error.lower():
                budget_hit = True
        if budget_hit:
            over_budget.append(run_id)

    def _mean(xs: list[float]) -> float | None:
        return round(sum(xs) / len(xs), 6) if xs else None

    latency = {}
    for agent, xs in sorted(latencies.items()):
        p50, p95 = percentile(xs, 0.5), percentile(xs, 0.95)
        latency[agent] = {
            "n": len(xs),
            "p50_ms": round(p50, 1) if p50 is not None else None,
            "p95_ms": round(p95, 1) if p95 is not None else None,
        }
    injections_total = max(
        injections_traces, int(injections_from_metrics) if injections_from_metrics else 0
    )
    return {
        "runs": len(runs),
        "steps": total_steps,
        "total_cost_usd": round(total_cost, 6),
        "cost_per_verdict": {
            "mean_usd": _mean(run_costs_with_verdict),
            "runs_with_verdict": len(run_costs_with_verdict),
            "by_verdict": {k: _mean(v) for k, v in cost_by_verdict.items()},
            "verdict_counts": {k: len(v) for k, v in cost_by_verdict.items()},
        },
        "latency_per_agent": latency,
        "cache": {
            "hits": cache_hits,
            "total": cache_total,
            "hit_rate": round(cache_hits / cache_total, 4) if cache_total else None,
        },
        "scorer_fallbacks": fallbacks,
        "approvals": {"total": sum(approvals.values()), "by_decision": approvals},
        "blocked_injections": {
            "from_traces": injections_traces,
            "from_metrics": injections_from_metrics,
            "total": injections_total,
        },
        "over_budget_runs": {"count": len(over_budget), "run_ids": over_budget[:50]},
    }
