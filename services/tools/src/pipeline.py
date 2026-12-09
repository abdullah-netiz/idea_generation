"""The M5 /fetch pipeline, in order (A-05):

allow-list -> budget -> cache -> robots.txt -> rate limit -> fetch -> sanitise -> trace + metrics

kind=llm skips budget pages, cache, robots and sanitising, but is still allow-listed (host must
be marked `llm: true`), rate-limited, traced and measured.
"""

import asyncio
import hashlib
import json
import logging
import math
import os
import time
from collections.abc import Awaitable, Callable, Mapping
from typing import Any
from urllib.parse import urljoin

import httpx
from common.budget import Budget, BudgetError
from common.cache import fetch_key, get_json, set_json
from common.metrics import INJECTIONS_BLOCKED
from common.tracing import StepRecorder, Tracer

from .allowlist import AllowList, DomainPolicy, host_of
from .fetcher import Upstream, UpstreamError, fetch_with_retries
from .metrics import FETCH_LATENCY, FETCH_REQUESTS
from .ratelimit import RateLimiter
from .robots import RobotsChecker
from .sanitiser import sanitise_body
from .schemas import FetchRequest, FetchResponse

log = logging.getLogger(__name__)

DEFAULT_USER_AGENT = "idea-generator-student-project/0.1"
# Host -> environment variable holding a bearer token M5 attaches for that host.
AUTH_TOKEN_ENV: dict[str, str] = {
    "api.github.com": "GITHUB_TOKEN",
    "api.producthunt.com": "PRODUCTHUNT_TOKEN",
}
# Caller-supplied headers that must never be forwarded.
BLOCKED_HEADERS = frozenset(
    {
        "host",
        "content-length",
        "transfer-encoding",
        "connection",
        "keep-alive",
        "upgrade",
        "proxy-authorization",
        "te",
        "trailer",
        "user-agent",
        "cookie",
    }
)
REDIRECT_STATUS = frozenset({301, 302, 303, 307, 308})

# Reddit's official Data API: app-only OAuth (client-credentials grant). M5 alone holds
# REDDIT_CLIENT_ID / REDDIT_CLIENT_SECRET, gets a token from www.reddit.com and attaches it to
# requests for oauth.reddit.com. The token is cached in Redis until shortly before it expires.
REDDIT_API_HOST = "oauth.reddit.com"
REDDIT_TOKEN_URL = "https://www.reddit.com/api/v1/access_token"
REDDIT_TOKEN_KEY = "tools:reddit:app_token"


class ToolError(Exception):
    """A refusal or failure that maps to an HTTP error of POST /fetch."""

    def __init__(
        self, status: int, error: str, detail: str, headers: dict[str, str] | None = None
    ) -> None:
        super().__init__(f"{status} {error}: {detail}")
        self.status = status
        self.error = error
        self.detail = detail
        self.headers = headers


def effective_url(url: str, params: Mapping[str, Any] | None) -> str:
    """The URL actually requested: query params merged in, sorted for a stable cache key."""
    u = httpx.URL(url)
    if params:
        u = u.copy_merge_params(dict(sorted(params.items())))
    return str(u)


