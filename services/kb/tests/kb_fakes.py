"""Deterministic stand-ins for the embedding model and the cross-encoder (no downloads)."""

import hashlib
from datetime import date

import numpy as np

from src.retrieval import tokenize


def card_id(url: str) -> str:
    return "card_" + hashlib.sha1(url.encode("utf-8")).hexdigest()[:8]


class FakeEmbedder:
    """Bag of hashed tokens -> 384-dim L2-normalised vector (md5, so stable across runs)."""

    name = "fake-hash-embedder"
    dim = 384

    def encode(self, texts: list[str], kind: str = "passage") -> np.ndarray:
        out = np.zeros((len(texts), self.dim), dtype=np.float32)
        for i, t in enumerate(texts):
            for tok in tokenize(t):
                h = int(hashlib.md5(tok.encode("utf-8")).hexdigest(), 16)
                out[i, h % self.dim] += 1.0
            n = float(np.linalg.norm(out[i]))
            if n:
                out[i] /= n
        return out


class FakeReranker:
    """Score = number of query-token occurrences in the text (higher is better)."""

    def __init__(self) -> None:
        self.calls = 0

    def score(self, query: str, texts: list[str]) -> list[float]:
        self.calls += 1
        q = set(tokenize(query))
        return [float(sum(1 for w in tokenize(t) if w in q)) for t in texts]


def _card(url, name, summary, source, niches, published, text, platforms=None):
    c = {
        "id": card_id(url),
        "name": name,
        "summary": summary,
        "problem": None,
        "customer": None,
        "niche_tags": niches,
        "stage": "launched",
        "funding_usd": None,
        "source": source,
        "url": url,
        "published_at": published,
        "fetched_at": date(2026, 11, 20).isoformat(),
        "text": text,
    }
    if platforms:
        c["platforms"] = platforms
    return c


SAMPLE_CARDS = [
    _card(
        "https://invoicely.example.com",
        "Invoicely",
        "Automatic invoice reminders for freelancers",
        "producthunt",
        ["fintech", "freelance"],
        "2026-03-10",
        "Invoicely sends polite payment reminders to clients who pay invoices late. "
        "Freelancers connect Stripe and the tool chases overdue invoices automatically.",
        platforms=["hackernews"],
    ),
    _card(
        "https://news.ycombinator.com/item?id=1001",
        "Show HN: LatePay",
        "Chase late invoices with SMS",
        "hackernews",
        ["fintech"],
        "2025-08-02",
        "LatePay texts your clients when an invoice is overdue. Built for agencies and "
        "freelancers tired of unpaid invoices.",
    ),
    _card(
        "https://github.com/acme/studybuddy",
        "studybuddy",
        "Spaced repetition flashcards generated from lecture notes",
        "github",
        ["edtech"],
        "2026-01-15",
        "Open source tool that turns lecture slides and notes into spaced repetition "
        "flashcards for students preparing for exams.",
    ),
    _card(
        "https://www.reddit.com/r/startups/comments/abc/",
        "Students hate scheduling group projects",
        "Complaint about coordinating student group work",
        "reddit",
        ["edtech"],
        "2026-05-01",
        "Is there a tool that helps students schedule group project meetings? Every "
        "semester we waste hours finding a time that works.",
    ),
    _card(
        "https://yc.example.com/companies/kitchenbot",
        "KitchenBot",
        "Inventory tracking for restaurant kitchens",
        "yc",
        ["restaurants"],
        "2024-06-01",
        "KitchenBot tracks restaurant kitchen inventory with a tablet app and predicts "
        "food waste before it happens.",
    ),
    _card(
        "https://github.com/acme/logwatch",
        "logwatch",
        "Self-hosted log monitoring with alerts",
        "github",
        ["devtools"],
        "2026-09-09",
        "Lightweight self-hosted log monitoring. Tail logs from many servers and get "
        "Slack alerts on error spikes.",
    ),
]
