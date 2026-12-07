"""Reddit via the official Data API (oauth.reddit.com /r/<sub>/new) for SideProject, startups, SaaS.

The scraping endpoint www.reddit.com/r/<sub>/new.json is disallowed by Reddit's robots.txt (M5
refused it with robots_disallowed), so the source uses the OAuth API host. M5 holds
REDDIT_CLIENT_ID / REDDIT_CLIENT_SECRET and attaches an app-only token; the scouts pod never sees
them. The source runs only when REDDIT_ENABLED=1 (set on the scout-reddit CronJob) or when the
credentials happen to be in this pod's environment (docker compose passes .env to every service).
"""

import logging
import os
from collections.abc import AsyncIterator
from datetime import date
from typing import Any

from .base import HttpSource, RawItem, iso_date_from_ts

log = logging.getLogger(__name__)
API_BASE = "https://oauth.reddit.com"
LINK_BASE = "https://www.reddit.com"


def enabled() -> bool:
    flag = os.environ.get("REDDIT_ENABLED", "").strip().lower() in {"1", "true", "yes"}
    return flag or bool(os.environ.get("REDDIT_CLIENT_ID", "").strip())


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
        if not enabled():
            log.info("reddit: REDDIT_ENABLED not set (no API credentials), skipping source")
            return
        cfg = self.config
        base = cfg.get("base_url", API_BASE).rstrip("/")
        link_base = cfg.get("link_base_url", LINK_BASE).rstrip("/")
        # the API host serves JSON at /new; the old public host needed the .json suffix
        suffix = "" if base.startswith(API_BASE) else ".json"
        count = 0
        q = query.lower() if query else None
        for sub in cfg.get("subreddits", []):
            after: str | None = None
            for _ in range(int(cfg.get("max_pages", 3))):
                params: dict[str, Any] = {"limit": int(cfg.get("page_size", 100)), "raw_json": 1}
                if after:
                    params["after"] = after
                data = await self.get_json(f"{base}/r/{sub}/new{suffix}", params)
                listing = (data or {}).get("data") or {}
                children = listing.get("children") or []
                too_old = False
                for child in children:
                    item = parse_post(child.get("data") or {}, link_base)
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
