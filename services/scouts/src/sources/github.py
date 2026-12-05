"""GitHub search API: popular repos per topic + open "feature request" issues (complaints).

M5 adds `Authorization: Bearer $GITHUB_TOKEN`. The search API allows 30 requests/minute with a
token, so calls are spaced by `min_interval_s` (2 s by default).
"""

from collections.abc import AsyncIterator
from datetime import date
from typing import Any

from .base import HttpSource, RawItem, iso_date_from_str

ACCEPT = {"Accept": "application/vnd.github+json", "X-GitHub-Api-Version": "2022-11-28"}


def repo_html_url(repository_url: str | None) -> str | None:
    """https://api.github.com/repos/o/r -> https://github.com/o/r"""
    prefix = "https://api.github.com/repos/"
    if repository_url and repository_url.startswith(prefix):
        return "https://github.com/" + repository_url[len(prefix) :]
    return None


def parse_repo(r: dict[str, Any], topic: str | None = None) -> RawItem | None:
    if not r.get("id") or not r.get("html_url"):
        return None
    topics = list(r.get("topics") or [])
    description = (r.get("description") or "").strip()
    text = description
    if topics:
        text = f"{description}\nTopics: {', '.join(topics)}".strip()
    return RawItem(
        source="github",
        external_id=str(r["id"]),
        url=r["html_url"],
        title=r.get("full_name") or r.get("name") or "",
        text=text,
        published_at=iso_date_from_str(r.get("created_at")),
        kind="repo",
        points=r.get("stargazers_count"),
        extra={
            "topics": topics,
            "search_topic": topic,
            "homepage": r.get("homepage") or None,
            "language": r.get("language"),
            "pushed_at": r.get("pushed_at"),
            "forks": r.get("forks_count"),
        },
    )


def parse_issue(i: dict[str, Any]) -> RawItem | None:
    if not i.get("id") or not i.get("html_url") or i.get("pull_request"):
        return None
    labels = [lbl.get("name") for lbl in (i.get("labels") or []) if isinstance(lbl, dict)]
    return RawItem(
        source="github",
        external_id=f"issue-{i['id']}",
        url=i["html_url"],
        title=i.get("title") or "",
        text=i.get("body") or "",
        published_at=iso_date_from_str(i.get("created_at")),
        kind="issue",
        parent_url=repo_html_url(i.get("repository_url")),
        points=i.get("comments"),
        extra={"labels": labels, "state": i.get("state")},
    )


class GitHubSource(HttpSource):
    name = "github"
    card_source = "github"

    async def _search(
        self, url: str, q: str, max_pages: int, sort: str
    ) -> AsyncIterator[dict[str, Any]]:
        per_page = int(self.config.get("per_page", 100))
        for page in range(1, max_pages + 1):
            data = await self.get_json(
                url,
                {"q": q, "sort": sort, "order": "desc", "per_page": per_page, "page": page},
                headers=ACCEPT,
            )
            items = (data or {}).get("items") or []
            for it in items:
                yield it
            total = int((data or {}).get("total_count") or 0)
            if len(items) < per_page or page * per_page >= min(total, 1000):
                return

    async def fetch(
        self, since: date | None, query: str | None, limit: int | None
    ) -> AsyncIterator[RawItem]:
        cfg = self.config
        min_stars = int(cfg.get("min_stars", 50))
        seen: set[str] = set()
        count = 0
        pushed = f" pushed:>{since.isoformat()}" if since else ""
        topics = list(cfg.get("topics", []))

        searches: list[tuple[str | None, str]] = []
        if query:
            searches.append((None, f"{query} stars:>{min_stars}{pushed}"))
        else:
            searches.extend((t, f"topic:{t} stars:>{min_stars}{pushed}") for t in topics)

        for topic, q in searches:
            async for r in self._search(
                cfg["search_repos_url"], q, int(cfg.get("max_pages_per_topic", 3)), "updated"
            ):
                item = parse_repo(r, topic)
                if item is None or item.external_id in seen:
                    continue
                seen.add(item.external_id)
                yield item
                count += 1
                if limit is not None and count >= limit:
                    return

        issue_q = cfg.get("issue_query", 'label:"feature request" state:open comments:>3')
        if since:
            issue_q += f" created:>{since.isoformat()}"
        if query:
            issue_q = f"{query} {issue_q}"
        async for i in self._search(
            cfg["search_issues_url"], issue_q, int(cfg.get("max_issue_pages", 3)), "comments"
        ):
            item = parse_issue(i)
            if item is None or item.external_id in seen:
                continue
            seen.add(item.external_id)
            yield item
            count += 1
            if limit is not None and count >= limit:
                return
