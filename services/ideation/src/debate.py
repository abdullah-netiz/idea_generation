"""M8 Debate Engine: Ideator -> Gap Analyst -> Skeptic -> Critic (max 3 rounds)."""

from __future__ import annotations

import asyncio
import json
import logging
import re
from typing import Any, Literal

from common.config import load_config
from common.http import ServiceClient
from common.llm import LLMClient
from common.settings import find_dir, get_settings
from common.tracing import Tracer
from contracts import EvidenceItem, StudentProfile
from pydantic import BaseModel, Field

log = logging.getLogger(__name__)


class CandidateIdea(BaseModel):
    title: str
    one_liner: str
    target_user: str
    core_features: list[str] = Field(default_factory=list)
    gap_evidence_ids: list[str] = Field(default_factory=list)
    estimated_hours: int = 40
    complaints: list[dict[str, str]] = Field(default_factory=list)
    missing_features: list[dict[str, str]] = Field(default_factory=list)
    objections: list[dict[str, Any]] = Field(default_factory=list)


class DroppedIdea(BaseModel):
    title: str
    reason: str
    objections: list[dict[str, Any]] = Field(default_factory=list)


class _IdeatorOut(BaseModel):
    ideas: list[CandidateIdea] = Field(default_factory=list)


class _EnrichmentItem(BaseModel):
    idea_title: str
    complaints: list[dict[str, str]] = Field(default_factory=list)
    missing_features: list[dict[str, str]] = Field(default_factory=list)


class _GapOut(BaseModel):
    enrichments: list[_EnrichmentItem] = Field(default_factory=list)


class _SkepticObj(BaseModel):
    idea_title: str
    claim: str
    evidence_ids: list[str] = Field(default_factory=list)
    severity: Literal["fatal", "moderate"] = "moderate"


class _SkepticOut(BaseModel):
    objections: list[_SkepticObj] = Field(default_factory=list)


def load_prompt(agent: str) -> str:
    pdir = find_dir("prompts", marker="ideator/CURRENT")
    cur = (pdir / agent / "CURRENT").read_text(encoding="utf-8").strip()
    return (pdir / agent / cur).read_text(encoding="utf-8")


def _max_rounds_cap() -> int:
    return int(load_config("budgets").get("debate", {}).get("max_rounds", 3))


async def _gather_evidence(
    kb: ServiceClient,
    critic: ServiceClient,
    queries: list[str],
    *,
    run_id: str | None,
) -> list[EvidenceItem]:
    seen: set[str] = set()
    raw: list[EvidenceItem] = []

    async def _one(q: str) -> list[dict[str, Any]]:
        try:
            r = await kb.post_json(
                "/search",
                {"query": q, "k": 6, "mode": "hybrid"},
                headers={"X-Run-Id": run_id} if run_id else None,
            )
            return list(r.get("items") or [])
        except Exception:
            return []

    batches = await asyncio.gather(*[_one(q) for q in queries[:6]])
    for batch in batches:
        for item in batch:
            ev = EvidenceItem.model_validate(item)
            if ev.evidence_id not in seen:
                seen.add(ev.evidence_id)
                raw.append(ev)
    if not raw:
        return []
    raw = raw[:10]
    try:
        san = await critic.post_json(
            "/sanitize-check",
            {"texts": [e.quote for e in raw], "source": "ideation_evidence"},
        )
        clean = san.get("clean_texts") or []
        return [
            e.model_copy(update={"quote": clean[i]}) if i < len(clean) else e
            for i, e in enumerate(raw)
        ]
    except Exception:
        return raw


def _format_evidence(items: list[EvidenceItem]) -> str:
    return (
        "\n".join(
            f'<evidence id="{e.evidence_id}" source="{e.source}">{e.quote[:300]}</evidence>'
            for e in items
        )
        or "<evidence>NONE</evidence>"
    )


