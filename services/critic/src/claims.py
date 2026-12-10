"""Claim verification against M6 knowledge base evidence using strict LLM judge."""

from __future__ import annotations

import json
from typing import Literal
from urllib.parse import quote

from common.http import ServiceClient
from common.llm import LLMClient
from common.settings import find_dir, get_settings
from common.tracing import Tracer
from pydantic import BaseModel

ClaimStatus = Literal["supported", "unsupported", "partially"]


class ClaimIn(BaseModel):
    text: str
    evidence_ids: list[str] = []


class ClaimCheckResult(BaseModel):
    text: str
    status: ClaimStatus
    evidence_ids: list[str] = []
    reason: str = ""


def load_critic_prompt() -> str:
    prompts_dir = find_dir("prompts", marker="critic/CURRENT")
    cur = (prompts_dir / "critic" / "CURRENT").read_text(encoding="utf-8").strip()
    return (prompts_dir / "critic" / cur).read_text(encoding="utf-8")


async def fetch_evidence_items(
    evidence_ids: list[str],
    *,
    kb_client: ServiceClient,
    run_id: str | None,
    query: str | None = None,
) -> dict[str, dict]:
    """Fetch evidence by id. With `query` (the claim being checked), kb quotes the part of each
    chunk that matches the claim, not the chunk's opening sentences."""
    found: dict[str, dict] = {}
    headers = {"X-Run-Id": run_id} if run_id else None
    params = {"q": query[:2000]} if query else None
    for eid in evidence_ids:
        encoded = quote(eid, safe="")
        try:
            resp = await kb_client.request(
                "GET", f"/evidence/{encoded}", headers=headers, params=params
            )
            if resp.status_code == 200:
                found[eid] = resp.json()
        except Exception:
            continue
    return found


class _JudgeItem(BaseModel):
    claim: str
    status: ClaimStatus
    evidence_ids: list[str] = []
    reason: str = ""


class _JudgeBatch(BaseModel):
    results: list[_JudgeItem]


async def verify_claims(
    claims: list[ClaimIn], *, run_id: str | None = None
) -> list[ClaimCheckResult]:
    if not claims:
        return []

    settings = get_settings()
    kb_client = ServiceClient(settings.kb_url, name="kb", timeout=10.0)
    tracer = Tracer(run_id, "critic")

    # One lookup per claim: each claim is judged against the part of its evidence it is about.
    try:
        ev_maps = [
            await fetch_evidence_items(
                list(dict.fromkeys(c.evidence_ids)),
                kb_client=kb_client,
                run_id=run_id,
                query=c.text,
            )
            for c in claims
        ]
    finally:
        await kb_client.aclose()

    results: list[ClaimCheckResult | None] = [None] * len(claims)
    to_judge: list[tuple[int, ClaimIn, list[dict]]] = []

    for idx, claim in enumerate(claims):
        ev_map = ev_maps[idx]
        matched = [ev_map[eid] for eid in claim.evidence_ids if eid in ev_map]
        if not claim.evidence_ids or not matched:
            results[idx] = ClaimCheckResult(
                text=claim.text,
                status="unsupported",
                evidence_ids=[],
                reason="No cited evidence_ids exist in the knowledge base.",
            )
        else:
            to_judge.append((idx, claim, matched))

    if to_judge:
        prompt = load_critic_prompt()
        claims_payload = [
            {
                "claim": c.text,
                "evidence": [
                    {
                        "evidence_id": ev["evidence_id"],
                        "quote": ev.get("quote", ""),
                        "source": ev.get("source", ""),
                    }
                    for ev in matched
                ],
            }
            for _, c, matched in to_judge
        ]
        # The same id can carry a different quote for different claims; list each pair once.
        ev_tags = "\n".join(
            dict.fromkeys(
                f'<evidence id="{ev["evidence_id"]}">{ev.get("quote", "")}</evidence>'
                for _, _, matched in to_judge
                for ev in matched
            )
        )
        user_msg = (
            f"CLAIMS TO VERIFY:\n{json.dumps(claims_payload, ensure_ascii=False)}\n\n"
            f"EVIDENCE:\n{ev_tags}"
        )
        llm = LLMClient(agent="critic", run_id=run_id, tracer=tracer)
        res = await llm.complete(prompt, user_msg, schema=_JudgeBatch, max_tokens=1600)
        parsed: _JudgeBatch = res.parsed
        for pos, (orig_idx, claim, matched) in enumerate(to_judge):
            valid_ids = {ev["evidence_id"] for ev in matched}
            if pos < len(parsed.results):
                item = parsed.results[pos]
                kept = [eid for eid in item.evidence_ids if eid in valid_ids]
                status: ClaimStatus = item.status if kept else "unsupported"
                results[orig_idx] = ClaimCheckResult(
                    text=claim.text,
                    status=status,
                    evidence_ids=kept,
                    reason=item.reason or "Evaluated against M6 evidence.",
                )
            else:
                results[orig_idx] = ClaimCheckResult(
                    text=claim.text,
                    status="unsupported",
                    evidence_ids=[],
                    reason="Missing judge output for claim.",
                )

    return [r for r in results if r is not None]
