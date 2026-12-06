"""JWT authentication and Redis fixed-window rate limiting for M1 Gateway."""

from __future__ import annotations

import os
import time
from typing import Any

import jwt
from fastapi import Header, HTTPException, Query

ALGORITHM = "HS256"
TOKEN_TTL_S = 3600


def _jwt_secret() -> str:
    return os.environ.get("JWT_SECRET", "dev-insecure-jwt-secret-change-me")


def issue_token(user_id: str, email: str) -> str:
    now = int(time.time())
    payload = {
        "sub": user_id,
        "email": email,
        "iat": now,
        "exp": now + TOKEN_TTL_S,
    }
    return jwt.encode(payload, _jwt_secret(), algorithm=ALGORITHM)


def decode_token(token: str) -> dict[str, Any]:
    try:
        return dict(jwt.decode(token, _jwt_secret(), algorithms=[ALGORITHM]))
    except jwt.PyJWTError as exc:
        raise HTTPException(
            status_code=401,
            detail={"error": "unauthorized", "detail": str(exc)},
            headers={"WWW-Authenticate": "Bearer"},
        ) from exc


def current_user_id(
    authorization: str | None = Header(default=None),
    token: str | None = Query(default=None),  # EventSource cannot set custom Authorization headers
) -> str:
    raw = None
    if authorization and authorization.lower().startswith("bearer "):
        raw = authorization.split(" ", 1)[1].strip()
    elif token:
        raw = token.strip()
    if not raw:
        raise HTTPException(
            status_code=401,
            detail={"error": "missing_token"},
            headers={"WWW-Authenticate": "Bearer"},
        )
    claims = decode_token(raw)
    sub = claims.get("sub")
    if not sub:
        raise HTTPException(status_code=401, detail={"error": "invalid_token"})
    return str(sub)


async def enforce_rate_limit(
    redis_client: Any,
    *,
    bucket: str,
    subject: str,
    limit: int,
    window_s: int = 60,
) -> None:
    if redis_client is None:
        return
    slot = int(time.time() // window_s)
    key = f"gw:rl:{bucket}:{subject}:{slot}"
    try:
        count = await redis_client.incr(key)
        if count == 1:
            await redis_client.expire(key, window_s)
        if count > limit:
            retry_after = max(1, window_s - int(time.time() % window_s))
            raise HTTPException(
                status_code=429,
                detail={"error": "rate_limit_exceeded", "limit": limit, "window_s": window_s},
                headers={"Retry-After": str(retry_after)},
            )
    except HTTPException:
        raise
    except Exception:
        # Never crash requests if Redis is transiently unreachable
        return
