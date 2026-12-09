"""Product Hunt GraphQL API v2 (optional).

The token itself is attached by M5 (tools pod), which alone holds PRODUCTHUNT_TOKEN. The source
runs when PRODUCTHUNT_ENABLED=1 (set on the scout-producthunt CronJob, which never gets the
secret) or when PRODUCTHUNT_TOKEN is in this pod's environment (docker compose passes .env).
The API accepts GraphQL only as a POST (a GET returns 404), so the query goes to M5 as
`graphql={"query", "variables"}`; M5 POSTs it because api.producthunt.com is marked
`graphql: true` in config/tools.yaml.
"""

import logging
import os
from collections.abc import AsyncIterator
from datetime import date
from typing import Any

from .base import HttpSource, RawItem, iso_date_from_str

log = logging.getLogger(__name__)

POSTS_QUERY = """
query Posts($first: Int!, $after: String, $postedAfter: DateTime, $topic: String) {
  posts(order: NEWEST, first: $first, after: $after, postedAfter: $postedAfter, topic: $topic) {
    pageInfo { hasNextPage endCursor }
    edges { node {
      id name tagline description url website votesCount commentsCount createdAt
      topics(first: 5) { edges { node { name } } }
    } }
  }
}
""".strip()


def parse_post(node: dict[str, Any]) -> RawItem | None:
    if not node.get("id") or not node.get("name"):
        return None
    ph_url = node.get("url")
    url = node.get("website") or ph_url
    if not url:
        return None
    topics = [
        e["node"]["name"]
        for e in ((node.get("topics") or {}).get("edges") or [])
        if isinstance(e, dict) and e.get("node", {}).get("name")
    ]
    tagline = (node.get("tagline") or "").strip()
    description = (node.get("description") or "").strip()
    return RawItem(
        source="producthunt",
        external_id=str(node["id"]),
        url=url,
        title=node["name"],
        text="\n".join(p for p in (tagline, description) if p),
        published_at=iso_date_from_str(node.get("createdAt")),
        kind="launch",
        points=node.get("votesCount"),
        extra={
            "ph_url": ph_url,
            "tagline": tagline,
            "topics": topics,
            "comments": node.get("commentsCount"),
        },
    )


def enabled() -> bool:
    flag = os.environ.get("PRODUCTHUNT_ENABLED", "").strip().lower() in {"1", "true", "yes"}
    return flag or bool(os.environ.get("PRODUCTHUNT_TOKEN", "").strip())


class ProductHuntSource(HttpSource):
    name = "producthunt"
    card_source = "producthunt"

    async def fetch(
        self, since: date | None, query: str | None, limit: int | None
    ) -> AsyncIterator[RawItem]:
        if not enabled():
            log.info("producthunt: PRODUCTHUNT_ENABLED / PRODUCTHUNT_TOKEN not set, skipping")
            return
        cfg = self.config
        after: str | None = None
        count = 0
        for _ in range(int(cfg.get("max_pages", 10))):
            variables: dict[str, Any] = {"first": int(cfg.get("page_size", 20))}
            if after:
                variables["after"] = after
            if since:
                variables["postedAfter"] = f"{since.isoformat()}T00:00:00Z"
            if query:
                variables["topic"] = query
            data = await self.get_json(
                cfg["graphql_url"], graphql={"query": POSTS_QUERY, "variables": variables}
            )
            posts = ((data or {}).get("data") or {}).get("posts") or {}
            for edge in posts.get("edges") or []:
                item = parse_post(edge.get("node") or {})
                if item is None:
                    continue
                yield item
                count += 1
                if limit is not None and count >= limit:
                    return
            page = posts.get("pageInfo") or {}
            if not page.get("hasNextPage") or not page.get("endCursor"):
                return
            after = page["endCursor"]
