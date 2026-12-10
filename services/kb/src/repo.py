"""Read access to cards, evidence, coverage stats and index metadata.

`PgRepo` talks to kb-db; `InMemoryRepo` serves the same data from Python lists (tests).
"""

from collections import Counter
from collections.abc import Iterable
from datetime import UTC, date, datetime, timedelta
from typing import Any, Protocol

from contracts import EvidenceItem, IdeaCard
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine

from .retrieval import QUOTE_MAX_CHARS, Doc, best_quote, docs_from_cards, query_terms

CARD_FIELDS = (
    "id, name, summary, problem, customer, niche_tags, stage, funding_usd, source, url, "
    "published_at, fetched_at, text"
)
DEFAULT_INDEX_VERSION = "empty"


def card_id_of(evidence_id: str) -> str:
    return evidence_id.split("#", 1)[0]


class Repo(Protocol):
    async def index_version(self) -> str: ...

    async def get_card(self, card_id: str) -> IdeaCard | None: ...

    async def get_evidence(
        self, evidence_id: str, query: str | None = None
    ) -> EvidenceItem | None: ...

    async def coverage(self) -> dict[str, Any]: ...

    async def source_counts(self, evidence_ids: list[str]) -> dict[str, Any]: ...


def _month_floor(d: date) -> date:
    return d.replace(day=1)


def _months_back(d: date, n: int) -> date:
    y, m = d.year, d.month - n
    while m <= 0:
        m += 12
        y -= 1
    return date(y, m, 1)


class PgRepo:
    def __init__(self, engine: AsyncEngine) -> None:
        self.engine = engine

    async def index_version(self) -> str:
        async with self.engine.connect() as conn:
            row = (
                await conn.execute(text("SELECT value FROM kb_meta WHERE key = 'index_version'"))
            ).first()
        return str(row[0]) if row else DEFAULT_INDEX_VERSION

    async def get_card(self, card_id: str) -> IdeaCard | None:
        async with self.engine.connect() as conn:
            row = (
                await conn.execute(
                    text(f"SELECT {CARD_FIELDS} FROM cards WHERE id = :id"), {"id": card_id}
                )
            ).first()
        if row is None:
            return None
        data = dict(row._mapping)
        data["niche_tags"] = list(data.get("niche_tags") or [])
        return IdeaCard.model_validate(data)

    async def get_evidence(self, evidence_id: str, query: str | None = None) -> EvidenceItem | None:
        async with self.engine.connect() as conn:
            row = (
                await conn.execute(
                    text(
                        "SELECT ch.chunk_id, ch.card_id, ch.text, ch.source, c.url, "
                        "ch.published_at FROM chunks ch JOIN cards c ON c.id = ch.card_id "
                        "WHERE ch.chunk_id = :id"
                    ),
                    {"id": evidence_id},
                )
            ).first()
        if row is None:
            return None
        m = row._mapping
        return EvidenceItem(
            evidence_id=m["chunk_id"],
            card_id=m["card_id"],
            quote=best_quote(m["text"], query_terms(query or ""), QUOTE_MAX_CHARS),
            source=m["source"],
            url=m["url"],
            published_at=m["published_at"],
            retrieved_at=datetime.now(UTC),
        )

    async def coverage(self) -> dict[str, Any]:
        async with self.engine.connect() as conn:
            per_source = (
                await conn.execute(
                    text("SELECT source, count(*) FROM cards GROUP BY source ORDER BY 2 DESC")
                )
            ).fetchall()
            per_niche = (
                await conn.execute(
                    text(
                        "SELECT niche, count(*) AS n FROM "
                        "(SELECT unnest(niche_tags) AS niche FROM cards) t "
                        "GROUP BY niche ORDER BY n DESC, niche LIMIT 30"
                    )
                )
            ).fetchall()
            per_month = (
                await conn.execute(
                    text(
                        "SELECT to_char(date_trunc('month', published_at), 'YYYY-MM') AS month, "
                        "count(*) FROM cards "
                        "WHERE published_at >= "
                        "(date_trunc('month', current_date) - interval '11 months')::date "
                        "GROUP BY month ORDER BY month"
                    )
                )
            ).fetchall()
            totals = (
                await conn.execute(
                    text(
                        "SELECT count(*) AS cards, "
                        "coalesce(avg(CASE WHEN fetched_at >= current_date - 30 "
                        "THEN 1.0 ELSE 0.0 END), 0) AS fresh FROM cards"
                    )
                )
            ).one()
            chunks_total = (await conn.execute(text("SELECT count(*) FROM chunks"))).scalar_one()
        return {
            "cards_total": int(totals.cards),
            "chunks_total": int(chunks_total),
            "cards_per_source": {r[0]: int(r[1]) for r in per_source},
            "cards_per_niche": {r[0]: int(r[1]) for r in per_niche},
            "cards_per_month": {r[0]: int(r[1]) for r in per_month},
            "freshness_30d_share": round(float(totals.fresh), 4),
            "index_version": await self.index_version(),
        }

    async def source_counts(self, evidence_ids: list[str]) -> dict[str, Any]:
        if not evidence_ids:
            return {"n_sources": 0, "n_platforms": 0, "card_ids": []}
        async with self.engine.connect() as conn:
            card_ids = [
                r[0]
                for r in (
                    await conn.execute(
                        text(
                            "SELECT DISTINCT card_id FROM chunks WHERE chunk_id = ANY(:ids) "
                            "ORDER BY card_id"
                        ),
                        {"ids": list(evidence_ids)},
                    )
                ).fetchall()
            ]
            if not card_ids:
                return {"n_sources": 0, "n_platforms": 0, "card_ids": []}
            n_platforms = (
                await conn.execute(
                    text(
                        "SELECT count(DISTINCT p) FROM ("
                        " SELECT platform AS p FROM card_sources WHERE card_id = ANY(:cids)"
                        " UNION SELECT source AS p FROM cards WHERE id = ANY(:cids)) t"
                    ),
                    {"cids": card_ids},
                )
            ).scalar_one()
        return {"n_sources": len(card_ids), "n_platforms": int(n_platforms), "card_ids": card_ids}


