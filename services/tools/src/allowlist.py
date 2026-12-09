"""Allow-list of external hosts and fetch settings, read from config/tools.yaml.

Only exact host names listed under `domains:` may be reached. Anything else -> 403.
"""

from dataclasses import dataclass, fields
from typing import Any
from urllib.parse import urlsplit

from common.config import load_config


@dataclass(frozen=True)
class DomainPolicy:
    host: str
    rate_per_s: float
    burst: int
    robots: bool = False
    llm: bool = False
    graphql: bool = False
    max_bytes: int | None = None
    timeout_s: float | None = None


@dataclass(frozen=True)
class FetchSettings:
    timeout_s: float = 10.0
    llm_timeout_s: float = 30.0
    retries: int = 2
    backoff_s: float = 0.5
    max_retry_after_s: float = 5.0
    max_bytes: int = 2_000_000
    rate_wait_max_s: float = 2.0
    cache_ttl_s: int = 21600
    robots_ttl_s: int = 86400
    max_redirects: int = 3

    @classmethod
    def from_dict(cls, raw: dict[str, Any] | None) -> "FetchSettings":
        raw = raw or {}
        kwargs: dict[str, Any] = {}
        for f in fields(cls):
            if f.name in raw and raw[f.name] is not None:
                default = getattr(cls, f.name)
                kwargs[f.name] = type(default)(raw[f.name])
        return cls(**kwargs)


def host_of(url: str) -> str | None:
    """Lower-cased host name of an http(s) URL, or None if the URL is not usable."""
    try:
        parts = urlsplit(url)
        host = parts.hostname
    except ValueError:
        return None
    if parts.scheme not in ("http", "https") or not host:
        return None
    return host.lower().rstrip(".") or None


class AllowList:
    def __init__(self, domains: dict[str, DomainPolicy], settings: FetchSettings) -> None:
        self.domains = domains
        self.settings = settings

    @classmethod
    def from_dict(cls, cfg: dict[str, Any]) -> "AllowList":
        domains: dict[str, DomainPolicy] = {}
        for host, raw in (cfg.get("domains") or {}).items():
            raw = raw or {}
            name = str(host).lower().rstrip(".")
            domains[name] = DomainPolicy(
                host=name,
                rate_per_s=float(raw.get("rate_per_s", 1.0)),
                burst=max(1, int(raw.get("burst", 1))),
                robots=bool(raw.get("robots", False)),
                llm=bool(raw.get("llm", False)),
                graphql=bool(raw.get("graphql", False)),
                max_bytes=int(raw["max_bytes"]) if raw.get("max_bytes") is not None else None,
                timeout_s=float(raw["timeout_s"]) if raw.get("timeout_s") is not None else None,
            )
        return cls(domains, FetchSettings.from_dict(cfg.get("fetch")))

    @classmethod
    def from_config(cls) -> "AllowList":
        return cls.from_dict(load_config("tools"))

    def policy_for(self, url: str) -> DomainPolicy | None:
        host = host_of(url)
        if host is None:
            return None
        return self.domains.get(host)
