"""DEV Community (dev.to) articles through the official Forem API (free, no key needed).

GET https://dev.to/api/articles?tag=<tag>&per_page=<n>&page=<p> returns published articles
for one tag. Builders write about what they ship, what they wish existed and what frustrates
them, so the posts are stored as kind="post" (problem/complaint evidence, like Reddit posts).
The API has no date filter: articles older than `since` are skipped here.
"""

from collections.abc import AsyncIterator
from datetime import date
from typing import Any

from .base import HttpSource, RawItem, iso_date_from_str


def parse_article(a: dict[str, Any]) -> RawItem | None:
    art_id = a.get("id")
    title = (a.get("title") or "").strip()
    url = a.get("url") or a.get("canonical_url")  # the dev.to page, credited on the card
    if not art_id or not title or not url:
        return None
    tags = a.get("tag_list") or []
    if isinstance(tags, str):  # the single-article endpoint returns a comma string
        tags = [t.strip() for t in tags.split(",")]
    return RawItem(
        source="devto",
        external_id=str(art_id),
        url=url,
        title=title,
        text=(a.get("description") or "").strip(),
        published_at=iso_date_from_str(a.get("published_at") or a.get("published_timestamp")),
        kind="post",
        points=a.get("positive_reactions_count") or a.get("public_reactions_count"),
        extra={
            "canonical_url": a.get("canonical_url"),
            "tags": [t for t in tags if isinstance(t, str) and t],
            "comments": a.get("comments_count"),
            "reading_time": a.get("reading_time_minutes"),
        },
    )


class DevToSource(HttpSource):
    name = "devto"
    card_source = "devto"

    async def fetch(
        self, since: date | None, query: str | None, limit: int | None
    ) -> AsyncIterator[RawItem]:
        cfg = self.config
        tags = [query] if query else list(cfg.get("tags") or [])
        per_page = int(cfg.get("per_page", 100))
        seen: set[str] = set()
        count = 0
        for tag in tags:
            for page in range(1, int(cfg.get("max_pages_per_tag", 3)) + 1):
                data = await self.get_json(
                    cfg["articles_url"], {"tag": tag, "per_page": per_page, "page": page}
                )
                if not isinstance(data, list) or not data:
                    break
                for a in data:
                    item = parse_article(a) if isinstance(a, dict) else None
                    if item is None or item.external_id in seen:
                        continue
                    if since and item.published_at and item.published_at < since.isoformat():
                        continue
                    seen.add(item.external_id)
                    yield item
                    count += 1
                    if limit is not None and count >= limit:
                        return
                if len(data) < per_page:
                    break
