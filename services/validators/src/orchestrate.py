"""M9 Parallel Validation Agents: 4 scorers running via asyncio.gather."""

from __future__ import annotations

import asyncio
import logging
import os
from typing import Any

from common.config import load_config
from common.http import ServiceClient
from common.settings import get_settings
from common.tracing import Tracer
from contracts import DimensionScore, EvidenceItem, ScoreRequest, StudentProfile
from contracts.score import Dimension

from .features_util import (
    compute_feature_score,
    compute_risk_features,
    compute_student_features,
    load_rubric,
)

log = logging.getLogger(__name__)


_SCORER_SEM: asyncio.Semaphore | None = None


def scorer_semaphore() -> asyncio.Semaphore:
    """One queue for M10 calls across all requests in this process.

    The local scorer (llama.cpp on CPU) serves one call at a time. With a per-request queue,
    concurrent ideas (evaluation job, Discover) piled their calls up inside the scorer pod,
    where waiting counted against each call's timeout (`timeouts_s.scorer`). Queuing here
    instead means the timeout covers only the call itself. SCORER_MAX_INFLIGHT (default 1)
    raises the limit for a hosted or GPU scorer.
    """
    global _SCORER_SEM
    if _SCORER_SEM is None:
        _SCORER_SEM = asyncio.Semaphore(max(1, int(os.environ.get("SCORER_MAX_INFLIGHT", "1"))))
    return _SCORER_SEM


def _scorer_timeout() -> float:
    return float(load_config("budgets").get("timeouts_s", {}).get("scorer", 20))


async def retrieve_evidence(
    kb: ServiceClient,
    critic: ServiceClient,
    queries: list[str],
    *,
    run_id: str | None,
    kb_sem: asyncio.Semaphore | None = None,
) -> list[EvidenceItem]:
    seen_cards: set[str] = set()
    items: list[EvidenceItem] = []

    async def _search_one(q: str) -> list[dict[str, Any]]:
        async def _do() -> list[dict[str, Any]]:
            res = await kb.post_json(
                "/search",
                {"query": q, "k": 8, "mode": "hybrid"},
                headers={"X-Run-Id": run_id} if run_id else None,
            )
            return list(res.get("items") or [])

        try:
            if kb_sem is not None:
                async with kb_sem:
                    return await _do()
            return await _do()
        except Exception as exc:
            log.warning("kb search failed for %r: %s", q, exc)
            return []

    batches = await asyncio.gather(*[_search_one(q) for q in queries])
    raw_items: list[EvidenceItem] = []
    for batch in batches:
        for raw in batch:
            ev = EvidenceItem.model_validate(raw)
            if ev.card_id not in seen_cards:
                seen_cards.add(ev.card_id)
                raw_items.append(ev)

    if not raw_items:
        return []

    # Second-line prompt injection scan via M12 critic /sanitize-check
    try:
        san = await critic.post_json(
            "/sanitize-check",
            {"texts": [e.quote for e in raw_items], "source": "validator_evidence"},
        )
        clean_quotes = san.get("clean_texts") or []
        for idx, ev in enumerate(raw_items):
            if idx < len(clean_quotes):
                ev = ev.model_copy(update={"quote": clean_quotes[idx]})
            items.append(ev)
    except Exception as exc:
        log.warning("critic sanitize-check unavailable (%s); keeping M5-sanitised quotes", exc)
        items = raw_items

    return items


async def _fetch_analyst_features(
    analyst: ServiceClient,
    idea: str,
    evidence_ids: list[str],
    *,
    run_id: str | None,
) -> tuple[dict[str, float], dict[str, Any] | None]:
    try:
        res = await analyst.post_json(
            "/features",
            {"idea_text": idea, "evidence_ids": evidence_ids},
            headers={"X-Run-Id": run_id} if run_id else None,
        )
        return dict(res.get("features") or {}), res.get("most_similar_card")
    except Exception as exc:
        log.warning("analyst /features failed: %s", exc)
        return {}, None