class FetchPipeline:
    def __init__(
        self,
        redis,  # type: ignore[no-untyped-def]
        http: httpx.AsyncClient,
        allowlist: AllowList,
        *,
        user_agent: str | None = None,
        env: Mapping[str, str] | None = None,
        sleep: Callable[[float], Awaitable[None]] = asyncio.sleep,
    ) -> None:
        self.redis = redis
        self.http = http
        self.allowlist = allowlist
        self.settings = allowlist.settings
        self.env = env if env is not None else os.environ
        self.user_agent = user_agent or self.env.get("SCOUT_USER_AGENT") or DEFAULT_USER_AGENT
        self.sleep = sleep
        self.ratelimiter = RateLimiter(redis, sleep=sleep)
        self.robots = RobotsChecker(
            redis,
            http,
            user_agent=self.user_agent,
            ttl_s=self.settings.robots_ttl_s,
            timeout_s=self.settings.timeout_s,
        )

    # ------------------------------------------------------------------ entry point
    async def run(self, req: FetchRequest) -> FetchResponse:
        policy = self.allowlist.policy_for(req.url)
        domain = policy.host if policy else "not_allowed"  # bounded metric label cardinality
        tool = "llm" if req.kind == "llm" else "fetch"
        tracer = Tracer(req.run_id, "tools")
        start = time.perf_counter()
        status_label = "error"
        try:
            async with tracer.step("tool_call", tool=tool, input=req.url) as rec:
                resp = await self._run(req, policy, rec)
                status_label = "cache_hit" if resp.from_cache else str(resp.status)
                rec.cache_hit = resp.from_cache
                rec.output = (
                    f"agent={req.agent} kind={req.kind} status={resp.status} bytes={resp.bytes} "
                    f"from_cache={resp.from_cache} removed_spans={resp.removed_spans}"
                )
                return resp
        except ToolError as e:
            status_label = e.error
            raise
        finally:
            FETCH_REQUESTS.labels(domain, status_label).inc()
            FETCH_LATENCY.labels(domain).observe(time.perf_counter() - start)

    async def _run(
        self, req: FetchRequest, policy: DomainPolicy | None, rec: StepRecorder
    ) -> FetchResponse:
        # 1. allow-list
        if policy is None:
            raise ToolError(
                403, "domain_not_allowed", f"host {host_of(req.url)!r} is not on the allow-list"
            )
        if req.kind == "llm" and not policy.llm:
            raise ToolError(403, "domain_not_allowed", f"{policy.host} is not an LLM provider")
        if req.kind != "llm" and policy.llm:
            raise ToolError(403, "domain_not_allowed", f"{policy.host} accepts kind=llm only")

        if req.kind == "llm":
            return await self._llm(req, policy, rec)
        if req.graphql is not None and not policy.graphql:
            raise ToolError(403, "graphql_not_allowed", f"{policy.host} does not accept GraphQL")

        # 2. budget (one page per network fetch)
        budget = Budget(self.redis, req.run_id) if req.run_id else None
        if budget is not None:
            try:
                await budget.check(pages=1)
            except BudgetError as e:
                raise ToolError(429, "budget_exceeded", str(e)) from e

        # 3. cache
        target = effective_url(req.url, req.params)
        if req.graphql is not None:
            gql = json.dumps(req.graphql, sort_keys=True, separators=(",", ":"))
            key = fetch_key(f"{target}#graphql:{hashlib.sha1(gql.encode()).hexdigest()}")
        else:
            key = fetch_key(target)
        cached = await get_json(self.redis, key, "fetch")
        if isinstance(cached, dict) and cached.get("kind") == req.kind:
            data = dict(cached["response"])
            data["from_cache"] = True
            return FetchResponse.model_validate(data)

        # 4. robots.txt
        if policy.robots and not await self.robots.allowed(target):
            raise ToolError(403, "robots_disallowed", f"robots.txt of {policy.host} disallows it")

        # 5. rate limit
        await self._throttle(policy)

        # 6. fetch (following redirects only to allow-listed hosts)
        upstream = await self._get(target, policy, req.headers, graphql=req.graphql)
        if budget is not None:
            await budget.record(pages=1)
        rec.retries = upstream.retries
        if upstream.status == 429 or upstream.status >= 500:
            raise ToolError(502, "upstream_error", f"{policy.host} returned {upstream.status}")

        # 7. sanitise
        body, removed = sanitise_body(req.kind, upstream.text())
        if removed:
            INJECTIONS_BLOCKED.labels(policy.host).inc(removed)
            log.info("removed %d instruction-like spans from %s", removed, policy.host)

        resp = FetchResponse(
            status=upstream.status,
            url=target,
            content_type=upstream.content_type,
            body=body,
            from_cache=False,
            sanitised=True,
            removed_spans=removed,
            bytes=len(upstream.content),
        )
        if upstream.status == 200 and not upstream.truncated:
            await set_json(
                self.redis,
                key,
                {"kind": req.kind, "response": resp.model_dump()},
                self.settings.cache_ttl_s,
            )
        return resp

    # ------------------------------------------------------------------ steps
    async def _throttle(self, policy: DomainPolicy) -> None:
        ok, wait = await self.ratelimiter.acquire(
            policy.host, policy.rate_per_s, policy.burst, self.settings.rate_wait_max_s
        )
        if not ok:
            retry_after = str(max(1, math.ceil(min(wait, 3600.0))))
            raise ToolError(
                429,
                "rate_limited",
                f"rate limit for {policy.host} reached; retry in {retry_after}s",
                headers={"Retry-After": retry_after},
            )

    def _headers(self, host: str, caller: Mapping[str, str]) -> dict[str, str]:
        headers = {k: v for k, v in caller.items() if k.lower() not in BLOCKED_HEADERS}
        headers["User-Agent"] = self.user_agent
        env_name = AUTH_TOKEN_ENV.get(host)
        if env_name and not any(k.lower() == "authorization" for k in headers):
            token = self.env.get(env_name)
            if token:
                headers["Authorization"] = f"Bearer {token}"
        return headers

    async def _reddit_token(self) -> str | None:
        """App-only OAuth token for oauth.reddit.com, or None when no credentials are set."""
        client_id = self.env.get("REDDIT_CLIENT_ID")
        secret = self.env.get("REDDIT_CLIENT_SECRET")
        if not client_id or not secret:
            return None
        cached = await self.redis.get(REDDIT_TOKEN_KEY)
        if cached:
            return str(cached)
        try:
            resp = await self.http.post(
                REDDIT_TOKEN_URL,
                data={"grant_type": "client_credentials"},
                auth=(client_id, secret),
                headers={"User-Agent": self.user_agent},
                timeout=self.settings.timeout_s,
            )
        except httpx.HTTPError as e:
            raise ToolError(502, "upstream_error", f"reddit token request failed: {e}") from e
        if resp.status_code != 200:
            raise ToolError(
                502, "upstream_error", f"reddit token request returned {resp.status_code}"
            )
        try:
            data = resp.json()
            token = str(data["access_token"])
            ttl = max(60, int(data.get("expires_in", 3600)) - 120)
        except (ValueError, KeyError, TypeError, json.JSONDecodeError) as e:
            raise ToolError(502, "upstream_error", "reddit token response was malformed") from e
        await self.redis.set(REDDIT_TOKEN_KEY, token, ex=ttl)
        return token

    async def _request_headers(self, host: str, caller: Mapping[str, str]) -> dict[str, str]:
        headers = self._headers(host, caller)
        if host == REDDIT_API_HOST and not any(k.lower() == "authorization" for k in headers):
            token = await self._reddit_token()
            if token:
                headers["Authorization"] = f"bearer {token}"
        return headers

    async def _get(
        self,
        url: str,
        policy: DomainPolicy,
        caller: Mapping[str, str],
        *,
        graphql: dict[str, Any] | None = None,
    ) -> Upstream:
        current_url, current = url, policy
        for _hop in range(self.settings.max_redirects + 1):
            headers = await self._request_headers(current.host, caller if current is policy else {})
            try:
                up = await fetch_with_retries(
                    self.http,
                    "POST" if graphql is not None else "GET",
                    current_url,
                    headers=headers,
                    json_body=graphql,
                    timeout=current.timeout_s or self.settings.timeout_s,
                    retries=self.settings.retries,
                    backoff_s=self.settings.backoff_s,
                    max_retry_after_s=self.settings.max_retry_after_s,
                    max_bytes=current.max_bytes or self.settings.max_bytes,
                    sleep=self.sleep,
                )
            except UpstreamError as e:
                raise ToolError(502, "upstream_error", f"{current.host}: {e}") from e
            location = up.headers.get("location")
            if up.status not in REDIRECT_STATUS or not location:
                return up
            if graphql is not None:
                raise ToolError(502, "upstream_error", f"{current.host} redirected a GraphQL POST")
            next_url = urljoin(current_url, location)
            next_policy = self.allowlist.policy_for(next_url)
            if next_policy is None or next_policy.llm:
                raise ToolError(
                    403,
                    "domain_not_allowed",
                    f"redirect to {host_of(next_url)!r} is not on the allow-list",
                )
            if next_policy.host != current.host:
                await self._throttle(next_policy)
            current_url, current = next_url, next_policy
        raise ToolError(502, "upstream_error", "too many redirects")

    async def _llm(
        self, req: FetchRequest, policy: DomainPolicy, rec: StepRecorder
    ) -> FetchResponse:
        await self._throttle(policy)
        target = effective_url(req.url, req.params)
        headers = {
            "User-Agent": self.user_agent,
            "Content-Type": "application/json",
            "Accept": "application/json",
        }
        api_key = self.env.get("HOSTED_LLM_API_KEY")
        if api_key:
            headers["Authorization"] = f"Bearer {api_key}"
        else:
            log.warning("HOSTED_LLM_API_KEY is not set; calling %s without a key", policy.host)
        try:
            up = await fetch_with_retries(
                self.http,
                "POST",
                target,
                headers=headers,
                json_body=req.llm_payload,
                timeout=self.settings.llm_timeout_s,
                retries=self.settings.retries,
                backoff_s=self.settings.backoff_s,
                max_retry_after_s=self.settings.max_retry_after_s,
                max_bytes=self.settings.max_bytes,
                sleep=self.sleep,
            )
        except UpstreamError as e:
            raise ToolError(502, "upstream_error", f"{policy.host}: {e}") from e
        rec.retries = up.retries
        if up.status >= 500:
            raise ToolError(502, "upstream_error", f"{policy.host} returned {up.status}")
        # Provider replies are passed through unsanitised (callers parse the JSON);
        # 4xx (incl. a final 429) is returned in `status` so LLMClient can report it.
        return FetchResponse(
            status=up.status,
            url=target,
            content_type=up.content_type,
            body=up.text(),
            from_cache=False,
            sanitised=False,
            removed_spans=0,
            bytes=len(up.content),
        )
