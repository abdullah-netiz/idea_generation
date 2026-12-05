"""Recorded-response harness for behaviour tests.

- load_recordings("name") reads tests/behaviour/recordings/name.jsonl (TraceRecord lines, the
  same format agentops writes to $TRACE_DIR/<run_id>.jsonl) into a common.replay.ReplayStore.
- install_replay_store(monkeypatch, store) makes LLMClient (and anything calling
  common.replay.get_replay_store) answer from the recording instead of calling M5.
- FakeTools is an in-process fake of M5 POST /fetch; FakeTools.client() returns a real
  common.http.ServiceClient wired to it through httpx.MockTransport.
- scout_source() is the generic scout pattern (fetch via M5 -> parse list -> count errors)
  kept local so these tests do not depend on services/scouts.
"""

import json
from collections.abc import Callable
from pathlib import Path
from typing import Any

import httpx
from common.http import ServiceClient, ServiceError, fetch_via_tools
from common.replay import ReplayStore
from contracts import TraceRecord

RECORDINGS_DIR = Path(__file__).resolve().parent / "recordings"
TOOLS_BASE = "http://tools.test"


# ---------------- recordings ----------------
def recording_path(name: str) -> Path:
    return RECORDINGS_DIR / (name if name.endswith(".jsonl") else f"{name}.jsonl")


def load_records(*names: str) -> list[TraceRecord]:
    records: list[TraceRecord] = []
    for name in names:
        with recording_path(name).open(encoding="utf-8") as f:
            for line in f:
                line = line.strip()
                if line:
                    records.append(TraceRecord.model_validate(json.loads(line)))
    return records


def load_recordings(*names: str) -> ReplayStore:
    return ReplayStore(load_records(*names))


def install_replay_store(monkeypatch: Any, store: ReplayStore | None) -> None:
    """Patch both the definition and the name imported into common.llm."""
    import common.llm
    import common.replay

    def getter() -> ReplayStore | None:
        return store

    monkeypatch.setattr(common.replay, "get_replay_store", getter)
    monkeypatch.setattr(common.llm, "get_replay_store", getter)


# ---------------- fake M5 ----------------
Responder = Callable[[dict[str, Any]], httpx.Response]


class FakeTools:
    """Fake M5 /fetch. Register per-URL answers; unknown URLs get 403 domain_not_allowed."""

    def __init__(self) -> None:
        self.routes: dict[str, Responder] = {}
        self.calls: list[dict[str, Any]] = []

    def add(
        self,
        url: str,
        body: str | Any = "",
        *,
        status: int = 200,
        content_type: str = "application/json",
        removed_spans: int = 0,
        from_cache: bool = False,
    ) -> None:
        """Answer M5-style: HTTP 200 with {status, url, content_type, body, ...}."""
        text = body if isinstance(body, str) else json.dumps(body)

        def respond(payload: dict[str, Any]) -> httpx.Response:
            return httpx.Response(
                200,
                json={
                    "status": status,
                    "url": url,
                    "content_type": content_type,
                    "body": text,
                    "from_cache": from_cache,
                    "sanitised": removed_spans > 0,
                    "removed_spans": removed_spans,
                    "bytes": len(text.encode("utf-8")),
                },
            )

        self.routes[url] = respond

    def add_error(self, url: str, http_status: int, error: str) -> None:
        """Answer with an M5 error, e.g. (429, "budget_exceeded")."""
        self.routes[url] = lambda payload: httpx.Response(http_status, json={"error": error})

    def add_raise(self, url: str, exc: Exception) -> None:
        """Simulate a transport failure (e.g. httpx.ReadTimeout) for this URL."""

        def boom(payload: dict[str, Any]) -> httpx.Response:
            raise exc

        self.routes[url] = boom

    def handler(self, request: httpx.Request) -> httpx.Response:
        assert request.url.path == "/fetch", f"unexpected M5 path {request.url.path}"
        payload = json.loads(request.content)
        self.calls.append(payload)
        respond = self.routes.get(payload["url"])
        if respond is None:
            return httpx.Response(403, json={"error": "domain_not_allowed"})
        return respond(payload)

    def transport(self) -> httpx.MockTransport:
        return httpx.MockTransport(self.handler)

    def client(self, retries: int = 0) -> ServiceClient:
        return ServiceClient(TOOLS_BASE, transport=self.transport(), retries=retries, name="tools")


# ---------------- generic scout pattern ----------------
LIST_KEYS = ("hits", "items", "data", "results", "children")


def extract_items(body: Any) -> list[Any]:
    """M5 body (str or parsed) -> list of items. Empty body / no list -> []."""
    if body is None or body == "":
        return []
    data = json.loads(body) if isinstance(body, str) else body
    if isinstance(data, list):
        return data
    if isinstance(data, dict):
        for key in LIST_KEYS:
            if isinstance(data.get(key), list):
                return list(data[key])
    return []


async def scout_source(
    tools: ServiceClient, url: str, *, source: str = "test", run_id: str | None = None
) -> dict[str, Any]:
    """Fetch one source page via M5 and count items; failures are counted, never raised."""
    out: dict[str, Any] = {
        "source": source,
        "fetched": 0,
        "errors": 0,
        "items": [],
        "error_detail": None,
    }
    try:
        resp = await fetch_via_tools(
            tools, url, kind="json", run_id=run_id, agent=f"scout_{source}"
        )
    except ServiceError as e:
        out["errors"] += 1
        out["error_detail"] = str(e)
        return out
    try:
        items = extract_items(resp.get("body"))
    except json.JSONDecodeError as e:
        out["errors"] += 1
        out["error_detail"] = f"invalid JSON: {e}"
        return out
    out["items"] = items
    out["fetched"] = len(items)
    return out
