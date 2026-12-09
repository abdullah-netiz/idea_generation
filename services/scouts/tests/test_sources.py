from datetime import date

import httpx
import pytest
import respx
from common.http import ServiceError
from scout_helpers import TOOLS_URL, fixture, m5_response, tools_client, tools_handler
from src.sources import (
    DevToSource,
    GitHubSource,
    HackerNewsSource,
    ProductHuntSource,
    RedditSource,
    SourceError,
    YCSource,
)
from src.sources.yc import batch_date, stage_from_status


async def collect(source, since=None, query=None, limit=None):
    return [item async for item in source.fetch(since, query, limit)]


HN_CFG = {
    "launches_url": "https://hn.algolia.com/api/v1/search_by_date",
    "hits_per_page": 100,
    "max_launch_pages": 2,
    "max_comment_pages": 1,
    "complaint_phrases": ["is there a tool"],
}


@respx.mock
async def test_hn_launches_and_complaint_comments():
    calls: list[dict] = []

    def route(url, params):
        return fixture("hn_show.json" if params["tags"] == "show_hn" else "hn_comments.json")

    respx.post(f"{TOOLS_URL}/fetch").mock(side_effect=tools_handler(route, calls))
    items = await collect(HackerNewsSource(tools_client(), HN_CFG), since=date(2025, 1, 1))

    launches = [i for i in items if i.kind == "launch"]
    comments = [i for i in items if i.kind == "comment"]
    assert len(launches) == 2  # the hit without a title is dropped
    assert launches[0].url == "https://www.invoicely.example.com/?utm_source=hn"
    assert launches[0].extra["hn_url"] == "https://news.ycombinator.com/item?id=42110001"
    assert launches[0].published_at == "2025-11-04"
    # Show HN without a product link points at the HN item
    assert launches[1].url == "https://news.ycombinator.com/item?id=42110002"
    assert len(comments) == 1
    assert comments[0].parent_url == "https://news.ycombinator.com/item?id=42200400"
    assert comments[0].source == "hackernews"
    # paging + since filter are sent to Algolia through M5
    assert calls[0]["params"]["numericFilters"] == "created_at_i>1735689600"
    assert calls[0]["params"]["hitsPerPage"] == "100"
    assert all(c["kind"] == "json" for c in calls)


@respx.mock
async def test_hn_limit_stops_early():
    respx.post(f"{TOOLS_URL}/fetch").mock(
        side_effect=tools_handler(lambda u, p: fixture("hn_show.json"))
    )
    items = await collect(HackerNewsSource(tools_client(), HN_CFG), limit=1)
    assert len(items) == 1


GH_CFG = {
    "search_repos_url": "https://api.github.com/search/repositories",
    "search_issues_url": "https://api.github.com/search/issues",
    "min_stars": 50,
    "per_page": 100,
    "max_pages_per_topic": 1,
    "max_issue_pages": 1,
    "topics": ["self-hosted"],
    "issue_query": 'label:"feature request" state:open comments:>3',
}


@respx.mock
async def test_github_repos_and_feature_request_issues():
    calls: list[dict] = []

    def route(url, params):
        return fixture("github_repos.json" if "repositories" in url else "github_issues.json")

    respx.post(f"{TOOLS_URL}/fetch").mock(side_effect=tools_handler(route, calls))
    items = await collect(GitHubSource(tools_client(), GH_CFG), since=date(2025, 6, 1))
    repos = [i for i in items if i.kind == "repo"]
    issues = [i for i in items if i.kind == "issue"]
    assert [r.title for r in repos] == ["acme/logwatch", "unikit/studyflow"]
    assert repos[0].points == 1840 and "self-hosted" in repos[0].extra["topics"]
    assert len(issues) == 1  # the pull request is skipped
    assert issues[0].external_id == "issue-2600111222"
    assert issues[0].parent_url == "https://github.com/acme/logwatch"
    assert calls[0]["params"]["q"] == "topic:self-hosted stars:>50 pushed:>2025-06-01"
    assert "created:>2025-06-01" in calls[1]["params"]["q"]


async def test_github_respects_min_interval(monkeypatch):
    slept: list[float] = []

    async def fake_sleep(s):
        slept.append(s)

    monkeypatch.setattr("src.sources.base.asyncio.sleep", fake_sleep)
    src = GitHubSource(tools_client(), GH_CFG, min_interval_s=2.0)
    await src._space_calls()
    await src._space_calls()
    assert slept and slept[0] > 1.5


