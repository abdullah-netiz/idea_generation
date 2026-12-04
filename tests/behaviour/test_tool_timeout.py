"""Behaviour: M5 /fetch times out.

ServiceClient retries (http_retries) and then raises ServiceError; a scout source using it
records the failure as an error count instead of crashing.
"""

import httpx
import pytest
import respx
from behaviour_harness import scout_source
from common.http import ServiceClient, ServiceError, fetch_via_tools

TOOLS = "http://tools.test"
HN_URL = "https://hacker-news.firebaseio.com/v0/topstories.json"


async def test_fetch_timeout_retries_then_raises_service_error():
    with respx.mock(assert_all_called=True) as mock:
        route = mock.post(f"{TOOLS}/fetch").mock(side_effect=httpx.ReadTimeout)
        tools = ServiceClient(TOOLS, retries=2, timeout=1, name="tools")
        with pytest.raises(ServiceError) as exc_info:
            await fetch_via_tools(tools, HN_URL, kind="json", run_id="bt-1", agent="scout_hn")
        await tools.aclose()
    assert route.call_count == 3  # first attempt + 2 retries
    assert exc_info.value.status is None  # no HTTP answer at all
    assert "ReadTimeout" in exc_info.value.detail


async def test_timeout_then_success_recovers():
    ok = httpx.Response(
        200,
        json={
            "status": 200,
            "url": HN_URL,
            "content_type": "json",
            "body": "[1, 2]",
            "from_cache": False,
            "sanitised": False,
            "removed_spans": 0,
            "bytes": 6,
        },
    )
    with respx.mock() as mock:
        route = mock.post(f"{TOOLS}/fetch").mock(side_effect=[httpx.ReadTimeout, ok])
        tools = ServiceClient(TOOLS, retries=2, timeout=1, name="tools")
        res = await scout_source(tools, HN_URL, source="hn", run_id="bt-2")
        await tools.aclose()
    assert route.call_count == 2
    assert res["fetched"] == 2 and res["errors"] == 0


async def test_scout_source_counts_timeout_as_error_not_crash():
    with respx.mock() as mock:
        route = mock.post(f"{TOOLS}/fetch").mock(side_effect=httpx.ReadTimeout)
        tools = ServiceClient(TOOLS, retries=1, timeout=1, name="tools")
        res = await scout_source(tools, HN_URL, source="hn", run_id="bt-3")
        await tools.aclose()
    assert route.call_count == 2
    assert res["errors"] == 1
    assert res["fetched"] == 0 and res["items"] == []
    assert "ReadTimeout" in res["error_detail"]


async def test_fake_tools_transport_timeout(fake_tools):
    fake_tools.add_raise(HN_URL, httpx.ReadTimeout("simulated"))
    res = await scout_source(fake_tools.client(retries=2), HN_URL, source="hn")
    assert len(fake_tools.calls) == 3
    assert res["errors"] == 1
