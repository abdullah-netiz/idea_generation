"""Scout sources. Each one is independent: a failure in one never stops the others."""

from .base import HttpSource, RawItem, Source, SourceError
from .devto import DevToSource
from .github import GitHubSource
from .hn import HackerNewsSource
from .producthunt import ProductHuntSource
from .reddit import RedditSource
from .yc import YCSource

SOURCE_CLASSES: dict[str, type[HttpSource]] = {
    "hn": HackerNewsSource,
    "github": GitHubSource,
    "yc": YCSource,
    "producthunt": ProductHuntSource,
    "reddit": RedditSource,
    "devto": DevToSource,
}

__all__ = [
    "SOURCE_CLASSES",
    "DevToSource",
    "GitHubSource",
    "HackerNewsSource",
    "HttpSource",
    "ProductHuntSource",
    "RawItem",
    "RedditSource",
    "Source",
    "SourceError",
    "YCSource",
]
