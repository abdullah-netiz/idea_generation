import hashlib
from datetime import date

import pytest
from src.chunk import chunk_card, chunk_text
from src.dedupe import (
    Deduper,
    bucket_key,
    cosine,
    is_embedding_duplicate,
    is_near_duplicate,
)
from src.normalise import (
    DropItem,
    canonical_url,
    card_id_for,
    is_english,
    normalise,
    split_title,
    strip_html,
)

TODAY = date(2025, 11, 1)


def raw(**kw):
    base = {
        "source": "hackernews",
        "external_id": "1",
        "url": "https://example.com/x",
        "title": "Show HN: Example – a tool that does useful things for people",
        "text": "",
        "published_at": "2025-10-01",
        "kind": "launch",
        "parent_url": None,
        "points": 3,
        "extra": {},
    }
    base.update(kw)
    return base


# ------------------------------------------------------------------ canonical url / ids


@pytest.mark.parametrize(
    "url",
    [
        "https://invoicely.example.com",
        "https://invoicely.example.com/",
        "http://www.Invoicely.Example.com/?utm_source=hn&utm_medium=x",
        "https://WWW.invoicely.example.com/#pricing",
        "https://invoicely.example.com/?ref=producthunt",
        "invoicely.example.com",
    ],
)
def test_canonical_url_variants_collapse(url):
    assert canonical_url(url) == "https://invoicely.example.com"


def test_canonical_url_keeps_meaningful_params_and_path():
    assert (
        canonical_url("https://news.ycombinator.com/item?id=42&utm_campaign=x")
        == "https://news.ycombinator.com/item?id=42"
    )
    assert (
        canonical_url("https://www.reddit.com/r/SaaS/comments/abc/title/")
        == "https://reddit.com/r/SaaS/comments/abc/title"
    )
    assert canonical_url("https://example.com:8443/a/") == "https://example.com:8443/a"


@pytest.mark.parametrize("bad", ["", "ftp://example.com/x", "https://localhost/x", "notaurl"])
def test_canonical_url_rejects_bad_urls(bad):
    with pytest.raises(ValueError):
        canonical_url(bad)


def test_card_id_is_stable_and_well_formed():
    c = canonical_url("https://www.invoicely.example.com/?utm_source=hn")
    expected = "card_" + hashlib.sha1(b"https://invoicely.example.com").hexdigest()[:8]
    assert card_id_for(c) == expected
    assert card_id_for(canonical_url("http://invoicely.example.com/")) == expected
    assert len(expected) == len("card_") + 8


# ------------------------------------------------------------------ normalise


def test_normalise_show_hn_launch():
    card = normalise(
        raw(
            url="https://www.invoicely.example.com/?utm_source=hn",
            title="Show HN: Invoicely – automatic invoice reminders for freelancers",
        ),
        TODAY,
    )
    assert card.name == "Invoicely"
    assert card.summary == "automatic invoice reminders for freelancers"
    assert card.kind == "body" and card.stage == "launched"
    assert card.url == "https://invoicely.example.com"
    assert card.published_at == date(2025, 10, 1) and card.fetched_at == TODAY
    card.to_idea_card()  # passes the shared contract


def test_normalise_strips_html_and_marks_complaints():
    card = normalise(
        raw(
            kind="comment",
            url="https://news.ycombinator.com/item?id=5",
            title="Comment on: Ask HN: what would you pay for?",
            text="<p>Is there a tool that reconciles <i>Stripe</i> payouts?</p><p>So &amp; so.</p>",
            parent_url="https://news.ycombinator.com/item?id=4",
        ),
        TODAY,
    )
    assert "<" not in card.text and "&amp;" not in card.text
    assert card.text.startswith("Is there a tool that reconciles Stripe payouts?")
    assert card.kind == "complaint"
    assert card.parent_url == "https://news.ycombinator.com/item?id=4"
    assert all(ch.kind == "complaint" for ch in chunk_card(card))


def test_normalise_drops_short_text():
    with pytest.raises(DropItem) as e:
        normalise(raw(title="Hi", text="short"), TODAY)
    assert e.value.reason == "too_short"


