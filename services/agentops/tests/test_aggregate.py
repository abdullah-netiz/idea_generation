import json

from src.aggregate import build_tree, cost_breakdown, final_verdict, run_span_ms, summarise


def test_final_verdict_takes_last_valid_decision(make_record):
    recs = [
        make_record(
            "r",
            1,
            agent="verdict",
            kind="decision",
            tool="final_verdict",
            output=json.dumps({"verdict": "PIVOT"}),
        ),
        make_record(
            "r", 2, agent="verdict", kind="decision", tool="final_verdict", output="not json"
        ),
        make_record(
            "r",
            3,
            agent="orchestrator",
            kind="decision",
            tool="final_verdict",
            output=json.dumps({"verdict": "GO", "score": 3.9}),
        ),
        make_record(
            "r",
            4,
            agent="verdict",
            kind="tool_call",
            tool="final_verdict",
            output=json.dumps({"verdict": "NO-GO"}),
        ),  # not a decision
    ]
    label, ts = final_verdict(recs)
    assert label == "GO"
    assert ts == recs[2].ts


def test_no_verdict_and_status(make_record):
    recs = [make_record("r", 1), make_record("r", 2, error="ServiceError('tools')")]
    assert final_verdict(recs) is None
    s = summarise("r", recs)
    assert s["status"] == "failed"
    assert s["errors"] == 1
    assert summarise("r", [make_record("r", 1)])["status"] == "running"


def test_span_uses_start_of_first_step(make_record):
    # step 1 ends at T0+1s after 500ms; step 3 ends at T0+3s -> span 2500ms
    recs = [make_record("r", 1, latency_ms=500), make_record("r", 3, latency_ms=100)]
    assert run_span_ms(recs) == 2500
    assert run_span_ms([]) == 0


def test_tree_orphans_and_duplicates_become_safe(make_record):
    recs = [
        make_record("r", 1),
        make_record("r", 2, parent_step=999),  # unknown parent -> root
        make_record("r", 3, parent_step=3),  # self parent -> root
        make_record("r", 4, parent_step=1),
    ]
    tree = build_tree(recs)
    assert [n["step_id"] for n in tree] == [1, 2, 3]
    assert [c["step_id"] for c in tree[0]["children"]] == [4]


def test_cost_breakdown_empty(make_record):
    c = cost_breakdown("r", [])
    assert c["total_usd"] == 0
    assert c["per_agent"] == {}
