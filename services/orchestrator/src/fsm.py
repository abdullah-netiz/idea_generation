"""Testable plain-Python async state-machine framework for M3."""

from __future__ import annotations

import asyncio
import hashlib
import json
import logging
from collections.abc import Awaitable, Callable
from datetime import UTC, datetime
from typing import Any

from common.cache import TTL_EVENTS_S, events_channel, events_list_key
from common.tracing import Tracer
from contracts import RunEvent, StudentProfile
from contracts.run import RunKind, RunStatusLabel
from pydantic import BaseModel, Field

log = logging.getLogger(__name__)


class PauseRun(Exception):
    """Raised by a step to pause execution in 'waiting_user'."""

    def __init__(self, reason: str) -> None:
        super().__init__(reason)
        self.reason = reason


class StopRun(Exception):
    """Raised on hard budget stop or user decline."""

    def __init__(self, reason: str) -> None:
        super().__init__(reason)
        self.reason = reason


class RunContext(BaseModel):
    run_id: str
    user_id: str = "anon"
    kind: RunKind
    profile: StudentProfile
    idea_id: str = "idea_1"
    version: int = 1
    idea_text: str = ""
    niche_hint: str | None = None
    state: str = "start"
    status: RunStatusLabel = "running"
    data: dict[str, Any] = Field(default_factory=dict)
    step_hashes: dict[str, str] = Field(default_factory=dict)
    answers: dict[str, str] = Field(default_factory=dict)
    approved: bool = False
    declined: bool = False
    result: dict[str, Any] | None = None
    error: str | None = None
    seq: int = 0


def stable_hash(obj: Any) -> str:
    raw = json.dumps(obj, sort_keys=True, default=str)
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()[:16]


class Step:
    def __init__(
        self,
        name: str,
        fn: Callable[[RunContext], Awaitable[str | None]],
        *,
        hash_fn: Callable[[RunContext], Any] | None = None,
        retries: int = 0,
    ) -> None:
        self.name = name
        self.fn = fn
        self.hash_fn = hash_fn
        self.retries = retries


class EventEmitter:
    def __init__(self, redis_client: Any = None) -> None:
        self.redis = redis_client

    async def emit(
        self,
        ctx: RunContext,
        event_type: str,
        message: str,
        *,
        agent: str | None = "orchestrator",
        data: dict[str, Any] | None = None,
        spend_usd: float = 0.0,
    ) -> RunEvent:
        ctx.seq += 1
        ev = RunEvent(
            run_id=ctx.run_id,
            seq=ctx.seq,
            type=event_type,  # type: ignore[arg-type]
            agent=agent,
            message=message,
            data=data or {},
            spend_usd=spend_usd,
            ts=datetime.now(UTC),
        )
        if self.redis is not None:
            payload = ev.model_dump_json()
            lkey = events_list_key(ctx.run_id)
            try:
                await self.redis.rpush(lkey, payload)
                await self.redis.expire(lkey, TTL_EVENTS_S)
                await self.redis.publish(events_channel(ctx.run_id), payload)
            except Exception as exc:
                log.warning("redis event emit failed: %s", exc)
        return ev


class Machine:
    def __init__(
        self,
        steps: dict[str, Step],
        *,
        emitter: EventEmitter,
        persist_fn: Callable[[RunContext], Awaitable[None]] | None = None,
        terminal_state: str = "done",
        max_transitions: int = 30,
    ) -> None:
        self.steps = steps
        self.emitter = emitter
        self.persist_fn = persist_fn
        self.terminal_state = terminal_state
        self.max_transitions = max_transitions

    async def _persist(self, ctx: RunContext) -> None:
        if self.persist_fn is not None:
            try:
                await self.persist_fn(ctx)
            except Exception as exc:
                log.warning("persist context failed for %s: %s", ctx.run_id, exc)

    async def execute(self, ctx: RunContext) -> RunContext:
        tracer = Tracer(ctx.run_id, "orchestrator")
        transitions = 0

        while ctx.state != self.terminal_state and transitions < self.max_transitions:
            transitions += 1
            step = self.steps.get(ctx.state)
            if step is None:
                ctx.status = "failed"
                ctx.error = f"unknown state {ctx.state}"
                await self.emitter.emit(ctx, "error", ctx.error)
                await self._persist(ctx)
                return ctx

            cur_hash = stable_hash(step.hash_fn(ctx)) if step.hash_fn else None
            if (
                cur_hash is not None
                and ctx.step_hashes.get(step.name) == cur_hash
                and f"next:{step.name}" in ctx.data
            ):
                next_state = ctx.data[f"next:{step.name}"]
                await self.emitter.emit(
                    ctx, "agent_finished", f"skipped unchanged step {step.name}"
                )
                ctx.state = next_state or self.terminal_state
                continue

            await self.emitter.emit(ctx, "agent_started", f"starting {step.name}", agent=step.name)
            try:
                async with tracer.step("decision", tool=step.name, input=ctx.state) as rec:
                    next_state = await self._run_with_retries(step, ctx)
                    rec.output = next_state or self.terminal_state
                if cur_hash is not None:
                    ctx.step_hashes[step.name] = cur_hash
                    ctx.data[f"next:{step.name}"] = next_state
                await self.emitter.emit(
                    ctx, "agent_finished", f"finished {step.name} -> {next_state}", agent=step.name
                )
                ctx.state = next_state or self.terminal_state
                await self._persist(ctx)
            except PauseRun as p:
                ctx.status = "waiting_user"
                await self._persist(ctx)
                log.info("run %s paused at %s: %s", ctx.run_id, step.name, p.reason)
                return ctx
            except StopRun as s:
                ctx.status = "stopped"
                ctx.error = s.reason
                await self.emitter.emit(ctx, "budget", f"stopped: {s.reason}")
                await self._persist(ctx)
                return ctx
            except Exception as exc:
                ctx.status = "failed"
                ctx.error = repr(exc)
                await self.emitter.emit(ctx, "error", f"{step.name} failed: {exc}")
                await self._persist(ctx)
                return ctx

        ctx.status = "done"
        await self._persist(ctx)
        return ctx

    async def _run_with_retries(self, step: Step, ctx: RunContext) -> str | None:
        last_exc: Exception | None = None
        for attempt in range(step.retries + 1):
            try:
                return await step.fn(ctx)
            except (PauseRun, StopRun):
                raise
            except Exception as exc:
                last_exc = exc
                if attempt < step.retries:
                    await asyncio.sleep(0.1 * (attempt + 1))
        assert last_exc is not None
        raise last_exc