@respx.mock
async def test_yc_companies():
    respx.post(f"{TOOLS_URL}/fetch").mock(
        side_effect=tools_handler(lambda u, p: fixture("yc_companies.json"))
    )
    cfg = {"companies_url": "https://yc-oss.github.io/api/companies/all.json"}
    items = await collect(YCSource(tools_client(), cfg))
    assert [i.title for i in items] == ["KitchenBot", "PayrollPal", "OldCo"]
    kb = items[0]
    assert kb.kind == "product" and kb.url == "https://kitchenbot.example.com"
    assert kb.extra["stage"] == "seed" and kb.published_at == "2024-02-01"
    assert items[1].url == "https://www.ycombinator.com/companies/payrollpal"
    assert items[1].published_at == "2019-06-01" and items[1].extra["stage"] == "later"

    recent = await collect(YCSource(tools_client(), cfg), since=date(2020, 1, 1))
    assert [i.title for i in recent] == ["KitchenBot"]


def test_yc_batch_and_stage_helpers():
    assert batch_date("W21") == "2021-01-01"
    assert batch_date("F24") == "2024-09-01"
    assert batch_date("Spring 2025") == "2025-04-01"
    assert batch_date("unknown") is None
    assert stage_from_status("Inactive") == "launched"
    assert stage_from_status(None) == "unknown"


@respx.mock
async def test_producthunt_without_token_yields_nothing(monkeypatch):
    monkeypatch.delenv("PRODUCTHUNT_TOKEN", raising=False)
    monkeypatch.delenv("PRODUCTHUNT_ENABLED", raising=False)
    route = respx.post(f"{TOOLS_URL}/fetch")
    items = await collect(ProductHuntSource(tools_client(), {"graphql_url": "x"}))
    assert items == [] and not route.called


@respx.mock
async def test_producthunt_with_token(monkeypatch):
    monkeypatch.setenv("PRODUCTHUNT_TOKEN", "set-in-tools-pod")
    calls: list[dict] = []
    respx.post(f"{TOOLS_URL}/fetch").mock(
        side_effect=tools_handler(lambda u, p: fixture("producthunt_posts.json"), calls)
    )
    cfg = {"graphql_url": "https://api.producthunt.com/v2/api/graphql", "max_pages": 2}
    items = await collect(ProductHuntSource(tools_client(), cfg), since=date(2025, 1, 1))
    assert [i.title for i in items] == ["MeetSlot", "ReceiptSnap"]
    # the query goes to M5 as a GraphQL body (M5 POSTs it), not as GET params
    assert calls[0]["params"] == {}
    assert "posts(order: NEWEST" in calls[0]["graphql"]["query"]
    assert calls[0]["graphql"]["variables"]["postedAfter"] == "2025-01-01T00:00:00Z"
    assert items[0].url == "https://meetslot.example.com?ref=producthunt"
    assert items[1].url == "https://www.producthunt.com/posts/receiptsnap"
    assert items[0].extra["topics"] == ["Education", "Productivity"]


@respx.mock
async def test_reddit_posts_stop_at_since(monkeypatch):
    monkeypatch.setenv("REDDIT_ENABLED", "1")
    calls: list[dict] = []
    respx.post(f"{TOOLS_URL}/fetch").mock(
        side_effect=tools_handler(lambda u, p: fixture("reddit_new.json"), calls)
    )
    cfg = {"base_url": "https://www.reddit.com", "subreddits": ["SideProject"], "max_pages": 2}
    items = await collect(RedditSource(tools_client(), cfg), since=date(2025, 1, 1))
    assert [i.external_id for i in items] == ["t3_1gq2abc", "t3_1gq2abd"]
    assert items[0].url.startswith("https://www.reddit.com/r/SideProject/comments/")
    assert items[1].extra["link_url"] == "https://latepay.example.com"
    assert calls[0]["url"] == "https://www.reddit.com/r/SideProject/new.json"


