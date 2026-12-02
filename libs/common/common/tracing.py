"""Trace every agent step, tool call and model call under one run id (Guide §2.3, §7).

    tracer = Tracer(run_id, agent="competition_scorer")
    async with tracer.step("llm_call", tool="score", input=prompt) as rec:
        result = await llm.complete(...)
        rec.output = result.text
        rec.tokens_in, rec.tokens_out, rec.cost_usd, rec.model = ...

Each finished step is printed as one JSON line on stdout and sent (fire-and-forget) to M13.
"""

import asyncio
import logging
import time
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from dataclasses import dataclass, field
from datetime import UTC, datetime

import httpx

from contracts import TraceRecord

from .metrics import AGENT_LATENCY, AGENT_STEPS, COST_USD, TOKENS
from .settings import get_settings

log = logging.getLogger(__name__)
_background: set[asyncio.Task] = set()
_last_step_id = 0


def new_step_id() -> int:
    """Unique, increasing step id (microsecond clock, never repeats inside a process)."""
    global _last_step_id
    sid = time.time_ns() // 1000
    if sid <= _last_step_id:
        sid = _last_step_id + 1
    _last_step_id = sid
    return sid


@dataclass
class StepRecorder:
    run_id: str
    agent: str
    kind: str
    tool: str | None
    input: str
    parent_step: int | None
    step_id: int = field(default_factory=new_step_id)
    output: str = ""
    tokens_in: int = 0
    tokens_out: int = 0
    cost_usd: float = 0.0
    retries: int = 0
    model: str | None = None
    cache_hit: bool = False
    error: str | None = None
    _start: float = field(default_factory=time.perf_counter)

    def to_trace(self) -> TraceRecord:
        return TraceRecord(
            run_id=self.run_id,
            step_id=self.step_id,
            parent_step=self.parent_step,
            agent=self.agent,
            kind=self.kind,  # type: ignore[arg-type]
            tool=self.tool,
            input=self.input,
            output=self.output,
            tokens_in=self.tokens_in,
            tokens_out=self.tokens_out,
            cost_usd=self.cost_usd,
            latency_ms=int((time.perf_counter() - self._start) * 1000),
            retries=self.retries,
            model=self.model,
            cache_hit=self.cache_hit,
            error=self.error,
            ts=datetime.now(UTC),
        )


class Tracer:
    def __init__(
        self,
        run_id: str | None,
        agent: str,
        *,
        sink: str | None = None,
        agentops_url: str | None = None,
        budget_redis=None,  # type: ignore[no-untyped-def]  # optional redis client: records usage
    ) -> None:
        s = get_settings()
        self.run_id = run_id or "no-run"
        self.agent = agent
        self.sink = sink or s.trace_sink
        self.agentops_url = (agentops_url or s.agentops_url).rstrip("/")
        self.budget_redis = budget_redis
        self.records: list[TraceRecord] = []  # kept for tests and for callers that need them

    @asynccontextmanager
    async def step(
        self,
        kind: str,
        tool: str | None = None,
        input: str = "",
        parent: int | None = None,
    ) -> AsyncIterator[StepRecorder]:
        rec = StepRecorder(self.run_id, self.agent, kind, tool, input, parent)
        try:
            yield rec
        except Exception as e:
            rec.error = repr(e)[:500]
            raise
        finally:
            await self._finish(rec)

    async def event(self, message: str, output: str = "", parent: int | None = None) -> int:
        """Record a single instantaneous 'decision' step (e.g. a state transition)."""
        async with self.step("decision", tool=message, parent=parent) as rec:
            rec.output = output
        return rec.step_id

    async def _finish(self, rec: StepRecorder) -> None:
        record = rec.to_trace()
        self.records.append(record)
        status = "error" if record.error else "ok"
        AGENT_STEPS.labels(record.agent, record.kind, status).inc()
        AGENT_LATENCY.labels(record.agent, record.kind).observe(record.latency_ms / 1000)
        if record.cost_usd:
            COST_USD.labels(record.agent, record.model or "unknown").inc(record.cost_usd)
        if record.tokens_in:
            TOKENS.labels(record.agent, "in").inc(record.tokens_in)
        if record.tokens_out:
            TOKENS.labels(record.agent, "out").inc(record.tokens_out)
        print(record.model_dump_json(), flush=True)
        if self.budget_redis is not None and self.run_id != "no-run":
            await self._record_usage(record)
        if self.sink == "http":
            task = asyncio.create_task(self._post(record))
            _background.add(task)
            task.add_done_callback(_background.discard)

    async def _record_usage(self, record: TraceRecord) -> None:
        key = f"budget:{record.run_id}"
        try:
            pipe = self.budget_redis.pipeline()
            pipe.hincrby(key, "steps", 1)
            pipe.hincrby(key, "tokens", record.tokens_in + record.tokens_out)
            pipe.hincrbyfloat(key, "cost", record.cost_usd)
            pipe.expire(key, 7 * 24 * 3600)
            await pipe.execute()
        except Exception as e:  # usage accounting must never break the step
            log.warning("could not record usage: %r", e)

    async def _post(self, record: TraceRecord) -> None:
        try:
            async with httpx.AsyncClient(timeout=3) as client:
                await client.post(
                    f"{self.agentops_url}/trace", json=record.model_dump(mode="json")
                )
        except Exception as e:  # tracing is fire-and-forget
            log.debug("trace post failed: %r", e)


async def drain_background_traces(timeout: float = 5.0) -> None:
    """Wait for pending trace posts (used at shutdown and in tests)."""
    if _background:
        await asyncio.wait(list(_background), timeout=timeout)
