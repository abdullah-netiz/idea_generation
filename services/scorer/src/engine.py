"""Scoring engine for M10: local llama.cpp server with 1 retry + hosted LLM fallback."""

from __future__ import annotations

import asyncio
import hashlib
import json
import logging
import os
from typing import Any

import httpx
from common.cache import get_json, get_redis, normalise_idea, profile_fingerprint, set_json
from common.llm import JSON_RETRY_MSG, LLMClient, extract_json, llm_seed
from common.metrics import FALLBACKS
from common.tracing import Tracer
from contracts import DimensionScore, ScoreRequest
from contracts.score import Dimension

from .rubric_loader import render_prompts

log = logging.getLogger(__name__)
_LLAMA_SEM: asyncio.Semaphore | None = None


def llama_semaphore() -> asyncio.Semaphore:
    """Calls in flight to the model server: 1 for the CPU llama.cpp sidecar (default);
    LLAMA_MAX_INFLIGHT raises it when LLAMA_URL is a GPU server that runs requests in
    parallel (local overlay: Ollama on the host GPU)."""
    global _LLAMA_SEM
    if _LLAMA_SEM is None:
        _LLAMA_SEM = asyncio.Semaphore(max(1, int(os.environ.get("LLAMA_MAX_INFLIGHT", "1"))))
    return _LLAMA_SEM


def scorer_mode() -> str:
    return os.environ.get("SCORER_MODE", "hosted").strip().lower()


def llama_base_url() -> str:
    return os.environ.get("LLAMA_URL", "http://127.0.0.1:8081").rstrip("/")


def local_model_tag() -> str:
    return os.environ.get("SCORER_MODEL_TAG", "scorer-lora@v1")


def _coerce_score(
    raw: dict[str, Any],
    *,
    dimension: Dimension,
    req: ScoreRequest,
    model_name: str,
) -> DimensionScore:
    """Validate raw model JSON against DimensionScore and strip hallucinated evidence IDs."""
    if not isinstance(raw, dict):
        raise ValueError("scorer output must be a JSON object")

    valid_ids = {e.evidence_id for e in req.evidence}
    raw_ev = raw.get("evidence_ids")
    if raw_ev is None or not isinstance(raw_ev, list):
        raise ValueError("evidence_ids list is required")

    kept_ev = [str(eid) for eid in raw_ev if str(eid) in valid_ids]
    abstained = bool(raw.get("abstained", False))
    raw_score = raw.get("score")

    if abstained or not kept_ev or raw_score is None:
        abstained = True
        score_val: float | None = None
        kept_ev = []
    else:
        num = float(raw_score)
        if not (0.0 <= num <= 5.0):
            raise ValueError(f"score out of bounds 0..5: {num}")
        score_val = round(num * 2.0) / 2.0

    raw_conf = raw.get("confidence")
    conf_raw = float(raw_conf if raw_conf is not None else (0.5 if not abstained else 0.2))
    conf = round(max(0.0, min(1.0, conf_raw)), 2)
    reason = str(raw.get("reason", "")).strip()[:600]
    if abstained and not reason:
        reason = "Insufficient retrieved evidence to score this dimension."

    est_hours: int | None = None
    if dimension == "feasibility" and raw.get("estimated_hours") is not None:
        est_hours = max(1, int(raw["estimated_hours"]))
    risk_blocker: str | None = None
    if dimension == "risk" and raw.get("risk_blocker"):
        risk_blocker = str(raw["risk_blocker"]).strip()[:200] or None
    duplicate_of: str | None = None
    if dimension == "competition" and raw.get("duplicate_of"):
        duplicate_of = str(raw["duplicate_of"]).strip()[:200] or None

    return DimensionScore(
        dimension=dimension,
        score=score_val,
        confidence=conf,
        evidence_ids=kept_ev,
        features=req.features,
        reason=reason,
        rubric_version=req.rubric_id,
        model=model_name,
        abstained=abstained,
        estimated_hours=est_hours,
        risk_blocker=risk_blocker,
        duplicate_of=duplicate_of,
    )


async def _call_llama(
    messages: list[dict[str, str]],
    *,
    tracer: Tracer,
    parent_step: int | None,
) -> str:
    url = f"{llama_base_url()}/v1/chat/completions"
    payload = {
        "model": local_model_tag(),
        "messages": messages,
        "temperature": 0.0,
        "max_tokens": 180,
        "response_format": {"type": "json_object"},
    }
    seed = llm_seed()
    if seed is not None:
        payload["seed"] = seed
    timeout = float(os.environ.get("LLAMA_TIMEOUT_S", "60"))
    async with llama_semaphore():
        async with tracer.step(
            "llm_call", tool="llama_server", input=json.dumps(messages), parent=parent_step
        ) as rec:
            rec.model = local_model_tag()
            async with httpx.AsyncClient(timeout=timeout) as client:
                resp = await client.post(url, json=payload)
                resp.raise_for_status()
                body = resp.json()
            text = body["choices"][0]["message"]["content"]
            usage = body.get("usage") or {}
            rec.tokens_in = int(usage.get("prompt_tokens", 0))
            rec.tokens_out = int(usage.get("completion_tokens", 0))
            rec.cost_usd = 0.0
            rec.output = text
            return text


