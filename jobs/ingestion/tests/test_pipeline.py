import json
import re

import httpx
import respx
from common.http import ServiceClient
from ingest_fakes import FakeEmbedder, FakeStore
from src.embed_client import KBEmbedClient
from src.normalise import canonical_url, card_id_for
from src.pipeline import Ingestor, discover_files

SHARED = (
    "Take meeting notes that organise themselves. Every note is linked to the people, projects "
    "and decisions it mentions, action items are pulled out automatically, and a weekly digest "
    "shows what changed across all of your teams without anyone writing a status report."
)


def item(**kw):
    base = {
        "source": "hackernews",
        "external_id": "x",
        "url": "https://example.com",
        "title": "",
        "text": "",
        "published_at": "2025-10-01",
        "kind": "launch",
        "parent_url": None,
        "points": None,
        "extra": {},
    }
    base.update(kw)
    return base


HN_ITEMS = [
    item(
        external_id="1",
        url="https://www.invoicely.example.com/?utm_source=hn",
        title="Show HN: Invoicely – automatic invoice reminders for freelancers",
    ),
    item(
        external_id="2",
        kind="comment",
        url="https://news.ycombinator.com/item?id=42200501",
        title="Comment on: Ask HN: What boring problem would you pay to have solved?",
        text="Is there a tool that reconciles Stripe payouts with my bank statements? "
        "Doing it by hand is <i>frustrating</i>.",
        parent_url="https://news.ycombinator.com/item?id=42200400",
    ),
    item(external_id="3", url="https://tiny.example.com", title="Hi"),
    item(
        external_id="4",
        url="https://schet.example.com",
        title="Показ: приложение для учёта счетов фрилансеров",
        text="Это приложение помогает фрилансерам получать оплату вовремя.",
    ),
    item(
        external_id="5",
        url="https://alphanotes.example.com",
        title="Show HN: AlphaNotes",
        text=SHARED,
    ),
    item(
        external_id="6",
        url="https://betanotes.example.com",
        title="Show HN: BetaNotes",
        text=SHARED,
    ),
]
PH_ITEMS = [
    item(
        source="producthunt",
        external_id="910001",
        url="https://getinvoicely.example.com",
        title="Invoicely",
        text="Automatic invoice reminders for freelancers\nInvoicely chases overdue invoices.",
        extra={"tagline": "Automatic invoice reminders for freelancers", "topics": ["Fintech"]},
    ),
    item(
        source="producthunt",
        external_id="910002",
        url="https://meetslot.example.com?ref=producthunt",
        title="MeetSlot",
        text="Find a meeting time for student group projects in seconds. "
        "MeetSlot reads everyone's timetable.",
        extra={"tagline": "Find a meeting time for student group projects in seconds"},
    ),
]


def write_raw(root, source, day, items):
    d = root / "raw" / source
    d.mkdir(parents=True, exist_ok=True)
    path = d / f"{day}.jsonl"
    path.write_text("".join(json.dumps(i) + "\n" for i in items), encoding="utf-8")
    return path


def cid(url):
    return card_id_for(canonical_url(url))


async def test_end_to_end_and_second_run_adds_zero(tmp_path):
    write_raw(tmp_path, "hn", "2025-11-01", HN_ITEMS)
    write_raw(tmp_path, "producthunt", "2025-11-02", PH_ITEMS)
    files = discover_files(tmp_path)
    assert [f.parent.name for f in files] == ["hn", "producthunt"]

    store, embedder = FakeStore(), FakeEmbedder()
    first = await Ingestor(store, embedder).run(files)

    invoicely = cid("https://invoicely.example.com")
    comment = cid("https://news.ycombinator.com/item?id=42200501")
    alpha = cid("https://alphanotes.example.com")
    meetslot = cid("https://meetslot.example.com")
    assert first.items == 8
    assert first.dropped == 2
    assert first.drop_reasons == {"too_short": 1, "non_english": 1}
    assert first.added == 4
    assert set(store.cards) == {invoicely, comment, alpha, meetslot}
    assert first.merged == 2  # BetaNotes (embedding) + Product Hunt Invoicely (name)
    assert (invoicely, "producthunt", "https://getinvoicely.example.com") in store.sources
    assert (alpha, "hackernews", "https://betanotes.example.com") in store.sources
    assert (comment, "hackernews", "https://news.ycombinator.com/item?id=42200400") in store.sources
    assert first.index_version and store.meta["index_version"] == first.index_version

    # chunks: ids, kinds, one vector per chunk
    for card_id, chunks in store.chunks.items():
        assert chunks and all(re.fullmatch(rf"{card_id}#c\d+", c.chunk_id) for c in chunks)
        assert len(store.vectors[card_id]) == len(chunks)
    assert store.chunks[comment][0].kind == "complaint"
    assert store.chunks[invoicely][0].kind == "body"
    assert store.cards[invoicely]["fetched_at"].isoformat() == "2025-11-01"

    # second run over the same files: skipped by sha256, nothing added
    calls_before = len(embedder.calls)
    second = await Ingestor(store, embedder).run(files)
    assert second.added == 0 and second.updated == 0
    assert second.files_skipped == 2
    assert second.index_version is None  # nothing changed -> cache stays valid
    assert len(embedder.calls) == calls_before

    # forget processed files: content hashes still make it a no-op
    store.files.clear()
    third = await Ingestor(store, embedder).run(files)
    assert (third.added, third.updated, third.merged) == (0, 0, 0)
    assert third.unchanged == 4
    assert len(store.cards) == 4
    assert all(r["finished"] for r in store.runs.values())


async def test_changed_content_is_an_update(tmp_path):
    path = write_raw(tmp_path, "hn", "2025-11-01", HN_ITEMS[:1])
    store = FakeStore()
    await Ingestor(store, FakeEmbedder()).run([path])
    changed = dict(HN_ITEMS[0], text="Now with SMS reminders and a Stripe integration for teams.")
    write_raw(tmp_path, "hn", "2025-11-01", [changed])
    stats = await Ingestor(store, FakeEmbedder()).run([path])
    assert (stats.added, stats.updated) == (0, 1)
    assert stats.index_version is not None


async def test_bad_lines_are_dropped_not_fatal(tmp_path):
    d = tmp_path / "raw" / "hn"
    d.mkdir(parents=True)
    (d / "2025-11-03.jsonl").write_text(
        "{not json\n\n" + json.dumps(HN_ITEMS[0]) + "\n", encoding="utf-8"
    )
    stats = await Ingestor(FakeStore(), FakeEmbedder()).run(discover_files(tmp_path, "hn"))
    assert stats.added == 1 and stats.drop_reasons["invalid_json"] == 1 and stats.errors == 0


async def test_missing_data_dir_gives_no_files(tmp_path):
    assert discover_files(tmp_path / "nope") == []
    stats = await Ingestor(FakeStore(), FakeEmbedder()).run([])
    assert stats.added == 0 and stats.index_version is None


@respx.mock
async def test_embed_client_batches_of_64():
    sizes: list[int] = []

    def handler(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content)
        assert body["kind"] == "passage"
        sizes.append(len(body["texts"]))
        vecs = [[0.1] * 4 for _ in body["texts"]]
        return httpx.Response(200, json={"vectors": vecs, "model": "m", "dim": 4})

    respx.post("http://kb:8000/embed").mock(side_effect=handler)
    client = KBEmbedClient(ServiceClient("http://kb:8000", retries=0))
    out = await client.embed_passages([f"t{i}" for i in range(130)])
    assert sizes == [64, 64, 2]
    assert len(out) == 130 and client.dim == 4
    await client.aclose()
