from datetime import date, datetime

from pydantic import Field, HttpUrl

from ._base import Strict


class EvidenceItem(Strict):
    """One citable piece of evidence; evidence_id is the chunk id "<card_id>#c<n>"."""

    evidence_id: str
    card_id: str
    quote: str = Field(max_length=400)
    source: str
    url: HttpUrl
    published_at: date | None = None
    retrieved_at: datetime
    score: float | None = None


class SearchRequest(Strict):
    query: str = Field(min_length=1, max_length=1000)
    k: int = Field(default=10, ge=1, le=50)
    sources: list[str] | None = None
    niches: list[str] | None = None
    date_from: date | None = None
    date_to: date | None = None
    mode: str = Field(default="hybrid_rerank", pattern="^(vector|keyword|hybrid|hybrid_rerank)$")


class SearchResponse(Strict):
    items: list[EvidenceItem]
    took_ms: int
    cache_hit: bool
    index_version: str | None = None
