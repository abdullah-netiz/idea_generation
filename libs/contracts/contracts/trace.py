from datetime import datetime
from typing import Literal

from pydantic import field_validator

from ._base import Strict

TraceKind = Literal["tool_call", "llm_call", "decision", "event"]
MAX_IO_CHARS = 4096


class TraceRecord(Strict):
    run_id: str
    step_id: int
    parent_step: int | None = None
    agent: str
    kind: TraceKind
    tool: str | None = None
    input: str = ""
    output: str = ""
    tokens_in: int = 0
    tokens_out: int = 0
    cost_usd: float = 0.0
    latency_ms: int = 0
    retries: int = 0
    model: str | None = None
    cache_hit: bool = False
    error: str | None = None
    ts: datetime

    @field_validator("input", "output")
    @classmethod
    def _truncate(cls, v: str) -> str:
        return v if len(v) <= MAX_IO_CHARS else v[: MAX_IO_CHARS - 15] + "...[truncated]"


class TraceBatch(Strict):
    records: list[TraceRecord]
