"""Unit tests for M3 Orchestrator state machine (no network)."""

from __future__ import annotations

import json

import httpx
import pytest
import respx
from common.budget import NeedsApproval
from common.settings import get_settings
from contracts import StudentProfile
from fastapi.testclient import TestClient
from src.fsm import EventEmitter, Machine, PauseRun, RunContext, Step
from src.main import app


@pytest.fixture(autouse=True)
def _clear_settings():
    get_settings.cache_clear()
    yield
    get_settings.cache_clear()


class FakeRedis:
    def __init__(self) -> None:
        self.kv: dict[str, str] = {}
        self.hashes: dict[str, dict[str, str]] = {}
        self.lists: dict[str, list[str]] = {}
        self.published: list[tuple[str, str]] = []

    async def ping(self) -> bool:
        return True

    async def get(self, k: str) -> str | None:
        return self.kv.get(k)

    async def set(self, k: str, v: str, ex: int | None = None) -> None:
        self.kv[k] = v

    async def rpush(self, k: str, v: str) -> None:
        self.lists.setdefault(k, []).append(v)

    async def publish(self, ch: str, v: str) -> None:
        self.published.append((ch, v))

    async def expire(self, k: str, s: int) -> None:
        return None

    async def hgetall(self, k: str) -> dict[str, str]:
        return self.hashes.get(k, {})

    async def hset(self, k: str, field: str, val: str) -> None:
        self.hashes.setdefault(k, {})[field] = val

    def pipeline(self):
        return _FakePipe(self)


class _FakePipe:
    def __init__(self, r: FakeRedis) -> None:
        self.r = r
        self.ops: list = []

    def hincrby(self, k: str, f: str, amt: int) -> None:
        self.ops.append(("int", k, f, amt))

    def hincrbyfloat(self, k: str, f: str, amt: float) -> None:
        self.ops.append(("float", k, f, amt))

    def expire(self, k: str, s: int) -> None:
        return None

    async def execute(self) -> None:
        for kind, k, f, amt in self.ops:
            h = self.r.hashes.setdefault(k, {})
            if kind == "int":
                h[f] = str(int(float(h.get(f, 0))) + amt)
            else:
                h[f] = str(float(h.get(f, 0.0)) + amt)


def _profile() -> StudentProfile:
    return StudentProfile(
        user_id="u1",
        skills=["python", "react"],
        hours_per_week=10,
        weeks_available=12,
        team_size=1,
        compute="laptop",
        goal="portfolio",
    )


async def test_fsm_retries_skips_unchanged_and_resumes() -> None:
    redis = FakeRedis()
    emitter = EventEmitter(redis)
    calls = {"s1": 0, "s2": 0}
    flaky_once = {"done": False}

    async def step1(ctx: RunContext) -> str:
        calls["s1"] += 1
        if not flaky_once["done"]:
            flaky_once["done"] = True
            raise RuntimeError("transient timeout")
        if not ctx.answers:
            raise PauseRun("need_input")
        return "step2"

    async def step2(ctx: RunContext) -> str:
        calls["s2"] += 1
        ctx.result = {"ok": True}
        return "done"

    m = Machine(
        {
            "step1": Step("step1", step1, hash_fn=lambda c: c.idea_text, retries=1),
            "step2": Step("step2", step2, hash_fn=lambda c: c.idea_text),
        },
        emitter=emitter,
    )

    ctx = RunContext(
        run_id="r_fsm",
        kind="validate",
        profile=_profile(),
        idea_text="Fast CSV tool",
        state="step1",
    )
    paused = await m.execute(ctx)
    assert paused.status == "waiting_user"
    assert calls["s1"] == 2  # retried once after transient failure

    # Simulate resume after user answers
    paused.answers["q1"] = "devs"
    paused.status = "running"
    resumed = await m.execute(paused)
    assert resumed.status == "done"
    assert resumed.result == {"ok": True}
    assert len(redis.published) >= 3

    # Re-run from step1 with same input hash -> step1 & step2 skipped
    resumed.state = "step1"
    resumed.status = "running"
    prev_s1, prev_s2 = calls["s1"], calls["s2"]
    again = await m.execute(resumed)
    assert again.status == "done"
    assert calls["s1"] == prev_s1
    assert calls["s2"] == prev_s2