async def _score_local(
    req: ScoreRequest,
    *,
    dimension: Dimension,
    system_msg: str,
    user_msg: str,
    tracer: Tracer,
    parent_step: int | None,
) -> DimensionScore:
    messages = [{"role": "system", "content": system_msg}, {"role": "user", "content": user_msg}]
    raw_text = await _call_llama(messages, tracer=tracer, parent_step=parent_step)
    last_err: Exception | None = None
    for attempt in range(2):
        try:
            parsed = extract_json(raw_text)
            return _coerce_score(parsed, dimension=dimension, req=req, model_name=local_model_tag())
        except Exception as exc:
            last_err = exc
            if attempt == 1:
                break
            log.info("local scorer invalid JSON (%s), retrying once", exc)
            retry_msgs = messages + [
                {"role": "assistant", "content": raw_text},
                {"role": "user", "content": JSON_RETRY_MSG},
            ]
            raw_text = await _call_llama(retry_msgs, tracer=tracer, parent_step=parent_step)
    raise ValueError(f"local scorer validation failed after retry: {last_err}")


async def _score_hosted(
    req: ScoreRequest,
    *,
    dimension: Dimension,
    system_msg: str,
    user_msg: str,
    run_id: str | None,
    tracer: Tracer,
    parent_step: int | None,
) -> DimensionScore:
    llm = LLMClient(agent="scorer", run_id=run_id, tracer=tracer)
    res = await llm.complete(
        system_msg,
        user_msg,
        json_mode=True,
        max_tokens=1200,
        temperature=0.0,
        parent_step=parent_step,
    )
    data = res.parsed if isinstance(res.parsed, dict) else extract_json(res.text)
    return _coerce_score(
        data,
        dimension=dimension,
        req=req,
        model_name=res.model,
    )


def _score_cache_key(req: ScoreRequest, mode: str) -> str:
    payload = {
        "mode": mode,
        "tag": local_model_tag() if mode == "local" else "hosted",
        "rubric": req.rubric_id,
        "idea": normalise_idea(req.idea),
        "ev": sorted(e.evidence_id for e in req.evidence),
        "feats": req.features,
        # the prompt contains the profile (skills, hours, goal), so the key must too
        "profile": profile_fingerprint(
            req.profile.model_dump(mode="json") if req.profile else None
        ),
    }
    digest = hashlib.sha1(json.dumps(payload, sort_keys=True).encode("utf-8")).hexdigest()[:20]
    return f"scorer:v2:{digest}"


async def score_request(req: ScoreRequest, *, run_id: str | None = None) -> DimensionScore:
    mode = scorer_mode()
    dim_str, system_msg, user_msg = render_prompts(req, compact=(mode == "local"))
    dimension: Dimension = dim_str  # type: ignore[assignment]

    if not req.evidence:
        return DimensionScore(
            dimension=dimension,
            score=None,
            confidence=0.1,
            evidence_ids=[],
            features=req.features,
            reason="No evidence items were provided for this dimension.",
            rubric_version=req.rubric_id,
            model=local_model_tag() if mode == "local" else "hosted:abstain",
            abstained=True,
        )

    cache_enabled = os.environ.get("SCORER_CACHE", "0") == "1"
    ckey = _score_cache_key(req, mode) if cache_enabled else ""
    if cache_enabled:
        try:
            cached = await get_json(get_redis(), ckey, "scorer")
            if isinstance(cached, dict):
                return DimensionScore.model_validate(cached)
        except Exception as exc:
            log.debug("scorer cache read skipped: %s", exc)

    tracer = Tracer(run_id, "scorer")
    async with tracer.step(
        "decision", tool="score", input=f"{req.rubric_id}:{req.idea[:120]}"
    ) as parent:
        local_abstention: DimensionScore | None = None
        if mode == "local":
            try:
                out = await _score_local(
                    req,
                    dimension=dimension,
                    system_msg=system_msg,
                    user_msg=user_msg,
                    tracer=tracer,
                    parent_step=parent.step_id,
                )
                if (
                    out.abstained
                    and len(req.evidence) >= 2
                    and os.environ.get("SCORER_FALLBACK_ON_ABSTAIN", "1") == "1"
                ):
                    FALLBACKS.labels(reason="local_abstain").inc()
                    log.info(
                        "local scorer abstained despite %d evidence items; using hosted",
                        len(req.evidence),
                    )
                    _, system_msg, user_msg = render_prompts(req, compact=False)
                    local_abstention = out
                else:
                    parent.model = out.model
                    parent.output = out.model_dump_json()
                    if cache_enabled:
                        try:
                            await set_json(get_redis(), ckey, out.model_dump(mode="json"), 600)
                        except Exception:
                            pass
                    return out
            except Exception as exc:
                reason = "invalid_json" if isinstance(exc, ValueError) else "llama_error"
                FALLBACKS.labels(reason=reason).inc()
                log.warning("local scorer failed (%s), falling back to hosted LLM", exc)
                _, system_msg, user_msg = render_prompts(req, compact=False)

        try:
            out = await _score_hosted(
                req,
                dimension=dimension,
                system_msg=system_msg,
                user_msg=user_msg,
                run_id=run_id,
                tracer=tracer,
                parent_step=parent.step_id,
            )
        except Exception as exc:
            if local_abstention is None:
                raise
            # The local model answered (it abstained); a failing hosted fallback (no key, 401,
            # 429 quota, timeout) must not turn that valid answer into a scorer error.
            FALLBACKS.labels(reason="hosted_failed_kept_local").inc()
            log.warning("hosted fallback failed (%s); keeping the local abstention", exc)
            out = local_abstention
            parent.model = out.model
            parent.output = out.model_dump_json()
            return out
        parent.model = out.model
        parent.output = out.model_dump_json()
        if cache_enabled:
            try:
                await set_json(get_redis(), ckey, out.model_dump(mode="json"), 600)
            except Exception:
                pass
        return out
