"""Run scout sources independently and write raw JSONL files.

* Each source runs in isolation: an exception is caught, traced, counted in
  scout_errors_total{source} and never stops the other sources. Items fetched before the
  failure are still written.
* 3 consecutive failed runs mark a source `degraded` (shown in /ready detail and /status);
  readiness itself stays true.
* Output: $DATA_DIR/raw/<source>/<YYYY-MM-DD>.jsonl, appended, de-duplicated by external_id
  within the file.
"""

import asyncio
import json
import logging
import os
from dataclasses import asdict, dataclass, field
from datetime import UTC, date, datetime
from functools import lru_cache
from pathlib import Path
from typing import Any

import yaml
from prometheus_client import Counter

from common.http import ServiceClient
from common.settings import get_settings
from common.tracing import Tracer

from .sources import SOURCE_CLASSES, HttpSource, RawItem, Source

log = logging.getLogger(__name__)

SCOUT_ERRORS = Counter("scout_errors_total", "Scout source failures", ["source"])
SCOUT_ITEMS = Counter("scout_items_total", "Raw items written by scouts", ["source"])
DEGRADED_AFTER = 3
CONFIG_PATH = Path(__file__).resolve().parent / "sources_config.yaml"


@lru_cache
def load_sources_config(path: str | None = None) -> dict[str, Any]:
    with Path(path or CONFIG_PATH).open(encoding="utf-8") as f:
        return yaml.safe_load(f) or {}


def data_dir() -> Path:
    return Path(os.environ.get("DATA_DIR", "/data"))


def default_since(config: dict[str, Any]) -> date | None:
    value = config.get("default_since")
    return date.fromisoformat(str(value)) if value else None


@dataclass
class RunResult:
    source: str
    fetched: int = 0
    written: int = 0
    errors: int = 0
    error: str | None = None
    path: str | None = None


@dataclass
class SourceStatus:
    consecutive_failures: int = 0
    degraded: bool = False
    last_run: str | None = None
    last_error: str | None = None
    last_fetched: int = 0
    last_written: int = 0
    total_errors: int = 0


@dataclass
class StatusStore:
    """In-memory status per source; mirrored to Redis (hash scouts:status) when given."""

    redis: Any = None
    sources: dict[str, SourceStatus] = field(default_factory=dict)

    def get(self, name: str) -> SourceStatus:
        return self.sources.setdefault(name, SourceStatus())

    async def record(self, result: RunResult) -> SourceStatus:
        st = self.get(result.source)
        st.last_run = datetime.now(UTC).isoformat()
        st.last_fetched = result.fetched
        st.last_written = result.written
        if result.errors:
            st.consecutive_failures += 1
            st.total_errors += 1
            st.last_error = result.error
        else:
            st.consecutive_failures = 0
            st.last_error = None
        st.degraded = st.consecutive_failures >= DEGRADED_AFTER
        if self.redis is not None:
            try:
                await self.redis.hset("scouts:status", result.source, json.dumps(asdict(st)))
            except Exception as e:  # status mirroring is best-effort
                log.warning("could not write scout status to redis: %r", e)
        return st

    def degraded(self) -> list[str]:
        return sorted(n for n, s in self.sources.items() if s.degraded)

    def snapshot(self) -> dict[str, Any]:
        return {n: asdict(s) for n, s in sorted(self.sources.items())}


class JsonlWriter:
    def __init__(self, root: Path) -> None:
        self.root = root

    def path_for(self, source: str, day: date | None = None) -> Path:
        day = day or datetime.now(UTC).date()
        return self.root / "raw" / source / f"{day.isoformat()}.jsonl"

    def write(self, source: str, items: list[RawItem], day: date | None = None) -> tuple[int, Path]:
        path = self.path_for(source, day)
        path.parent.mkdir(parents=True, exist_ok=True)
        seen: set[str] = set()
        if path.exists():
            with path.open(encoding="utf-8") as f:
                for line in f:
                    line = line.strip()
                    if not line:
                        continue
                    try:
                        seen.add(str(json.loads(line)["external_id"]))
                    except (json.JSONDecodeError, KeyError, TypeError):
                        continue
        written = 0
        with path.open("a", encoding="utf-8") as f:
            for item in items:
                if item.external_id in seen:
                    continue
                seen.add(item.external_id)
                f.write(item.model_dump_json() + "\n")
                written += 1
        return written, path