@respx.mock
async def test_reddit_uses_official_api_host_by_default(monkeypatch):
    monkeypatch.setenv("REDDIT_ENABLED", "1")
    calls: list[dict] = []
    respx.post(f"{TOOLS_URL}/fetch").mock(
        side_effect=tools_handler(lambda u, p: fixture("reddit_new.json"), calls)
    )
    cfg = {"subreddits": ["SideProject"], "max_pages": 1}
    items = await collect(RedditSource(tools_client(), cfg), since=date(2025, 1, 1))
    assert calls[0]["url"] == "https://oauth.reddit.com/r/SideProject/new"
    # cards keep the public permalink, not the API host
    assert items[0].url.startswith("https://www.reddit.com/r/SideProject/comments/")


async def test_reddit_disabled_without_flag_or_credentials(monkeypatch):
    monkeypatch.delenv("REDDIT_ENABLED", raising=False)
    monkeypatch.delenv("REDDIT_CLIENT_ID", raising=False)
    items = await collect(RedditSource(tools_client(), {"subreddits": ["SaaS"]}))
    assert items == []


@respx.mock
async def test_producthunt_enabled_by_flag_without_token(monkeypatch):
    monkeypatch.delenv("PRODUCTHUNT_TOKEN", raising=False)
    monkeypatch.setenv("PRODUCTHUNT_ENABLED", "1")
    respx.post(f"{TOOLS_URL}/fetch").mock(
        side_effect=tools_handler(lambda u, p: fixture("producthunt_posts.json"))
    )
    cfg = {"graphql_url": "https://api.producthunt.com/v2/api/graphql", "max_pages": 1}
    items = await collect(ProductHuntSource(tools_client(), cfg))
    assert len(items) >= 1


@respx.mock
async def test_m5_error_surfaces_as_exception():
    respx.post(f"{TOOLS_URL}/fetch").mock(
        return_value=httpx.Response(403, json={"error": "domain_not_allowed"})
    )
    with pytest.raises(ServiceError):
        await collect(YCSource(tools_client(), {"companies_url": "https://yc-oss.github.io/x"}))


@respx.mock
async def test_upstream_status_in_envelope_raises_source_error():
    from scout_helpers import m5_response

    respx.post(f"{TOOLS_URL}/fetch").mock(
        side_effect=lambda req: m5_response("u", {"message": "rate limited"}, status=503)
    )
    with pytest.raises(SourceError):
        await collect(YCSource(tools_client(), {"companies_url": "https://yc-oss.github.io/x"}))


DEVTO_CFG = {
    "articles_url": "https://dev.to/api/articles",
    "per_page": 100,
    "max_pages_per_tag": 2,
    "tags": ["startup", "productivity"],
}


@respx.mock
async def test_devto_articles_parsed_filtered_and_deduped():
    calls: list[dict] = []
    respx.post(f"{TOOLS_URL}/fetch").mock(
        side_effect=tools_handler(lambda u, p: fixture("devto_articles.json"), calls)
    )
    items = await collect(DevToSource(tools_client(), DEVTO_CFG), since=date(2025, 1, 1))

    # untitled article dropped, pre-`since` article skipped, the same ids on the second tag
    # are not yielded twice
    assert [i.external_id for i in items] == ["9000001", "9000004"]
    first = items[0]
    assert first.source == "devto"
    assert first.kind == "post"
    assert first.url == "https://dev.to/example/invoice-reminders-1a2b"
    assert first.extra["canonical_url"] == "https://blog.example.com/invoice-reminders"
    assert first.published_at == "2025-11-04"
    assert first.points == 40
    assert first.extra["tags"] == ["startup", "sideprojects"]
    # one request per tag (a short page ends paging), all as kind=json through M5
    assert [c["params"]["tag"] for c in calls] == ["startup", "productivity"]
    assert all(c["kind"] == "json" and c["params"]["per_page"] == "100" for c in calls)


@respx.mock
async def test_devto_query_overrides_tags_and_limit_stops():
    calls: list[dict] = []
    respx.post(f"{TOOLS_URL}/fetch").mock(
        side_effect=tools_handler(lambda u, p: fixture("devto_articles.json"), calls)
    )
    items = await collect(DevToSource(tools_client(), DEVTO_CFG), query="saas", limit=1)
    assert len(items) == 1
    assert [c["params"]["tag"] for c in calls] == ["saas"]


@respx.mock
async def test_devto_error_status_raises_source_error():
    respx.post(f"{TOOLS_URL}/fetch").mock(
        side_effect=tools_handler(lambda u, p: m5_response(u, {"error": "x"}, status=503))
    )
    with pytest.raises(SourceError):
        await collect(DevToSource(tools_client(), DEVTO_CFG))
