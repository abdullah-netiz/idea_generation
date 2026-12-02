"""M2-specific request/response models and domain records (shared ones come from `contracts`)."""

import re
from dataclasses import dataclass
from datetime import datetime
from typing import Any

from pydantic import BaseModel, ConfigDict, Field, field_validator

from contracts import Idea, IdeaVersion, Verdict
from contracts.run import RunKind, RunStatusLabel

EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
MAX_PASSWORD_BYTES = 72  # bcrypt only uses the first 72 bytes


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid")


# ---------------------------------------------------------------- users
class Credentials(_Strict):
    email: str = Field(min_length=3, max_length=254)
    password: str = Field(min_length=8, max_length=128)

    @field_validator("email")
    @classmethod
    def _email(cls, v: str) -> str:
        v = v.strip().lower()
        if not EMAIL_RE.match(v):
            raise ValueError("invalid email address")
        return v

    @field_validator("password")
    @classmethod
    def _password(cls, v: str) -> str:
        if len(v.encode("utf-8")) > MAX_PASSWORD_BYTES:
            raise ValueError(f"password must be at most {MAX_PASSWORD_BYTES} bytes")
        return v


class VerifyIn(_Strict):
    """Login check: no strength rules here, a wrong password is a 401, not a 422."""

    email: str = Field(min_length=1, max_length=254)
    password: str = Field(min_length=1, max_length=1024)


class UserOut(_Strict):
    user_id: str
    email: str


class VerifyOut(_Strict):
    user_id: str


@dataclass(frozen=True)
class UserRecord:
    id: str
    email: str
    password_hash: str
    created_at: datetime | None = None


# ---------------------------------------------------------------- ideas / verdicts
class IdeaWithVersion(_Strict):
    idea: Idea
    version: IdeaVersion


class VerdictCreated(_Strict):
    id: str


class CompareSide(_Strict):
    idea: Idea
    version: IdeaVersion | None
    verdict: Verdict | None
    scores: dict[str, float | None]


class CompareOut(_Strict):
    a: CompareSide
    b: CompareSide
    dimensions: list[str]


# ---------------------------------------------------------------- runs
class RunCreate(_Strict):
    """Body of POST /runs: a RunStatus whose run_id/state/status may be left out."""

    run_id: str | None = Field(default=None, min_length=1, max_length=100)
    user_id: str | None = None
    kind: RunKind
    state: str = "created"
    status: RunStatusLabel = "running"
    result: dict[str, Any] | None = None
    context: dict[str, Any] | None = None


class RunPatch(_Strict):
    state: str | None = None
    status: RunStatusLabel | None = None
    result: dict[str, Any] | None = None
    context: dict[str, Any] | None = None


# ---------------------------------------------------------------- approvals / traces
class ApprovalCreate(_Strict):
    run_id: str
    action: str = Field(min_length=1, max_length=200)
    cost_estimate: float = Field(default=0.0, ge=0)
    decision: str = Field(min_length=1, max_length=40)  # "pending" | "approved" | "rejected"


class ApprovalOut(_Strict):
    id: int
    run_id: str
    action: str
    cost_estimate: float
    decision: str
    decided_at: datetime | None = None


class TraceIndexUpdate(_Strict):
    total_cost: float = Field(ge=0)
    total_latency_ms: int = Field(ge=0)
    steps: int = Field(ge=0)
    status: str = Field(min_length=1, max_length=40)


class TraceIndexOut(_Strict):
    run_id: str
    total_cost: float
    total_latency_ms: int
    steps: int
    status: str
    updated_at: datetime | None = None


class ConversationIn(_Strict):
    turns: list[dict[str, Any]]


class ConversationOut(_Strict):
    idea_id: str
    turns: list[dict[str, Any]]