def build_source(
    name: str,
    tools: ServiceClient,
    *,
    run_id: str | None = None,
    config: dict[str, Any] | None = None,
) -> HttpSource:
    cfg_all = config if config is not None else load_sources_config()
    cls = SOURCE_CLASSES[name]
    cfg = dict(cfg_all.get(name, {}))
    return cls(
        tools,
        cfg,
        run_id=run_id,
        tracer=Tracer(run_id, f"scout_{name}"),
        min_interval_s=float(cfg.get("min_interval_s", 0.0)),
    )


async def run_source(
    source: Source,
    *,
    since: date | None,
    query: str | None,
    limit: int | None,
    writer: JsonlWriter,
    status: StatusStore,
    tracer: Tracer | None = None,
) -> RunResult:
    name = source.name
    result = RunResult(source=name)
    items: list[RawItem] = []
    tracer = tracer or Tracer(getattr(source, "run_id", None), f"scout_{name}")
    try:
        async with tracer.step(
            "decision",
            tool=f"scout:{name}",
            input=json.dumps({"since": str(since), "query": query, "limit": limit}),
        ) as rec:
            async for item in source.fetch(since, query, limit):
                items.append(item)
            rec.output = f"fetched={len(items)}"
    except Exception as e:  # isolation: one source never stops the others
        result.errors = 1
        result.error = repr(e)[:500]
        SCOUT_ERRORS.labels(name).inc()
        log.exception("scout source %s failed after %d items", name, len(items))
    result.fetched = len(items)
    try:
        written, path = writer.write(name, items)
        result.written = written
        result.path = str(path)
        SCOUT_ITEMS.labels(name).inc(written)
    except OSError as e:
        result.errors += 1
        result.error = (result.error or "") + f" write failed: {e!r}"
        SCOUT_ERRORS.labels(name).inc()
        log.exception("could not write raw items for %s", name)
    await status.record(result)
    return result


async def run_sources(
    sources: list[Source],
    *,
    since: date | None,
    query: str | None = None,
    limit: int | None = None,
    writer: JsonlWriter,
    status: StatusStore,
) -> list[RunResult]:
    tasks = [
        run_source(s, since=since, query=query, limit=limit, writer=writer, status=status)
        for s in sources
    ]
    return list(await asyncio.gather(*tasks))


def resolve_names(source: str) -> list[str]:
    if source == "all":
        return list(SOURCE_CLASSES)
    if source not in SOURCE_CLASSES:
        raise ValueError(f"unknown source {source!r}; use one of {sorted(SOURCE_CLASSES)} or all")
    return [source]


async def run(
    source: str,
    *,
    since: date | None = None,
    query: str | None = None,
    limit: int | None = None,
    run_id: str | None = None,
    root: Path | None = None,
    status: StatusStore | None = None,
    tools: ServiceClient | None = None,
) -> list[RunResult]:
    names = resolve_names(source)
    config = load_sources_config()
    since = since or default_since(config)
    own_client = tools is None
    client = tools or ServiceClient(get_settings().tools_url, name="tools", timeout=60)
    try:
        sources: list[Source] = [
            build_source(n, client, run_id=run_id, config=config) for n in names
        ]
        return await run_sources(
            sources,
            since=since,
            query=query,
            limit=limit,
            writer=JsonlWriter(root or data_dir()),
            status=status or StatusStore(),
        )
    finally:
        if own_client:
            await client.aclose()
