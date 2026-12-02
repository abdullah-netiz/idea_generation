"""The recorded-response harness itself: an LLM call is answered from a recording."""

import pytest

from common.llm import LLMClient
from common.replay import ReplayMiss


async def test_llm_answer_comes_from_recording(replay, fake_tools):
    store = replay("example_llm")
    assert len(store.records) == 1
    llm = LLMClient("behaviour_test", "rec-1", tools=fake_tools.client())
    res = await llm.complete("You are a test.", "Reply with JSON.", json_mode=True)
    assert res.parsed == {"ok": True}
    assert res.cost_usd == 0.0
    assert fake_tools.calls == []  # nothing reached M5


async def test_unrecorded_prompt_is_a_replay_miss(replay, fake_tools):
    replay("example_llm")
    llm = LLMClient("behaviour_test", "rec-1", tools=fake_tools.client())
    with pytest.raises(ReplayMiss):
        await llm.complete("You are a test.", "Something else.")


def test_recorded_traces_fixture(recorded_traces):
    recs = recorded_traces("example_llm")
    assert recs[0].kind == "llm_call" and recs[0].tool == "chat"
