from datetime import datetime
from typing import Any, Literal

from ._base import Strict

RunKind = Literal["discover", "validate", "whatif", "challenge"]
RunStatusLabel = Literal["running", "waiting_user", "done", "failed", "stopped"]
EventType = Literal[
    "agent_started",
    "agent_finished",
    "tool_call",
    "llm_call",
    "question",
    "approval_required",
    "budget",
    "partial_result",
    "result",
    "error",
]


class RunEvent(Strict):
    """Published on Redis channel "run:<run_id>" and kept in list "run:<run_id>:events"."""

    run_id: str
    seq: int
    type: EventType
    agent: str | None = None
    message: str = ""
    data: dict[str, Any] = {}
    spend_usd: float = 0.0
    ts: datetime


class RunStatus(Strict):
    run_id: str
    user_id: str | None = None
    kind: RunKind
    state: str
    status: RunStatusLabel
    result: dict[str, Any] | None = None
    context: dict[str, Any] | None = None