async def _call_scorer(
    scorer: ServiceClient,
    *,
    dimension: Dimension,
    idea: str,
    profile: StudentProfile,
    evidence: list[EvidenceItem],
    features: dict[str, float],
    run_id: str | None,
    timeout_s: float,
    scorer_sem: asyncio.Semaphore | None = None,
) -> DimensionScore:
    rubric = load_rubric(dimension)
    rubric_id = f"{rubric['dimension']}@v{rubric['version']}"
    valid_ids = {e.evidence_id for e in evidence}
    req = ScoreRequest(
        rubric_id=rubric_id,
        idea=idea,
        profile=profile,
        evidence=evidence,
        features=features,
    )

    async def _invoke() -> dict[str, Any]:
        return await asyncio.wait_for(
            scorer.post_json(
                "/score",
                req.model_dump(mode="json"),
                headers={"X-Run-Id": run_id} if run_id else None,
            ),
            timeout=timeout_s,
        )

    try:
        if scorer_sem is not None:
            async with scorer_sem:
                raw = await _invoke()
        else:
            raw = await _invoke()
        ds = DimensionScore.model_validate(raw)
    except Exception as exc:
        log.warning("scorer call failed for %s: %s", dimension, exc)
        return DimensionScore(
            dimension=dimension,
            score=None,
            confidence=0.1,
            evidence_ids=[],
            features=features,
            reason=f"Scorer unavailable or timed out ({type(exc).__name__}).",
            rubric_version=rubric_id,
            model="abstained",
            abstained=True,
        )

    # Enforce strict evidence rule: strip any id not present in retrieved evidence
    kept_ids = [eid for eid in ds.evidence_ids if eid in valid_ids]
    if ds.abstained or not kept_ids or ds.score is None:
        return ds.model_copy(
            update={"abstained": True, "score": None, "evidence_ids": [], "features": features}
        )

    alpha = float(rubric.get("alpha", 0.6))
    feat_score = compute_feature_score(rubric, features)
    blended = round(max(0.0, min(5.0, alpha * float(ds.score) + (1.0 - alpha) * feat_score)), 2)
    return ds.model_copy(
        update={
            "score": blended,
            "evidence_ids": kept_ids,
            "features": features,
        }
    )


