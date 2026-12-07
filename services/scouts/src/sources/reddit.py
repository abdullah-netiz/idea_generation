"""Reddit public listing JSON (/r/<sub>/new.json) for SideProject, startups, SaaS."""

from collections.abc import AsyncIterator
from datetime import date
from typing import Any

from .base import HttpSource, RawItem, iso_date_from_ts


def parse_post(d: dict[str, Any], base_url: str = "https://www.reddit.com") -> RawItem | None:
    name = d.get("name") or (f"t3_{d['id']}" if d.get("id") else None)
    title = (d.get("title") or "").strip()
    permalink = d.get("permalink")
    if not name or not title or not permalink:
        return None
    link = d.get("url") if not d.get("is_self", True) else None
    return RawItem(
        source="reddit",
        external_id=name,
        url=base_url.rstrip("/") + permalink,
        title=title,
        text=d.get("selftext") or "",
        published_at=iso_date_from_ts(d.get("created_utc")),
        kind="post",
        points=d.get("score"),
        extra={
            "subreddit": d.get("subreddit"),
            "num_comments": d.get("num_comments"),
            "link_url": link,
            "flair": d.get("link_flair_text"),
        },
    )


class RedditSource(HttpSource):
    name = "reddit"
    card_source = "reddit"

    async def fetch(
        self, since: date | None, query: str | None, limit: int | None
    ) -> AsyncIterator[RawItem]:
        cfg = self.config
        base = cfg.get("base_url", "https://www.reddit.com").rstrip("/")
        count = 0
        q = query.lower() if query else None
        for sub in cfg.get("subreddits", []):
            after: str | None = None
            for _ in range(int(cfg.get("max_pages", 3))):
                params: dict[str, Any] = {"limit": int(cfg.get("page_size", 100)), "raw_json": 1}
                if after:
                    params["after"] = after
                data = await self.get_json(f"{base}/r/{sub}/new.json", params)
                listing = (data or {}).get("data") or {}
                children = listing.get("children") or []
                too_old = False
                for child in children:
                    item = parse_post(child.get("data") or {}, base)
                    if item is None:
                        continue
                    published = date.fromisoformat(item.published_at) if item.published_at else None
                    if since and published and published < since:
                        too_old = True  # listing is newest first
                        break
                    if q and q not in f"{item.title} {item.text}".lower():
                        continue
                    yield item
                    count += 1
                    if limit is not None and count >= limit:
                        return
                after = listing.get("after")
                if too_old or not after or not children:
                    break
