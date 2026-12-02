"""Id and clock helpers (kept in one place so tests can rely on the formats)."""

import uuid
from datetime import UTC, datetime


def _hex() -> str:
    return uuid.uuid4().hex[:12]


def new_user_id() -> str:
    return f"u_{_hex()}"


def new_idea_id() -> str:
    return f"idea_{_hex()}"


def new_verdict_id() -> str:
    return f"v_{_hex()}"


def new_run_id() -> str:
    return f"run_{_hex()}"


def utcnow() -> datetime:
    return datetime.now(UTC)
