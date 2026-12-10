import json

import fakeredis.aioredis
import httpx
import pytest
import respx
from common.app import create_app
from common.budget import Budget, BudgetExceeded, NeedsApproval
from common.cache import get_json, search_key, set_json, verdict_key
from common.http import ServiceClient, ServiceError
from common.llm import LLMClient, LLMError, extract_json
from common.replay import ReplayMiss, ReplayStore
from common.tracing import Tracer
from fastapi.testclient import TestClient
from pydantic import BaseModel

LIMITS = {
    "max_steps": 5,
    "max_tokens": 1000,
    "max_pages_fetched": 3,
    "max_cost_usd": 0.05,
    "hard_cost_usd": 0.10,
}


@pytest.fixture
def redis():
    return fakeredis.aioredis.FakeRedis(decode_responses=True)


# ---------------- cache ----------------


def test_verdict_key_contains_all_versions():
    k = verdict_key("My Idea", "u_1", 3, "r2", "m11@v1", "w4")
    assert ":u_1:3:r2:m11@v1:w4" in k


def test_verdict_key_changes_with_profile_version():
    a = verdict_key("idea", "u", 1, "r1", "e1", "w1")
    b = verdict_key("idea", "u", 2, "r1", "e1", "w1")
    assert a != b


def test_verdict_key_normalises_whitespace_and_case():
    a = verdict_key("An  Idea", "u", 1, "r", "e", "w")
    b = verdict_key("an idea", "u", 1, "r", "e", "w")
    assert a == b


def test_search_key_is_order_independent():
    assert search_key({"a": 1, "b": 2}, "v1") == search_key({"b": 2, "a": 1}, "v1")


async def test_cache_roundtrip(redis):
    assert await get_json(redis, "k", "test") is None
    await set_json(redis, "k", {"x": 1}, 10)
    assert await get_json(redis, "k", "test") == {"x": 1}


# ---------------- budget ----------------


async def test_budget_needs_approval_then_allows_after_approve(redis):
    b = Budget(redis, "run_1", LIMITS)
    await b.charge(cost=0.04)
    with pytest.raises(NeedsApproval):
        await b.check(cost=0.02)
    await b.approve()
    await b.charge(cost=0.02)
    assert (await b.usage()).cost == pytest.approx(0.06)


async def test_budget_hard_limit_even_when_approved(redis):
    b = Budget(redis, "run_2", LIMITS)
    await b.approve()
    with pytest.raises(BudgetExceeded):
        await b.check(cost=0.2)


async def test_budget_pages_limit(redis):
    b = Budget(redis, "run_3", LIMITS)
    await b.charge(pages=3)
    with pytest.raises(BudgetExceeded) as e:
        await b.check(pages=1)
    assert e.value.resource == "pages"


# ---------------- http ----------------


@respx.mock
async def test_service_client_retries_on_503():
    route = respx.get("http://svc/x").mock(
        side_effect=[httpx.Response(503), httpx.Response(200, json={"ok": True})]
    )
    c = ServiceClient("http://svc", retries=2)
    assert await c.get_json("/x") == {"ok": True}
    assert route.call_count == 2


@respx.mock
async def test_service_client_raises_on_4xx():
    respx.get("http://svc/x").mock(return_value=httpx.Response(404, json={"error": "nf"}))
    with pytest.raises(ServiceError) as e:
        await ServiceClient("http://svc").get_json("/x")
    assert e.value.status == 404


# ---------------- tracing ----------------


async def test_tracer_records_step_and_error():
    t = Tracer("run_9", "unit", sink="stdout")
    async with t.step("tool_call", tool="search", input="q") as rec:
        rec.output = "result"
    with pytest.raises(RuntimeError):
        async with t.step("tool_call", tool="search", input="q2"):
            raise RuntimeError("boom")
    assert t.records[0].output == "result"
    assert t.records[1].error and "boom" in t.records[1].error
    assert t.records[0].step_id < t.records[1].step_id


# ---------------- llm ----------------


class Out(BaseModel):
    score: float


def _provider_reply(content: str) -> httpx.Response:
    body = {
        "choices": [{"message": {"content": content}}],
        "usage": {"prompt_tokens": 100, "completion_tokens": 20},
    }
    return httpx.Response(200, json={"status": 200, "body": json.dumps(body)})


