"""Pure functions over trace records: run summary, step tree, cost breakdown, final verdict.

Final-verdict convention (used by the dashboard, the drift report and run status):
the orchestrator records the final verdict as a *decision* step, e.g.

    await Tracer(run_id, "verdict").event("final_verdict", output=json.dumps({"verdict": "GO"}))

i.e. kind == "decision", tool == "final_verdict" (agent "verdict"), output = JSON object with a
"verdict" key holding one of GO | PIVOT | NO-GO | INSUFFICIENT_EVIDENCE. A decision step from
agent "verdict" whose output carries such a JSON object is also accepted.
"""

import json
from collections.abc import Iterable, Sequence
from datetime import UTC, datetime
from typing import Any

from contracts import TraceRecord

VERDICT_LABELS: tuple[str, ...] = ("GO", "PIVOT", "NO-GO", "INSUFFICIENT_EVIDENCE")
FINAL_VERDICT_TOOL = "final_verdict"
VERDICT_AGENT = "verdict"


def parse_json_obj(text: str | None) -> dict[str, Any] | None:
    """Parse text as a JSON object; None when it is not one."""
    if not text:
        return None
    try:
        data = json.loads(text)
    except (json.JSONDecodeError, TypeError, ValueError):
        return None
    return data if isinstance(data, dict) else None


def epoch_ms(ts: datetime) -> float:
    if ts.tzinfo is None:
        ts = ts.replace(tzinfo=UTC)
    return ts.timestamp() * 1000.0


def verdict_of(record: TraceRecord) -> str | None:
    """The verdict label carried by a final-verdict decision step, else None."""
    if record.kind != "decision":
        return None
    if record.tool != FINAL_VERDICT_TOOL and record.agent != VERDICT_AGENT:
        return None
    obj = parse_json_obj(record.output)
    if obj is None:
        return None
    label = obj.get("verdict")
    return label if label in VERDICT_LABELS else None


def final_verdict(records: Iterable[TraceRecord]) -> tuple[str, datetime] | None:
    """Last final-verdict decision of a run: (label, ts)."""
    found: tuple[str, datetime] | None = None
    for r in records:
        label = verdict_of(r)
        if label is not None:
            found = (label, r.ts)
    return found


def run_span_ms(records: Sequence[TraceRecord]) -> int:
    """Wall-clock span of a run: earliest step start (ts - latency) to latest step end (ts)."""
    if not records:
        return 0
    start = min(epoch_ms(r.ts) - r.latency_ms for r in records)
    end = max(epoch_ms(r.ts) for r in records)
    return int(max(0.0, end - start))


def run_status(records: Sequence[TraceRecord]) -> str:
    """done (has a final verdict) | failed (errors, no verdict) | running (otherwise)."""
    if final_verdict(records) is not None:
        return "done"
    if any(r.error for r in records):
        return "failed"
    return "running"


def summarise(run_id: str, records: Sequence[TraceRecord]) -> dict[str, Any]:
    fv = final_verdict(records)
    times = [r.ts for r in records]
    return {
        "run_id": run_id,
        "steps": len(records),
        "cost_usd": round(sum(r.cost_usd for r in records), 6),
        "tokens_in": sum(r.tokens_in for r in records),
        "tokens_out": sum(r.tokens_out for r in records),
        "latency_ms": run_span_ms(records),
        "latency_sum_ms": sum(r.latency_ms for r in records),
        "errors": sum(1 for r in records if r.error),
        "verdict": fv[0] if fv else None,
        "status": run_status(records),
        "agents": sorted({r.agent for r in records}),
        "started_at": min(times, key=epoch_ms).isoformat() if times else None,
        "updated_at": max(times, key=epoch_ms).isoformat() if times else None,
    }


def build_tree(records: Sequence[TraceRecord]) -> list[dict[str, Any]]:
    """Nest steps under their parent_step. Steps whose parent is unknown become roots."""
    nodes: list[dict[str, Any]] = []
    by_id: dict[int, dict[str, Any]] = {}
    for r in records:
        node = r.model_dump(mode="json")
        node["children"] = []
        nodes.append(node)
        by_id.setdefault(r.step_id, node)  # first record wins on a duplicate step id
    roots: list[dict[str, Any]] = []
    for r, node in zip(records, nodes, strict=True):
        parent = by_id.get(r.parent_step) if r.parent_step is not None else None
        if parent is None or parent is node:
            roots.append(node)
        else:
            parent["children"].append(node)
    return roots


def _bucket() -> dict[str, Any]:
    return {"cost_usd": 0.0, "tokens_in": 0, "tokens_out": 0, "steps": 0, "llm_calls": 0}


def _add(bucket: dict[str, Any], r: TraceRecord) -> None:
    bucket["cost_usd"] += r.cost_usd
    bucket["tokens_in"] += r.tokens_in
    bucket["tokens_out"] += r.tokens_out
    bucket["steps"] += 1
    if r.kind == "llm_call":
        bucket["llm_calls"] += 1


def _rounded(buckets: dict[str, dict[str, Any]]) -> dict[str, dict[str, Any]]:
    return {k: {**v, "cost_usd": round(v["cost_usd"], 6)} for k, v in sorted(buckets.items())}


def cost_breakdown(run_id: str, records: Sequence[TraceRecord]) -> dict[str, Any]:
    per_agent: dict[str, dict[str, Any]] = {}
    per_model: dict[str, dict[str, Any]] = {}
    for r in records:
        _add(per_agent.setdefault(r.agent, _bucket()), r)
        if r.model or r.kind == "llm_call" or r.cost_usd:
            _add(per_model.setdefault(r.model or "unknown", _bucket()), r)
    return {
        "run_id": run_id,
        "total_usd": round(sum(r.cost_usd for r in records), 6),
        "tokens_in": sum(r.tokens_in for r in records),
        "tokens_out": sum(r.tokens_out for r in records),
        "per_agent": _rounded(per_agent),
        "per_model": _rounded(per_model),
    }
