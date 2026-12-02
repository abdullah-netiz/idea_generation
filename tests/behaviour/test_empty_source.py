"""Behaviour: a source returns nothing. The generic scout pattern yields 0 items, 0 errors."""

import pytest

from behaviour_harness import scout_source

URL = "https://hn.algolia.com/api/v1/search?query=student"


@pytest.mark.parametrize("body", ["[]", '{"hits": []}', "", {"items": []}, '{"nbHits": 0}'])
async def test_empty_body_returns_zero_items(fake_tools, body):
    fake_tools.add(URL, body)
    res = await scout_source(fake_tools.client(), URL, source="hn", run_id="bt-empty")
    assert res == {"source": "hn", "fetched": 0, "errors": 0, "items": [], "error_detail": None}
    call = fake_tools.calls[0]
    assert call["url"] == URL and call["kind"] == "json"
    assert call["agent"] == "scout_hn" and call["run_id"] == "bt-empty"


async def test_non_empty_still_counts(fake_tools):
    fake_tools.add(URL, {"hits": [{"objectID": "1"}, {"objectID": "2"}]})
    res = await scout_source(fake_tools.client(), URL, source="hn")
    assert res["fetched"] == 2 and res["errors"] == 0


async def test_m5_refusal_is_an_error_not_a_crash(fake_tools):
    fake_tools.add_error(URL, 429, "budget_exceeded")
    res = await scout_source(fake_tools.client(), URL, source="hn")
    assert res["fetched"] == 0 and res["errors"] == 1
    assert "429" in res["error_detail"]
