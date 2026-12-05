"""Y Combinator companies from the public yc-oss dataset (one JSON file, no key needed)."""

import re
from collections.abc import AsyncIterator
from datetime import date
from typing import Any

from .base import HttpSource, RawItem, iso_date_from_ts

STATUS_TO_STAGE = {
    "active": "seed",
    "acquired": "later",
    "public": "later",
    "inactive": "launched",
}
_SEASON_MONTH = {"w": 1, "winter": 1, "x": 4, "spring": 4, "s": 6, "summer": 6, "f": 9, "fall": 9}
_SHORT_BATCH = re.compile(r"^([WSFX])(\d{2})$", re.IGNORECASE)
_LONG_BATCH = re.compile(r"^(winter|spring|summer|fall)\s+(\d{4})$", re.IGNORECASE)


def batch_date(batch: str | None) -> str | None:
    """'W21' / 'Summer 2024' -> first day of the batch's starting month (ISO)."""
    if not batch:
        return None
    b = batch.strip()
    m = _SHORT_BATCH.match(b)
    if m:
        year = 2000 + int(m.group(2))
        return date(year, _SEASON_MONTH[m.group(1).lower()], 1).isoformat()
    m = _LONG_BATCH.match(b)
    if m:
        return date(int(m.group(2)), _SEASON_MONTH[m.group(1).lower()], 1).isoformat()
    return None


def stage_from_status(status: str | None) -> str:
    return STATUS_TO_STAGE.get((status or "").strip().lower(), "unknown")


def parse_company(c: dict[str, Any], page_prefix: str) -> RawItem | None:
    name = (c.get("name") or "").strip()
    slug = c.get("slug") or ""
    ext_id = str(c.get("id") or slug)
    if not name or not ext_id:
        return None
    yc_url = c.get("url") or (page_prefix + slug if slug else None)
    url = c.get("website") or yc_url
    if not url:
        return None
    one_liner = (c.get("one_liner") or "").strip()
    long_description = (c.get("long_description") or "").strip()
    published = iso_date_from_ts(c.get("launched_at")) or batch_date(c.get("batch"))
    return RawItem(
        source="yc",
        external_id=ext_id,
        url=url,
        title=name,
        text="\n".join(p for p in (one_liner, long_description) if p),
        published_at=published,
        kind="product",
        extra={
            "one_liner": one_liner,
            "batch": c.get("batch"),
            "status": c.get("status"),
            "stage": stage_from_status(c.get("status")),
            "tags": list(c.get("tags") or []),
            "industries": list(c.get("industries") or []),
            "team_size": c.get("team_size"),
            "yc_url": yc_url,
        },
    )


def _matches(item: RawItem, query: str) -> bool:
    q = query.lower()
    hay = " ".join(
        [
            item.title,
            item.text,
            " ".join(item.extra.get("tags", [])),
            " ".join(item.extra.get("industries", [])),
        ]
    ).lower()
    return all(w in hay for w in q.split())


class YCSource(HttpSource):
    name = "yc"
    card_source = "yc"

    async def fetch(
        self, since: date | None, query: str | None, limit: int | None
    ) -> AsyncIterator[RawItem]:
        data = await self.get_json(self.config["companies_url"])
        companies = data if isinstance(data, list) else (data or {}).get("companies", [])
        prefix = self.config.get("company_page_prefix", "https://www.ycombinator.com/companies/")
        cap = int(self.config.get("max_items", 6000))
        if limit is not None:
            cap = min(cap, limit)
        count = 0
        for c in companies:
            if not isinstance(c, dict):
                continue
            item = parse_company(c, prefix)
            if item is None:
                continue
            if since and item.published_at and date.fromisoformat(item.published_at) < since:
                continue
            if query and not _matches(item, query):
                continue
            yield item
            count += 1
            if count >= cap:
                return