class InMemoryRepo:
    """Cards are dicts with IdeaCard fields (+ optional "platforms": [str] for card_sources)."""

    def __init__(
        self,
        cards: Iterable[dict[str, Any]],
        docs: list[Doc] | None = None,
        index_version: str = "test-v1",
    ) -> None:
        self.cards = {c["id"]: dict(c) for c in cards}
        self.docs = {d.chunk_id: d for d in (docs or docs_from_cards(self.cards.values()))}
        self._index_version = index_version

    async def index_version(self) -> str:
        return self._index_version

    def set_index_version(self, value: str) -> None:
        self._index_version = value

    async def get_card(self, card_id: str) -> IdeaCard | None:
        card = self.cards.get(card_id)
        if card is None:
            return None
        return IdeaCard.model_validate({k: v for k, v in card.items() if k != "platforms"})

    async def get_evidence(self, evidence_id: str, query: str | None = None) -> EvidenceItem | None:
        d = self.docs.get(evidence_id)
        if d is None:
            return None
        return EvidenceItem(
            evidence_id=d.chunk_id,
            card_id=d.card_id,
            quote=best_quote(d.text, query_terms(query or ""), QUOTE_MAX_CHARS),
            source=d.source,
            url=d.url,  # type: ignore[arg-type]
            published_at=d.published_at,
            retrieved_at=datetime.now(UTC),
        )

    async def coverage(self) -> dict[str, Any]:
        today = datetime.now(UTC).date()
        start = _months_back(_month_floor(today), 11)
        per_source: Counter[str] = Counter()
        per_niche: Counter[str] = Counter()
        per_month: Counter[str] = Counter()
        fresh = 0
        for c in self.cards.values():
            per_source[c["source"]] += 1
            per_niche.update(c.get("niche_tags") or [])
            pub = c.get("published_at")
            if isinstance(pub, str):
                pub = date.fromisoformat(pub[:10])
            if pub and pub >= start:
                per_month[pub.strftime("%Y-%m")] += 1
            fetched = c.get("fetched_at")
            if isinstance(fetched, str):
                fetched = date.fromisoformat(fetched[:10])
            if fetched and fetched >= today - timedelta(days=30):
                fresh += 1
        n = len(self.cards)
        return {
            "cards_total": n,
            "chunks_total": len(self.docs),
            "cards_per_source": dict(per_source.most_common()),
            "cards_per_niche": dict(sorted(per_niche.items(), key=lambda kv: (-kv[1], kv[0]))[:30]),
            "cards_per_month": dict(sorted(per_month.items())),
            "freshness_30d_share": round(fresh / n, 4) if n else 0.0,
            "index_version": self._index_version,
        }

    async def source_counts(self, evidence_ids: list[str]) -> dict[str, Any]:
        card_ids = sorted({self.docs[e].card_id for e in evidence_ids if e in self.docs})
        platforms: set[str] = set()
        for cid in card_ids:
            card = self.cards[cid]
            platforms.add(card["source"])
            platforms.update(card.get("platforms") or [])
        return {"n_sources": len(card_ids), "n_platforms": len(platforms), "card_ids": card_ids}
