from datetime import date
from typing import Literal

from pydantic import HttpUrl

from ._base import Strict

Source = Literal["hackernews", "github", "yc", "producthunt", "reddit", "devto"]
Stage = Literal["idea", "launched", "seed", "series_a", "later", "unknown"]


class IdeaCard(Strict):
    """An idea / product / niche record stored in the knowledge base (M6)."""

    id: str  # "card_" + first 8 hex chars of sha1(canonical_url)
    name: str
    summary: str
    problem: str | None = None
    customer: str | None = None
    niche_tags: list[str] = []
    stage: Stage = "unknown"
    funding_usd: int | None = None
    source: Source
    url: HttpUrl
    published_at: date | None = None
    fetched_at: date
    text: str