@respx.mock
def test_validate_sync_and_approval_flow(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("PROFILE_URL", "http://profile.test:8000")
    monkeypatch.setenv("VALIDATORS_URL", "http://validators.test:8000")
    monkeypatch.setenv("VERDICT_URL", "http://verdict.test:8000")
    monkeypatch.setenv("IDEATION_URL", "http://ideation.test:8000")
    monkeypatch.setenv("KB_URL", "http://kb.test:8000")

    respx.get("http://profile.test:8000/profiles/u1").mock(
        return_value=httpx.Response(200, json=_profile().model_dump(mode="json"))
    )
    respx.post("http://profile.test:8000/runs").mock(
        return_value=httpx.Response(
            201,
            json={
                "run_id": "r1",
                "kind": "validate",
                "state": "s",
                "status": "running",
                "result": None,
            },
        )
    )
    respx.patch(url__regex=r"http://profile\.test:8000/runs/.*").mock(
        return_value=httpx.Response(
            200,
            json={
                "run_id": "r1",
                "kind": "validate",
                "state": "s",
                "status": "running",
                "result": None,
            },
        )
    )
    respx.post("http://profile.test:8000/verdicts").mock(
        return_value=httpx.Response(201, json={"id": "v1"})
    )

    scores = [
        {
            "dimension": d,
            "score": 4.0,
            "confidence": 0.85,
            "evidence_ids": ["card_1#c0"],
            "features": {},
            "reason": "Solid",
            "rubric_version": f"{d}@v1",
            "model": "scorer-lora@v1",
            "abstained": False,
        }
        for d in (
            "demand_pain",
            "competition",
            "differentiation",
            "feasibility",
            "risk",
            "learning",
        )
    ]
    respx.post("http://validators.test:8000/score-all").mock(
        return_value=httpx.Response(
            200,
            json={"scores": scores, "n_sources": 5, "n_platforms": 3, "evidence": []},
        )
    )
    verdict_json = {
        "idea_id": "idea_1",
        "version": 1,
        "run_id": "r_sync",
        "verdict": "GO",
        "stability": "STABLE",
        "score": 80.0,
        "confidence": 0.89,
        "gates": {
            "evidence": "pass",
            "feasibility": "pass",
            "risk": "pass",
            "duplicate": "pass",
            "detail": {},
        },
        "weights": {
            "demand_pain": 15,
            "competition": 15,
            "differentiation": 15,
            "feasibility": 25,
            "risk": 10,
            "learning": 20,
        },
        "thresholds": {"T_go": 70.0, "T_no": 50.0, "floor": 1.5},
        "scores": scores,
        "weakest_dimension": "demand_pain",
        "reasons": ["All gates pass"],
        "flips": [],
        "what_would_make_go": [],
        "sensitivity": {"runs": 14, "flipped": 0},
        "versions": {"engine": "m11@v1", "rubrics": "r2", "profile_weights": "w1"},
        "n_sources": 5,
        "n_platforms": 3,
    }
    respx.post("http://verdict.test:8000/verdict").mock(
        return_value=httpx.Response(200, json=verdict_json)
    )

    c = TestClient(app)
    resp = c.post(
        "/runs/validate?sync=true",
        json={
            "run_id": "r_sync",
            "user_id": "u1",
            "idea": (
                "A focused Python CLI and web tool for invoice follow-ups for freelance designers"
            ),
            "profile": _profile().model_dump(mode="json"),
        },
    )
    assert resp.status_code == 200
    assert resp.json()["verdict"] == "GO"
    assert resp.json()["score"] == 80.0


def test_budget_pause_and_approve_or_decline() -> None:
    import asyncio

    from common.budget import Budget

    redis = FakeRedis()
    b = Budget(
        redis,
        "r_bud",
        limits={
            "max_steps": 10,
            "max_tokens": 1000,
            "max_pages_fetched": 10,
            "max_cost_usd": 0.05,
            "hard_cost_usd": 0.25,
        },
    )
    asyncio.run(b.record(cost=0.04))
    with pytest.raises(NeedsApproval):
        asyncio.run(b.charge(cost=0.02))
    asyncio.run(b.approve())
    u = asyncio.run(b.charge(cost=0.02))
    assert round(u.cost, 2) == 0.06


@respx.mock
def test_verdict_redis_cache_and_whatif_contract(monkeypatch: pytest.MonkeyPatch) -> None:
    from contracts import WhatIfRequest

    fake_redis = FakeRedis()
    monkeypatch.setattr("src.main.get_redis", lambda *a, **kw: fake_redis)
    monkeypatch.setenv("PROFILE_URL", "http://profile.test:8000")
    monkeypatch.setenv("VALIDATORS_URL", "http://validators.test:8000")
    monkeypatch.setenv("VERDICT_URL", "http://verdict.test:8000")
    monkeypatch.setenv("IDEATION_URL", "http://ideation.test:8000")
    monkeypatch.setenv("KB_URL", "http://kb.test:8000")

    scores = [
        {
            "dimension": d,
            "score": 3.0 if d == "competition" else 4.0,
            "confidence": 0.85,
            "evidence_ids": ["card_1#c0"],
            "features": {},
            "reason": "Solid",
            "rubric_version": f"{d}@v1",
            "model": "scorer-lora@v1",
            "abstained": False,
        }
        for d in (
            "demand_pain",
            "competition",
            "differentiation",
            "feasibility",
            "risk",
            "learning",
        )
    ]
    verdict_v1 = {
        "idea_id": "idea_w1",
        "version": 1,
        "run_id": "r_c1",
        "verdict": "PIVOT",
        "stability": "BORDERLINE",
        "score": 68.0,
        "confidence": 0.85,
        "gates": {
            "evidence": "pass",
            "feasibility": "pass",
            "risk": "pass",
            "duplicate": "pass",
            "detail": {},
        },
        "weights": {
            "demand_pain": 15,
            "competition": 15,
            "differentiation": 15,
            "feasibility": 25,
            "risk": 10,
            "learning": 20,
        },
        "thresholds": {"T_go": 70.0, "T_no": 50.0, "floor": 1.5},
        "scores": scores,
        "weakest_dimension": "competition",
        "reasons": ["Below T_go"],
        "flips": [],
        "what_would_make_go": [
            {
                "change": "Narrow segment",
                "dimension": "competition",
                "delta": 1.0,
                "new_score": 74.0,
                "new_verdict": "GO",
                "stable": True,
            }
        ],
        "sensitivity": {"runs": 14, "flipped": 1},
        "versions": {"engine": "m11@v1", "rubrics": "r2", "profile_weights": "w1"},
        "n_sources": 5,
        "n_platforms": 3,
    }
    respx.post("http://profile.test:8000/runs").mock(
        return_value=httpx.Response(
            201,
            json={
                "run_id": "r_c1",
                "kind": "validate",
                "state": "s",
                "status": "running",
                "result": None,
            },
        )
    )
    respx.patch(url__regex=r"http://profile\.test:8000/runs/.*").mock(
        return_value=httpx.Response(
            200,
            json={
                "run_id": "r_c1",
                "kind": "validate",
                "state": "s",
                "status": "running",
                "result": None,
            },
        )
    )
    respx.post("http://profile.test:8000/verdicts").mock(
        return_value=httpx.Response(201, json={"id": "v1"})
    )
    val_route = respx.post("http://validators.test:8000/score-all").mock(
        return_value=httpx.Response(
            200,
            json={"scores": scores, "n_sources": 5, "n_platforms": 3, "evidence": []},
        )
    )
    respx.post("http://verdict.test:8000/verdict").mock(
        return_value=httpx.Response(200, json=verdict_v1)
    )

    c = TestClient(app)
    body = {
        "run_id": "r_c1",
        "user_id": "u1",
        "idea_id": "idea_w1",
        "idea": "Focused developer invoice reminder tool for freelance designers",
        "profile": _profile().model_dump(mode="json"),
    }
    r1 = c.post("/runs/validate?sync=true", json=body)
    assert r1.status_code == 200
    assert val_route.call_count == 1

    # Second call hits Redis cache keyed by profile_version + rubrics_version
    body["run_id"] = "r_c2"
    r2 = c.post("/runs/validate?sync=true", json=body)
    assert r2.status_code == 200
    assert r2.json()["cache_hit"] is True
    assert val_route.call_count == 1

    # Verify /ideas/{id}/whatif builds a strict WhatIfRequest accepted by M11
    respx.get("http://profile.test:8000/ideas/idea_w1/verdicts").mock(
        return_value=httpx.Response(200, json=[verdict_v1])
    )
    respx.get("http://profile.test:8000/profiles/u1").mock(
        return_value=httpx.Response(200, json=_profile().model_dump(mode="json"))
    )
    respx.post("http://profile.test:8000/ideas/idea_w1/versions").mock(
        return_value=httpx.Response(
            201,
            json={
                "idea_id": "idea_w1",
                "version": 2,
                "text": "v2",
                "created_at": "2026-12-05T00:00:00Z",
            },
        )
    )

    def _whatif_handler(req: httpx.Request) -> httpx.Response:
        parsed = WhatIfRequest.model_validate(json.loads(req.content))
        assert parsed.score_changes == {"competition": 4.0}
        v2 = dict(verdict_v1, version=2, verdict="GO", score=74.0)
        return httpx.Response(200, json=v2)

    respx.post("http://verdict.test:8000/whatif").mock(side_effect=_whatif_handler)
    w_resp = c.post("/ideas/idea_w1/whatif", json={"change_index": 0, "user_id": "u1"})
    assert w_resp.status_code == 200
    assert w_resp.json()["version"] == 2
    assert w_resp.json()["verdict"] == "GO"


@respx.mock
def test_clarify_asks_only_when_m11_min_max_differs(monkeypatch: pytest.MonkeyPatch) -> None:
    from src.workflows import Clients, _question_flips_verdict

    monkeypatch.setenv("VERDICT_URL", "http://verdict.test:8000")
    # Case 1: invariant verdicts -> False (do not ask)
    route = respx.post("http://verdict.test:8000/verdict").mock(
        return_value=httpx.Response(200, json={"verdict": "PIVOT"})
    )
    clients = Clients(FakeRedis())
    ctx = RunContext(run_id="r_probe", kind="validate", profile=_profile(), idea_text="AI helper")
    import asyncio

    flipped_same = asyncio.run(
        _question_flips_verdict(clients, ctx, {"field": "target_user"}, "r2")
    )
    assert flipped_same is False
    assert route.call_count == 2

    # Case 2: min gives NO-GO, max gives GO -> True (ask)
    respx.post("http://verdict.test:8000/verdict").mock(
        side_effect=[
            httpx.Response(200, json={"verdict": "NO-GO"}),
            httpx.Response(200, json={"verdict": "GO"}),
        ]
    )
    flipped_diff = asyncio.run(
        _question_flips_verdict(clients, ctx, {"field": "scope_hours"}, "r2")
    )
    asyncio.run(clients.aclose())
    assert flipped_diff is True


@respx.mock
def test_critic_approval_policy_ask_and_deny(monkeypatch: pytest.MonkeyPatch) -> None:
    import asyncio

    from src.fsm import StopRun
    from src.workflows import Clients, _enforce_budget_and_policy

    monkeypatch.setenv("CRITIC_URL", "http://critic.test:8000")
    redis = FakeRedis()
    emitter = EventEmitter(redis)
    clients = Clients(redis)
    ctx = RunContext(run_id="r_pol", kind="validate", profile=_profile(), idea_text="Idea")

    respx.post("http://critic.test:8000/approval-policy").mock(
        return_value=httpx.Response(
            200,
            json={"decision": "ask", "reason": "exceeds soft cap", "remaining_hard_usd": 0.2},
        )
    )
    with pytest.raises(PauseRun):
        asyncio.run(
            _enforce_budget_and_policy(
                clients, emitter, ctx, action="run_validation_scorers", estimate_usd=0.06
            )
        )
    assert ctx.data["pending_approval"]["action"] == "run_validation_scorers"

    respx.post("http://critic.test:8000/approval-policy").mock(
        return_value=httpx.Response(
            200,
            json={"decision": "deny", "reason": "exceeds hard cap", "remaining_hard_usd": 0.0},
        )
    )
    with pytest.raises(StopRun):
        asyncio.run(
            _enforce_budget_and_policy(
                clients, emitter, ctx, action="run_validation_scorers", estimate_usd=0.30
            )
        )
    asyncio.run(clients.aclose())


@respx.mock
def test_decline_skips_budget_loop_and_finishes(monkeypatch: pytest.MonkeyPatch) -> None:
    import asyncio

    from src.workflows import Clients, build_discover_machine

    monkeypatch.setenv("PROFILE_URL", "http://profile.test:8000")
    monkeypatch.setenv("CRITIC_URL", "http://critic.test:8000")
    monkeypatch.setenv("ANALYST_URL", "http://analyst.test:8000")
    monkeypatch.setenv("IDEATION_URL", "http://ideation.test:8000")

    respx.get("http://analyst.test:8000/niches").mock(return_value=httpx.Response(200, json=[]))
    respx.get("http://analyst.test:8000/gaps").mock(return_value=httpx.Response(200, json=[]))
    respx.post("http://critic.test:8000/approval-policy").mock(
        return_value=httpx.Response(
            200, json={"decision": "ask", "reason": "soft cap", "remaining_hard_usd": 0.25}
        )
    )
    clients = Clients(FakeRedis())
    emitter = EventEmitter(FakeRedis())
    ctx = RunContext(run_id="r_decl", kind="discover", profile=_profile(), state="niches")
    machine = build_discover_machine(clients, emitter, persist_fn=None)
    paused = asyncio.run(machine.execute(ctx))
    assert paused.status == "waiting_user"

    paused.declined = True
    paused.status = "running"
    finished = asyncio.run(machine.execute(paused))
    asyncio.run(clients.aclose())
    assert finished.status == "done"
    assert finished.result["ranked_ideas"] == []


def test_verdict_cache_key_changes_with_scorer_model(monkeypatch):
    """A new scorer model must not be answered from verdicts cached under the old one."""
    from src import workflows

    cfg = {"engine_version": "m11@v1", "weights_version": "w3"}
    monkeypatch.setattr(workflows, "_scorer_version", lambda: "v1")
    v1 = workflows._verdict_versions(cfg)
    monkeypatch.setattr(workflows, "_scorer_version", lambda: "v2")
    v2 = workflows._verdict_versions(cfg)
    assert v1 != v2
    assert v2 == ("m11@v1+scorer@v2", "w3")