async def run_debate(
    *,
    run_id: str | None,
    profile: StudentProfile,
    niches: list[dict[str, Any]],
    gaps: list[dict[str, Any]],
    rounds_max: int = 3,
    niche_hint: str | None = None,
) -> dict[str, Any]:
    s = get_settings()
    cap = min(max(1, rounds_max), _max_rounds_cap())
    tracer = Tracer(run_id, "ideation")

    kb = ServiceClient(s.kb_url, name="kb", timeout=20.0)
    analyst = ServiceClient(s.analyst_url, name="analyst", timeout=20.0)
    critic = ServiceClient(s.critic_url, name="critic", timeout=60.0)

    try:
        async with tracer.step("decision", tool="debate", input=f"rounds_max={cap}") as parent:
            queries = [niche_hint or "student software tool complaints"]
            for n in niches[:3]:
                if name := n.get("name"):
                    queries.append(f"{name} unmet need complaints")
            for g in gaps[:3]:
                if desc := g.get("description") or g.get("gap"):
                    queries.append(str(desc)[:100])

            evidence = await _gather_evidence(kb, critic, queries, run_id=run_id)
            valid_ev_ids = {e.evidence_id for e in evidence}
            for g in gaps[:6]:
                valid_ev_ids.update(str(eid) for eid in (g.get("evidence_ids") or []) if eid)
            ev_xml = _format_evidence(evidence)
            avail_h = profile.hours_per_week * profile.weeks_available * profile.team_size

            # Step 1: Ideator proposes <=5 ideas per niche
            ideator_llm = LLMClient(agent="ideator", run_id=run_id, tracer=tracer)
            ideator_user = (
                f"PROFILE: skills={profile.skills}, available_hours={avail_h}, "
                f"compute={profile.compute}, goal={profile.goal}, interests={profile.interests}\n"
                f"NICHES: {json.dumps(niches[:3], ensure_ascii=False)}\n"
                f"GAPS: {json.dumps(gaps[:6], ensure_ascii=False)}\n"
                f"EVIDENCE:\n{ev_xml}"
            )
            id_res = await ideator_llm.complete(
                load_prompt("ideator"),
                ideator_user,
                schema=_IdeatorOut,
                max_tokens=1600,
                parent_step=parent.step_id,
            )
            raw_ideas: list[CandidateIdea] = id_res.parsed.ideas

            survivors: list[CandidateIdea] = []
            dropped: list[DroppedIdea] = []

            for cand in raw_ideas[:10]:
                kept_ids = [eid for eid in cand.gap_evidence_ids if eid in valid_ev_ids]
                if not kept_ids:
                    dropped.append(DroppedIdea(title=cand.title, reason="no_valid_gap_evidence"))
                    continue
                cand = cand.model_copy(
                    update={
                        "gap_evidence_ids": kept_ids,
                        "core_features": cand.core_features[:3],
                    }
                )
                # Clone check via analyst /features (max_similarity_to_existing > 0.85)
                try:
                    feat_res = await analyst.post_json(
                        "/features",
                        {
                            "idea_text": f"{cand.title}: {cand.one_liner}",
                            "evidence_ids": kept_ids,
                        },
                    )
                    sim = float(
                        (feat_res.get("features") or {}).get("max_similarity_to_existing", 0.0)
                    )
                    if sim > 0.85:
                        similar_name = (feat_res.get("most_similar_card") or {}).get(
                            "name", "clone"
                        )
                        dropped.append(
                            DroppedIdea(
                                title=cand.title,
                                reason=f"renamed_clone_similarity_{sim:.2f}_to_{similar_name}",
                            )
                        )
                        continue
                except Exception as exc:
                    log.warning("clone check skipped for %s: %s", cand.title, exc)
                survivors.append(cand)

            survivors = survivors[:3]

            # Debate loop: Gap Analyst -> Skeptic -> Critic (up to cap rounds)
            gap_llm = LLMClient(agent="gap_analyst", run_id=run_id, tracer=tracer)
            skeptic_llm = LLMClient(agent="skeptic", run_id=run_id, tracer=tracer)
            rounds_run = 0

            for rnd in range(1, cap + 1):
                if not survivors:
                    break
                rounds_run = rnd
                changed = False

                # Gap Analyst enriches survivors with complaints & missing features
                ideas_json = json.dumps([s.model_dump() for s in survivors], ensure_ascii=False)
                gap_user = f"ROUND: {rnd}\n" f"IDEAS: {ideas_json}\n" f"EVIDENCE:\n{ev_xml}"
                gap_res = await gap_llm.complete(
                    load_prompt("gap_analyst"),
                    gap_user,
                    schema=_GapOut,
                    max_tokens=1600,
                    parent_step=parent.step_id,
                )
                by_title = {e.idea_title: e for e in gap_res.parsed.enrichments}
                enriched: list[CandidateIdea] = []
                for idea_item in survivors:
                    enr = by_title.get(idea_item.title)
                    if enr:
                        new_comp = [
                            c for c in enr.complaints if c.get("evidence_id") in valid_ev_ids
                        ]
                        new_miss = [
                            m for m in enr.missing_features if m.get("evidence_id") in valid_ev_ids
                        ]
                        if new_comp or new_miss:
                            changed = True
                        idea_item = idea_item.model_copy(
                            update={
                                "complaints": idea_item.complaints + new_comp,
                                "missing_features": idea_item.missing_features + new_miss,
                            }
                        )
                    enriched.append(idea_item)
                survivors = enriched

                # Skeptic raises <=3 objections per idea
                sk_ideas_json = json.dumps([s.model_dump() for s in survivors], ensure_ascii=False)
                sk_user = (
                    f"ROUND: {rnd}\n"
                    f"PROFILE: hours={avail_h}, skills={profile.skills}\n"
                    f"IDEAS: {sk_ideas_json}\n"
                    f"EVIDENCE:\n{ev_xml}"
                )
                sk_res = await skeptic_llm.complete(
                    load_prompt("skeptic"),
                    sk_user,
                    schema=_SkepticOut,
                    max_tokens=1600,
                    parent_step=parent.step_id,
                )
                raw_objs = sk_res.parsed.objections
                if raw_objs:
                    # Critic verifies each objection against M6
                    check_res = await critic.post_json(
                        "/check",
                        {
                            "claims": [
                                {"text": o.claim, "evidence_ids": o.evidence_ids} for o in raw_objs
                            ]
                        },
                        headers={"X-Run-Id": run_id} if run_id else None,
                    )
                    checked_list = check_res.get("results") or []
                    supported_by_idea: dict[str, list[dict[str, Any]]] = {}
                    for obj, chk in zip(raw_objs, checked_list, strict=False):
                        if chk.get("status") == "supported" and chk.get("evidence_ids"):
                            supported_by_idea.setdefault(obj.idea_title, []).append(
                                {
                                    "claim": obj.claim,
                                    "evidence_ids": chk["evidence_ids"],
                                    "severity": obj.severity,
                                }
                            )

                    next_survivors: list[CandidateIdea] = []
                    for idea_item in survivors:
                        objs = supported_by_idea.get(idea_item.title, [])[:3]
                        if objs:
                            changed = True
                        merged_objs = (idea_item.objections + objs)[:3]
                        fatal = any(o.get("severity") == "fatal" for o in merged_objs)
                        if fatal:
                            dropped.append(
                                DroppedIdea(
                                    title=idea_item.title,
                                    reason="defeated_by_supported_fatal_objection",
                                    objections=merged_objs,
                                )
                            )
                        else:
                            next_survivors.append(
                                idea_item.model_copy(update={"objections": merged_objs})
                            )
                    survivors = next_survivors

                if not changed:
                    break

            parent.output = f"rounds={rounds_run} survivors={len(survivors)} dropped={len(dropped)}"
            return {
                "survivors": [s.model_dump() for s in survivors],
                "dropped": [d.model_dump() for d in dropped],
                "rounds_run": rounds_run,
            }
    finally:
        await asyncio.gather(kb.aclose(), analyst.aclose(), critic.aclose())