def test_normalise_drops_non_english():
    with pytest.raises(DropItem) as e:
        normalise(
            raw(
                title="Показ: приложение для учёта счетов фрилансеров",
                text="Это приложение помогает фрилансерам получать оплату вовремя.",
            ),
            TODAY,
        )
    assert e.value.reason == "non_english"


def test_normalise_drops_bad_url_and_unknown_source():
    with pytest.raises(DropItem):
        normalise(raw(url="not a url"), TODAY)
    with pytest.raises(DropItem):
        normalise(raw(source="myspace"), TODAY)


def test_yc_stage_and_tags():
    card = normalise(
        raw(
            source="yc",
            kind="product",
            url="https://kitchenbot.example.com",
            title="KitchenBot",
            text="Inventory tracking and waste prediction for restaurant kitchens",
            extra={
                "one_liner": "Inventory tracking for restaurant kitchens",
                "stage": "seed",
                "tags": ["Restaurant Tech", "SaaS"],
            },
        ),
        TODAY,
    )
    assert card.stage == "seed"
    assert card.summary == "Inventory tracking for restaurant kitchens"
    assert card.niche_tags == ["restaurant-tech", "saas"]


def test_helpers():
    assert strip_html("<b>a</b>  b\n c") == "a b c"
    assert is_english("Hello world") and not is_english("Привет мир")
    assert split_title("Show HN: Foo - the bar") == ("Foo", "the bar")
    assert split_title("Show HN: I built a thing") == ("I built a thing", None)


# ------------------------------------------------------------------ chunking


def test_chunk_text_overlap():
    words = [f"w{i}" for i in range(800)]
    chunks = chunk_text(" ".join(words), size=350, overlap=50)
    assert len(chunks) == 3
    a, b, c = (ch.split() for ch in chunks)
    assert len(a) == 350 and a[-50:] == b[:50] and b[-50:] == c[:50]
    assert c[-1] == "w799"
    assert chunk_text("") == []
    assert chunk_text("one two") == ["one two"]


def test_chunk_card_ids_and_metadata():
    long_text = " ".join(f"word{i}" for i in range(700))
    card = normalise(raw(text=long_text, extra={"topics": ["fintech"]}), TODAY)
    chunks = chunk_card(card)
    assert [c.chunk_no for c in chunks] == list(range(len(chunks)))
    assert len(chunks) >= 2
    for c in chunks:
        assert c.chunk_id == f"{card.id}#c{c.chunk_no}"
        assert c.card_id == card.id and c.source == "hackernews"
        assert c.niche_tags == ("fintech",) and c.published_at == date(2025, 10, 1)


# ------------------------------------------------------------------ dedupe


def test_near_duplicate_by_name_and_summary():
    assert is_near_duplicate(
        "Invoicely",
        "automatic invoice reminders for freelancers",
        "Invoicely",
        "Automatic invoice reminders for freelancers!",
    )
    assert not is_near_duplicate(
        "Invoicely", "automatic invoice reminders", "LatePay", "automatic invoice reminders"
    )
    assert bucket_key("In-Voice ly") == "invo"


def test_deduper_merges_near_duplicate_but_not_itself():
    d = Deduper([("card_1", "Invoicely", "automatic invoice reminders for freelancers")])
    assert d.find("card_2", "Invoicely", "Automatic invoice reminders for freelancers") == "card_1"
    assert d.find("card_1", "Invoicely", "automatic invoice reminders for freelancers") is None
    assert d.find("card_3", "Invoice Ninja", "open source invoicing and time tracking") is None
    d.remove("card_1")
    assert d.find("card_2", "Invoicely", "automatic invoice reminders for freelancers") is None


def test_embedding_duplicate():
    assert cosine([1, 0], [1, 0]) == pytest.approx(1.0)
    assert is_embedding_duplicate([1.0, 0.0], [[0.0, 1.0], [0.99, 0.05]]) == 1
    assert is_embedding_duplicate([1.0, 0.0], [[0.0, 1.0], [0.7, 0.7]]) is None
    assert is_embedding_duplicate([1.0, 0.0], []) is None
