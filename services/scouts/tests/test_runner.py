import json
from datetime import date

import respx
from fastapi.testclient import TestClient
from scout_helpers import TOOLS_URL, fixture, tools_client, tools_handler
from src.runner import (
    DEGRADED_AFTER,
    SCOUT_ERRORS,
    JsonlWriter,
    StatusStore,
    build_source,
    run_source,
    run_sources,
)
from src.sources import RawItem


def item(i: int, source: str = "hackernews") -> RawItem:
    return RawItem(
        source=source,
        external_id=str(i),
        url=f"https://example.com/{i}",
        title=f"Item {i}",
        text="Some text long enough to be useful for ingestion later on.",
        published_at="2025-10-01",
        kind="launch",
    )


class StaticSource:
    def __init__(self, name: str, items: list[RawItem]) -> None:
        self.name = name
        self.items = items

    async def fetch(self, since, query, limit):
        for it in self.items[: limit or None]:
            yield it


class FailingSource:
    """Yields one item, then blows up (simulates a network error mid-stream)."""

    name = "broken"

    async def fetch(self, since, query, limit):
        yield item(999)
        raise RuntimeError("upstream exploded")


class EmptySource:
    name = "empty"

    async def fetch(self, since, query, limit):
        return
        yield  # pragma: no cover - makes this an async generator


def read_lines(path):
    with open(path, encoding="utf-8") as f:
        return [json.loads(line) for line in f if line.strip()]


async def test_one_failing_source_does_not_stop_others(tmp_path):
    writer, status = JsonlWriter(tmp_path), StatusStore()
    before = SCOUT_ERRORS.labels("broken")._value.get()
    results = await run_sources(
        [FailingSource(), StaticSource("good", [item(1), item(2)])],
        since=None,
        writer=writer,
        status=status,
    )
    by = {r.source: r for r in results}
    assert by["good"].errors == 0 and by["good"].written == 2
    assert by["broken"].errors == 1 and "upstream exploded" in by["broken"].error
    assert by["broken"].fetched == 1  # items fetched before the failure are kept
    assert SCOUT_ERRORS.labels("broken")._value.get() == before + 1
    assert len(read_lines(by["good"].path)) == 2


async def test_degraded_after_three_consecutive_failures(tmp_path):
    writer, status = JsonlWriter(tmp_path), StatusStore()
    for n in range(DEGRADED_AFTER):
        await run_source(
            FailingSource(), since=None, query=None, limit=None, writer=writer, status=status
        )
        assert status.get("broken").degraded is (n + 1 >= DEGRADED_AFTER)
    assert status.degraded() == ["broken"]
    # one success resets the counter
    ok = StaticSource("broken", [item(5)])
    await run_source(ok, since=None, query=None, limit=None, writer=writer, status=status)
    assert status.get("broken").degraded is False
    assert status.get("broken").consecutive_failures == 0


async def test_empty_source_gives_zero_items(tmp_path):
    res = await run_source(
        EmptySource(),
        since=None,
        query=None,
        limit=None,
        writer=JsonlWriter(tmp_path),
        status=StatusStore(),
    )
    assert res.fetched == 0 and res.written == 0 and res.errors == 0


def test_jsonl_append_and_dedupe(tmp_path):
    w = JsonlWriter(tmp_path)
    day = date(2025, 11, 1)
    n1, path = w.write("hn", [item(1), item(2), item(2)], day)
    n2, _ = w.write("hn", [item(2), item(3)], day)
    assert (n1, n2) == (2, 1)
    assert path == tmp_path / "raw" / "hn" / "2025-11-01.jsonl"
    lines = read_lines(path)
    assert [line["external_id"] for line in lines] == ["1", "2", "3"]
    assert set(lines[0]) == {
        "source",
        "external_id",
        "url",
        "title",
        "text",
        "published_at",
        "kind",
        "parent_url",
        "points",
        "extra",
    }


@respx.mock
async def test_real_sources_through_runner_write_jsonl(tmp_path, monkeypatch):
    monkeypatch.setenv("REDDIT_ENABLED", "1")

    def route(url, params):
        if "yc-oss" in url:
            return fixture("yc_companies.json")
        if "reddit" in url:
            return fixture("reddit_new.json")
        raise AssertionError(url)

    respx.post(f"{TOOLS_URL}/fetch").mock(side_effect=tools_handler(route))
    client = tools_client()
    config = {
        "yc": {"companies_url": "https://yc-oss.github.io/api/companies/all.json"},
        "reddit": {"subreddits": ["SideProject"], "max_pages": 1},
    }
    sources = [build_source(n, client, config=config) for n in ("yc", "reddit")]
    results = await run_sources(
        sources, since=date(2024, 1, 1), writer=JsonlWriter(tmp_path), status=StatusStore()
    )
    by = {r.source: r for r in results}
    assert by["yc"].written == 1 and by["reddit"].written == 2
    assert (tmp_path / "raw" / "yc").is_dir() and (tmp_path / "raw" / "reddit").is_dir()


def test_api_status_ready_and_validation(tmp_path, monkeypatch):
    monkeypatch.setenv("DATA_DIR", str(tmp_path))
    from src import main

    c = TestClient(main.app)
    r = c.get("/ready")
    assert r.status_code == 200 and r.json()["detail"]["degraded"] == []
    assert c.get("/status").json() == {"sources": {}, "degraded": []}
    bad = c.post("/scout", json={"source": "myspace"})
    assert bad.status_code == 422 and bad.json()["error"] == "invalid_input"


def test_api_scout_uses_runner(tmp_path, monkeypatch):
    from src import main
    from src.runner import RunResult

    async def fake_run(source, **kw):
        assert source == "hn" and kw["query"] == "invoices" and kw["limit"] == 5
        return [RunResult(source="hn", fetched=5, written=4, errors=0)]

    monkeypatch.setattr(main.runner, "run", fake_run)
    c = TestClient(main.app)
    r = c.post("/scout", json={"source": "hn", "query": "invoices", "limit": 5})
    assert r.status_code == 200
    assert r.json() == {"source": "hn", "fetched": 5, "written": 4, "errors": 0}


def test_exit_code_partial_run_is_success() -> None:
    from src.cli import exit_code
    from src.runner import RunResult

    ok = RunResult(source="hn", fetched=10, written=10)
    partial = RunResult(source="github", fetched=935, written=935, errors=1, error="403")
    empty_fail = RunResult(source="reddit", errors=1, error="no credentials")
    assert exit_code([partial]) == 0
    assert exit_code([empty_fail, ok]) == 0
    assert exit_code([empty_fail]) == 1
    assert exit_code([empty_fail, RunResult(source="x", errors=1)]) == 1