async def score_all_dimensions(
    *,
    run_id: str | None,
    idea: str,
    profile: StudentProfile,
) -> dict[str, Any]:
    s = get_settings()
    timeout_s = _scorer_timeout()
    tracer = Tracer(run_id, "validators")

    kb = ServiceClient(s.kb_url, name="kb", timeout=60.0)
    analyst = ServiceClient(s.analyst_url, name="analyst", timeout=45.0)
    scorer = ServiceClient(s.scorer_url, name="scorer", timeout=timeout_s)
    critic = ServiceClient(s.critic_url, name="critic", timeout=timeout_s)

    try:
        async with tracer.step("decision", tool="score_all", input=idea[:160]) as parent:
            # 1. Run 4 evidence groups (serialize /search to avoid CPU contention & kb OOM)
            kb_sem = asyncio.Semaphore(1)
            demand_ev, comp_ev, feas_ev, risk_ev = await asyncio.gather(
                retrieve_evidence(
                    kb,
                    critic,
                    [f"{idea} complaints problems", f"{idea} I wish there was a tool"],
                    run_id=run_id,
                    kb_sem=kb_sem,
                ),
                retrieve_evidence(
                    kb,
                    critic,
                    [f"{idea} launched product alternatives", f"{idea} competitors"],
                    run_id=run_id,
                    kb_sem=kb_sem,
                ),
                retrieve_evidence(
                    kb,
                    critic,
                    [f"{idea} architecture stack open source", f"{idea} implementation"],
                    run_id=run_id,
                    kb_sem=kb_sem,
                ),
                retrieve_evidence(
                    kb,
                    critic,
                    [f"{idea} privacy regulation legal ToS risk"],
                    run_id=run_id,
                    kb_sem=kb_sem,
                ),
            )

            all_ev_map: dict[str, EvidenceItem] = {}
            for ev in demand_ev + comp_ev + feas_ev + risk_ev:
                all_ev_map[ev.evidence_id] = ev
            all_ev_ids = list(all_ev_map)

            # 2. Fetch analyst features & source counts + compute student/risk features
            (analyst_feats, most_similar), src_counts = await asyncio.gather(
                _fetch_analyst_features(analyst, idea, all_ev_ids, run_id=run_id),
                kb.post_json("/features/source-counts", {"evidence_ids": all_ev_ids})
                if all_ev_ids
                else asyncio.sleep(0, result={"n_sources": 0, "n_platforms": 0}),
            )

            student_feats = compute_student_features(idea, profile)
            risk_feats, risk_blocker = compute_risk_features(idea)

            demand_feats = {
                k: analyst_feats[k]
                for k in (
                    "complaint_count",
                    "unmet_feature_mentions",
                    "n_sources",
                    "n_platforms",
                    "trend_growth",
                )
                if k in analyst_feats
            }
            comp_feats = {
                k: analyst_feats[k]
                for k in (
                    "n_direct_competitors",
                    "n_funded_competitors",
                    "max_competitor_funding_usd",
                    "niche_saturation",
                    "max_similarity_to_existing",
                    "gap_count",
                )
                if k in analyst_feats
            }

            # 3. Run all 6 dimension scorers through the process-wide scorer queue
            scorer_sem = scorer_semaphore()
            scores = await asyncio.gather(
                _call_scorer(
                    scorer,
                    dimension="demand_pain",
                    idea=idea,
                    profile=profile,
                    evidence=demand_ev,
                    features=demand_feats,
                    run_id=run_id,
                    timeout_s=timeout_s,
                    scorer_sem=scorer_sem,
                ),
                _call_scorer(
                    scorer,
                    dimension="competition",
                    idea=idea,
                    profile=profile,
                    evidence=comp_ev,
                    features=comp_feats,
                    run_id=run_id,
                    timeout_s=timeout_s,
                    scorer_sem=scorer_sem,
                ),
                _call_scorer(
                    scorer,
                    dimension="differentiation",
                    idea=idea,
                    profile=profile,
                    evidence=comp_ev,
                    features=comp_feats,
                    run_id=run_id,
                    timeout_s=timeout_s,
                    scorer_sem=scorer_sem,
                ),
                _call_scorer(
                    scorer,
                    dimension="feasibility",
                    idea=idea,
                    profile=profile,
                    evidence=feas_ev or demand_ev,
                    features=student_feats,
                    run_id=run_id,
                    timeout_s=timeout_s,
                    scorer_sem=scorer_sem,
                ),
                _call_scorer(
                    scorer,
                    dimension="risk",
                    idea=idea,
                    profile=profile,
                    evidence=risk_ev or demand_ev,
                    features=risk_feats,
                    run_id=run_id,
                    timeout_s=timeout_s,
                    scorer_sem=scorer_sem,
                ),
                _call_scorer(
                    scorer,
                    dimension="learning",
                    idea=idea,
                    profile=profile,
                    evidence=feas_ev or demand_ev,
                    features=student_feats,
                    run_id=run_id,
                    timeout_s=timeout_s,
                    scorer_sem=scorer_sem,
                ),
            )

            # Ensure deterministic gate fields are populated cleanly from code
            fixed_scores: list[DimensionScore] = []
            for ds in scores:
                if ds.dimension == "feasibility" and ds.estimated_hours is None:
                    ds = ds.model_copy(
                        update={"estimated_hours": int(student_feats["estimated_hours"])}
                    )
                elif ds.dimension == "risk" and ds.risk_blocker is None and risk_blocker:
                    ds = ds.model_copy(update={"risk_blocker": risk_blocker})
                elif (
                    ds.dimension == "competition"
                    and ds.duplicate_of is None
                    and most_similar
                    and float(comp_feats.get("max_similarity_to_existing", 0.0)) >= 0.90
                ):
                    ds = ds.model_copy(update={"duplicate_of": str(most_similar.get("name", ""))})
                fixed_scores.append(ds)

            n_sources = int(
                src_counts.get("n_sources", len({e.card_id for e in all_ev_map.values()}))
            )
            n_platforms = int(
                src_counts.get("n_platforms", len({e.source for e in all_ev_map.values()}))
            )
            parent.output = (
                f"scored {len(fixed_scores)} dims, n_sources={n_sources}, n_platforms={n_platforms}"
            )
            return {
                "scores": [s.model_dump(mode="json") for s in fixed_scores],
                "n_sources": n_sources,
                "n_platforms": n_platforms,
                "most_similar_card": most_similar,
                "evidence": [e.model_dump(mode="json") for e in all_ev_map.values()],
            }
    finally:
        await asyncio.gather(kb.aclose(), analyst.aclose(), scorer.aclose(), critic.aclose())