@respx.mock
async def test_llm_goes_through_tools_and_parses_json():
    route = respx.post("http://tools/fetch").mock(return_value=_provider_reply('{"score": 3.5}'))
    llm = LLMClient(
        "unit",
        "run_1",
        tools=ServiceClient("http://tools"),
        tracer=Tracer("run_1", "unit", sink="stdout"),
    )
    res = await llm.complete("sys", "user", schema=Out)
    assert res.parsed.score == 3.5
    sent = json.loads(route.calls[0].request.content)
    assert sent["kind"] == "llm" and sent["url"].endswith("/chat/completions")
    assert res.tokens_in == 100


@respx.mock
async def test_llm_retries_once_on_invalid_json_then_fails():
    route = respx.post("http://tools/fetch").mock(
        side_effect=[_provider_reply("not json"), _provider_reply("still not json")]
    )
    llm = LLMClient(
        "unit",
        "run_1",
        tools=ServiceClient("http://tools"),
        tracer=Tracer("run_1", "unit", sink="stdout"),
    )
    with pytest.raises(LLMError):
        await llm.complete("sys", "user", schema=Out)
    assert route.call_count == 2


@respx.mock
async def test_llm_retry_succeeds():
    respx.post("http://tools/fetch").mock(
        side_effect=[_provider_reply("oops"), _provider_reply('```json\n{"score": 2}\n```')]
    )
    llm = LLMClient(
        "unit",
        "run_1",
        tools=ServiceClient("http://tools"),
        tracer=Tracer("run_1", "unit", sink="stdout"),
    )
    res = await llm.complete("sys", "user", schema=Out)
    assert res.parsed.score == 2 and res.retries == 1


def test_extract_json_with_prose():
    assert extract_json('Sure! {"a": 1} hope it helps') == {"a": 1}


# ---------------- replay ----------------


async def test_replay_returns_recorded_output_in_order():
    t = Tracer("run_r", "agent_x", sink="stdout")
    for out in ("first", "second"):
        async with t.step("tool_call", tool="fetch", input="same") as rec:
            rec.output = out
    store = ReplayStore(t.records)
    assert store.lookup("agent_x", "fetch", "same") == "first"
    assert store.lookup("agent_x", "fetch", "same") == "second"
    with pytest.raises(ReplayMiss):
        store.lookup("agent_x", "fetch", "same")


# ---------------- app ----------------


def test_create_app_health_ready_metrics():
    async def ok() -> bool:
        return True

    async def bad() -> bool:
        return False

    c = TestClient(create_app("unit", ready_checks={"ok": ok}))
    assert c.get("/health").json() == {"status": "ok"}
    assert c.get("/ready").status_code == 200
    assert "http_requests_total" in c.get("/metrics").text
    c2 = TestClient(create_app("unit2", ready_checks={"db": bad}))
    assert c2.get("/ready").status_code == 503


def test_create_app_validation_error_with_value_error():
    from pydantic import BaseModel, model_validator

    class Req(BaseModel):
        x: int

        @model_validator(mode="after")
        def check(self) -> "Req":
            if self.x < 0:
                raise ValueError("x must be non-negative")
            return self

    app = create_app("unit_val")

    @app.post("/items")
    def create_item(req: Req) -> dict[str, int]:
        return {"x": req.x}

    c = TestClient(app)
    r = c.post("/items", json={"x": -1})
    assert r.status_code == 422
    assert r.json()["error"] == "invalid_input"


def test_verdict_key_differs_for_different_profiles_same_version():
    # eval job: every labelled idea is sent as one user with profile_version 1; L21 and L22
    # are the same idea at 20 h and 200 h and must not share a cached verdict
    from common.cache import profile_fingerprint

    p20 = {"user_id": "eval_user", "hours_per_week": 2, "weeks_available": 10, "team_size": 1}
    p200 = {"user_id": "eval_user", "hours_per_week": 5, "weeks_available": 10, "team_size": 4}
    a = verdict_key("idea", "eval_user", 1, "r", "e", "w", profile_fingerprint(p20))
    b = verdict_key("idea", "eval_user", 1, "r", "e", "w", profile_fingerprint(p200))
    assert a != b
    # user_id / profile_version do not change the fingerprint (they are already in the key)
    assert profile_fingerprint(p20) == profile_fingerprint(
        {**p20, "user_id": "x", "profile_version": 9}
    )
