import json

import fakeredis
import fakeredis.aioredis
from src.main import app, redis_dep
from src.store import TraceStore, read_jsonl


def _dump(rec) -> dict:
    return rec.model_dump(mode="json")


def test_health_ready_metrics(client):
    assert client.get("/health").status_code == 200
    r = client.get("/ready")
    assert r.status_code == 200, r.text
    assert r.json()["checks"]["trace_dir"] is True
    assert client.get("/metrics").status_code == 200


def test_ready_fails_when_trace_dir_not_writable(tmp_path, monkeypatch):
    from fastapi.testclient import TestClient

    blocker = tmp_path / "file"
    blocker.write_text("x")
    monkeypatch.setenv("TRACE_DIR", str(blocker / "traces"))
    r = TestClient(app).get("/ready")
    assert r.status_code == 503
    assert r.json()["checks"]["trace_dir"] is False


def test_post_single_and_batch_then_read_tree(client, trace_dir, make_record, verdict_json):
    root = make_record("run-1", 1, kind="decision", tool="start")
    child_a = make_record("run-1", 2, parent_step=1, agent="kb", kind="tool_call", tool="search")
    child_b = make_record(
        "run-1",
        3,
        parent_step=1,
        agent="skeptic",
        kind="llm_call",
        tool="chat",
        model="hosted:llama-3.1-8b-instant",
        cost_usd=0.002,
        tokens_in=100,
        tokens_out=50,
    )
    grandchild = make_record("run-1", 4, parent_step=2, agent="kb", kind="tool_call")
    final = make_record(
        "run-1",
        5,
        agent="verdict",
        kind="decision",
        tool="final_verdict",
        output=verdict_json("GO"),
    )

    r = client.post("/trace", json=_dump(root))
    assert r.status_code == 200, r.text
    assert r.json() == {"accepted": 1, "runs": ["run-1"]}
    batch = [_dump(x) for x in (child_a, child_b, grandchild, final)]
    r = client.post("/trace", json={"records": batch})
    assert r.status_code == 200, r.text
    assert r.json()["accepted"] == 4

    # one JSON line per record, append-only
    lines = (trace_dir / "run-1.jsonl").read_text(encoding="utf-8").splitlines()
    assert len(lines) == 5
    assert json.loads(lines[0])["step_id"] == 1

    body = client.get("/runs/run-1/trace").json()
    assert [rec["step_id"] for rec in body["records"]] == [1, 2, 3, 4, 5]
    roots = body["tree"]
    assert [n["step_id"] for n in roots] == [1, 5]
    assert [c["step_id"] for c in roots[0]["children"]] == [2, 3]
    assert [g["step_id"] for g in roots[0]["children"][0]["children"]] == [4]
    assert body["summary"]["status"] == "done"
    assert body["summary"]["verdict"] == "GO"

    runs = client.get("/runs").json()["runs"]
    assert runs[0]["run_id"] == "run-1"
    assert runs[0]["steps"] == 5
    assert runs[0]["cost_usd"] == 0.002


def test_unknown_run_is_404_and_bad_run_id_is_400(client, make_record):
    assert client.get("/runs/nope/trace").status_code == 404
    assert client.get("/runs/nope/cost").status_code == 404
    bad = _dump(make_record("ok", 1))
    bad["run_id"] = "../escape"
    r = client.post("/trace", json=bad)
    assert r.status_code == 400
    assert r.json()["error"] == "invalid_run_id"


def test_invalid_body_is_422(client):
    assert client.post("/trace", json={"run_id": "x"}).status_code == 422


def test_cost_endpoint(client, make_record):
    recs = [
        make_record(
            "run-c",
            1,
            agent="skeptic",
            kind="llm_call",
            model="hosted:m1",
            cost_usd=0.01,
            tokens_in=10,
            tokens_out=5,
        ),
        make_record(
            "run-c",
            2,
            agent="skeptic",
            kind="llm_call",
            model="hosted:m2",
            cost_usd=0.02,
            tokens_in=20,
            tokens_out=5,
        ),
        make_record(
            "run-c",
            3,
            agent="optimist",
            kind="llm_call",
            model="hosted:m1",
            cost_usd=0.005,
            tokens_in=7,
            tokens_out=3,
        ),
        make_record("run-c", 4, agent="kb", kind="tool_call"),
    ]
    client.post("/trace", json={"records": [_dump(r) for r in recs]})
    c = client.get("/runs/run-c/cost").json()
    assert c["total_usd"] == 0.035
    assert c["per_agent"]["skeptic"]["cost_usd"] == 0.03
    assert c["per_agent"]["skeptic"]["llm_calls"] == 2
    assert c["per_agent"]["kb"]["cost_usd"] == 0.0
    assert c["per_model"]["hosted:m1"]["cost_usd"] == 0.015
    assert c["per_model"]["hosted:m2"]["tokens_in"] == 20
    assert "unknown" not in c["per_model"]  # tool calls without model/cost are not models


def test_budget_endpoint_reads_redis_hash(client):
    server = fakeredis.FakeServer()
    sync = fakeredis.FakeRedis(server=server, decode_responses=True)
    sync.hset("budget:run-b", mapping={"cost": "0.07", "steps": "12", "tokens": "3000"})
    app.dependency_overrides[redis_dep] = lambda: fakeredis.aioredis.FakeRedis(
        server=server, decode_responses=True
    )
    try:
        b = client.get("/runs/run-b/budget").json()
    finally:
        app.dependency_overrides.pop(redis_dep, None)
    assert b["usage"]["cost"] == 0.07
    assert b["usage"]["steps"] == 12
    assert b["limits"]["hard_cost_usd"] == 0.25
    assert b["over_soft"] is True
    assert b["over_hard"] is False
    assert b["remaining_hard_usd"] == 0.18


async def test_store_append_is_serialised_per_run(tmp_path, make_record):
    import asyncio

    store = TraceStore(tmp_path)
    await asyncio.gather(*(store.append([make_record("r-par", i)]) for i in range(1, 51)))
    records = read_jsonl(tmp_path / "r-par.jsonl")
    assert sorted(r.step_id for r in records) == list(range(1, 51))
    s1 = store.summary("r-par")
    assert s1["steps"] == 50
    await store.append([make_record("r-par", 99)])
    assert store.summary("r-par")["steps"] == 51  # cache invalidated after append


def test_bad_lines_are_skipped(tmp_path, make_record):
    p = tmp_path / "r.jsonl"
    p.write_text(make_record("r", 1).model_dump_json() + "\nnot json\n\n", encoding="utf-8")
    assert [r.step_id for r in read_jsonl(p)] == [1]
