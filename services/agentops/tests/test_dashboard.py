import json

import pytest
from src.dashboard import dashboard_data, parse_prom_counter, percentile


def _runs(make_record, verdict_json):
    run_a = [
        make_record("a", 1, agent="kb", kind="tool_call", latency_ms=100, cache_hit=True),
        make_record("a", 2, agent="kb", kind="tool_call", latency_ms=300),
        make_record(
            "a",
            3,
            agent="demand_scorer",
            kind="llm_call",
            latency_ms=1000,
            model="hosted:llama-3.1-8b-instant",
            cost_usd=0.01,
        ),
        make_record(
            "a",
            4,
            agent="tools",
            kind="tool_call",
            latency_ms=50,
            output=json.dumps({"status": 200, "removed_spans": 2}),
        ),
        make_record(
            "a",
            5,
            agent="orchestrator",
            kind="decision",
            tool="approval",
            output=json.dumps({"decision": "approved"}),
        ),
        make_record(
            "a",
            6,
            agent="verdict",
            kind="decision",
            tool="final_verdict",
            output=verdict_json("GO"),
        ),
    ]
    run_b = [
        make_record(
            "b",
            1,
            agent="demand_scorer",
            kind="llm_call",
            latency_ms=200,
            model="local:scorer-lora",
            cost_usd=0.0,
        ),
        make_record(
            "b",
            2,
            agent="skeptic",
            kind="llm_call",
            latency_ms=400,
            cost_usd=0.03,
            model="hosted:x",
        ),
        make_record(
            "b", 3, agent="orchestrator", kind="decision", tool="approval", output="denied by user"
        ),
        make_record(
            "b",
            4,
            agent="verdict",
            kind="decision",
            tool="final_verdict",
            output=verdict_json("NO-GO"),
        ),
    ]
    run_c = [
        make_record(
            "c",
            1,
            agent="tools",
            kind="tool_call",
            error="ServiceError: tools -> 429: budget_exceeded",
        ),
        make_record(
            "c",
            2,
            agent="orchestrator",
            kind="decision",
            error="BudgetExceeded('cost: used 0.25 ...')",
        ),
    ]
    return {"a": run_a, "b": run_b, "c": run_c}


def test_percentile():
    assert percentile([], 0.5) is None
    assert percentile([5], 0.95) == 5
    assert percentile([1, 2, 3, 4], 0.5) == 2.5
    assert percentile(list(range(1, 101)), 0.95) == pytest.approx(95.05)


def test_parse_prom_counter():
    text = (
        "# HELP injections_blocked_total Instruction-like spans removed\n"
        "# TYPE injections_blocked_total counter\n"
        'injections_blocked_total{source="hn"} 3.0\n'
        'injections_blocked_total{source="reddit page"} 2.0\n'
        'injections_blocked_created{source="hn"} 1.7e+09\n'
    )
    assert parse_prom_counter(text, "injections_blocked_total") == 5.0
    assert parse_prom_counter("", "injections_blocked_total") is None


def test_dashboard_data(make_record, verdict_json):
    d = dashboard_data(_runs(make_record, verdict_json), injections_from_metrics=7.0)
    assert d["runs"] == 3
    assert d["cost_per_verdict"]["runs_with_verdict"] == 2
    assert d["cost_per_verdict"]["mean_usd"] == pytest.approx(0.02)
    assert d["cost_per_verdict"]["by_verdict"]["GO"] == pytest.approx(0.01)
    assert d["cost_per_verdict"]["by_verdict"]["PIVOT"] is None
    assert d["latency_per_agent"]["kb"] == {"n": 2, "p50_ms": 200.0, "p95_ms": 290.0}
    # tool_call + llm_call steps: 4 in run a, 2 in run b, 1 in run c; one cache hit
    assert d["cache"] == {"hits": 1, "total": 7, "hit_rate": 0.1429}
    assert d["scorer_fallbacks"] == 1  # only the hosted demand_scorer call
    assert d["approvals"] == {"total": 2, "by_decision": {"approved": 1, "denied": 1}}
    assert d["blocked_injections"] == {"from_traces": 2, "from_metrics": 7.0, "total": 7}
    assert d["over_budget_runs"] == {"count": 1, "run_ids": ["c"]}


def test_dashboard_endpoints_and_gauges(client, make_record, verdict_json):
    for recs in _runs(make_record, verdict_json).values():
        client.post("/trace", json={"records": [r.model_dump(mode="json") for r in recs]})
    data = client.get("/dashboard/data").json()
    assert data["runs"] == 3
    assert data["over_budget_runs"]["count"] == 1
    html = client.get("/dashboard")
    assert html.status_code == 200
    assert "text/html" in html.headers["content-type"]
    assert "dashboard/data" in html.text and "<svg" in html.text
    assert "http://" not in html.text and "https://" not in html.text  # no external CDN
    metrics = client.get("/metrics").text
    assert "agentops_over_budget_runs 1.0" in metrics
    assert 'agentops_agent_latency_ms{agent="kb",quantile="0.5"} 200.0' in metrics