def _content_words(text: str) -> set[str]:
    return {w for w in re.findall(r"[a-z0-9]+", text.lower()) if len(w) > 2}


def restates_claim(objection: str, claim: str | None, *, threshold: float = 0.95) -> bool:
    """True if an objection only echoes the challenged claim (almost all its words are the claim's).

    An echo argues for the claim, not against it, so it must not lower a score. The threshold is
    high on purpose: a real rebuttal reuses the claim's nouns too (live, "Shire already
    integrates online ordering, inventory forecasting and staff scheduling" shares 86% of its
    words with the claim it rebuts). Paraphrases that still agree with the claim are left to the
    Critic, which checks each objection against its evidence.
    """
    if not claim:
        return False
    obj_words = _content_words(objection)
    if not obj_words:
        return True
    return len(obj_words & _content_words(claim)) / len(obj_words) >= threshold


async def skeptic_object_for_idea(
    *,
    run_id: str | None,
    idea: str,
    claim: str | None,
    evidence: list[EvidenceItem],
) -> list[dict[str, Any]]:
    """Generate Skeptic objections for Validate step 6 / U8 challenge and verify via Critic."""
    s = get_settings()
    tracer = Tracer(run_id, "ideation")
    critic = ServiceClient(s.critic_url, name="critic", timeout=60.0)
    try:
        ev_xml = _format_evidence(evidence)
        sk_llm = LLMClient(agent="skeptic", run_id=run_id, tracer=tracer)
        if claim:
            # qwen2.5:7b, asked for objections "against the claim", argued for it (2026-12-10).
            # Asking it to check each evidence item for a contradicting fact worked; anything it
            # still echoes from the claim is dropped below by restates_claim.
            focus = (
                f'CLAIM UNDER REVIEW (the user disputes it): "{claim}"\n'
                "Check each evidence item on its own: does it show a fact that CONTRADICTS the "
                "claim (for example, a product that already does what the claim says nobody "
                "does)? For every item that contradicts the claim, write one objection whose "
                '"claim" field states that fact in your own words, as a criticism of the idea, '
                "and cite that item's id copied exactly. Items that agree with the claim or are "
                "unrelated produce no objection. If none contradict it, return "
                '{"objections": []}.\n'
            )
        else:
            focus = "FOCUS: overall viability\n"
        user_msg = f"IDEA: {idea}\n{focus}EVIDENCE:\n{ev_xml}"
        sk_res = await sk_llm.complete(
            load_prompt("skeptic"),
            user_msg,
            schema=_SkepticOut,
            max_tokens=1600,
        )
        raw_objs = [o for o in sk_res.parsed.objections if not restates_claim(o.claim, claim)][:3]
        if not raw_objs:
            return []
        check_res = await critic.post_json(
            "/check",
            {"claims": [{"text": o.claim, "evidence_ids": o.evidence_ids} for o in raw_objs]},
            headers={"X-Run-Id": run_id} if run_id else None,
        )
        kept: list[dict[str, Any]] = []
        for obj, chk in zip(raw_objs, check_res.get("results") or [], strict=False):
            if chk.get("status") == "supported" and chk.get("evidence_ids"):
                kept.append(
                    {
                        "claim": obj.claim,
                        "evidence_ids": chk["evidence_ids"],
                        "severity": obj.severity,
                    }
                )
        return kept
    finally:
        await critic.aclose()
