"""Hacker News via the Algolia API: Show HN launches + complaint/wish comments."""

import logging
from collections.abc import AsyncIterator
from datetime import UTC, date, datetime
from typing import Any

from .base import HttpSource, RawItem, iso_date_from_ts

log = logging.getLogger(__name__)
HN_ITEM = "https://news.ycombinator.com/item?id="


def _since_ts(since: date | None) -> int:
    if since is None:
        return 0
    return int(datetime(since.year, since.month, since.day, tzinfo=UTC).timestamp())


def parse_launch(hit: dict[str, Any]) -> RawItem | None:
    oid = str(hit.get("objectID") or "")
    title = (hit.get("title") or "").strip()
    if not oid or not title:
        return None
    hn_url = HN_ITEM + oid
    product_url = hit.get("url") or None
    return RawItem(
        source="hackernews",
        external_id=oid,
        url=product_url or hn_url,
        title=title,
        text=hit.get("story_text") or "",
        published_at=iso_date_from_ts(hit.get("created_at_i")),
        kind="launch",
        points=hit.get("points"),
        extra={
            "hn_url": hn_url,
            "author": hit.get("author"),
            "num_comments": hit.get("num_comments"),
        },
    )


def parse_comment(hit: dict[str, Any], phrase: str) -> RawItem | None:
    oid = str(hit.get("objectID") or "")
    text = hit.get("comment_text") or ""
    if not oid or not text:
        return None
    story_id = hit.get("story_id")
    story_title = hit.get("story_title") or "Hacker News discussion"
    return RawItem(
        source="hackernews",
        external_id=oid,
        url=HN_ITEM + oid,
        title=f"Comment on: {story_title}",
        text=text,
        published_at=iso_date_from_ts(hit.get("created_at_i")),
        kind="comment",
        parent_url=(HN_ITEM + str(story_id)) if story_id else None,
        points=hit.get("points"),
        extra={
            "matched_phrase": phrase,
            "story_url": hit.get("story_url"),
            "author": hit.get("author"),
        },
    )


class HackerNewsSource(HttpSource):
    name = "hn"
    card_source = "hackernews"

    async def _pages(
        self, params: dict[str, Any], max_pages: int
    ) -> AsyncIterator[dict[str, Any]]:
        for page in range(max_pages):
            data = await self.get_json(self.config["launches_url"], {**params, "page": page})
            hits = (data or {}).get("hits") or []
            for hit in hits:
                yield hit
            nb_pages = int((data or {}).get("nbPages") or 0)
            if not hits or page + 1 >= nb_pages:
                return

    async def fetch(
        self, since: date | None, query: str | None, limit: int | None
    ) -> AsyncIterator[RawItem]:
        cfg = self.config
        per_page = int(cfg.get("hits_per_page", 100))
        numeric = f"created_at_i>{_since_ts(since)}"
        count = 0

        launch_params: dict[str, Any] = {
            "tags": "show_hn",
            "hitsPerPage": per_page,
            "numericFilters": numeric,
        }
        if query:
            launch_params["query"] = query
        async for hit in self._pages(launch_params, int(cfg.get("max_launch_pages", 10))):
            item = parse_launch(hit)
            if item is None:
                continue
            yield item
            count += 1
            if limit is not None and count >= limit:
                return

        phrases = [query] if query else list(cfg.get("complaint_phrases", []))
        for phrase in phrases:
            params = {
                "tags": "comment",
                "query": f'"{phrase}"',
                "hitsPerPage": per_page,
                "numericFilters": numeric,
            }
            async for hit in self._pages(params, int(cfg.get("max_comment_pages", 2))):
                item = parse_comment(hit, phrase)
                if item is None:
                    continue
                yield item
                count += 1
                if limit is not None and count >= limit:
                    return
