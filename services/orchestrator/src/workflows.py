"""Validate, Discover, What-If, and Challenge workflows for M3 Orchestrator."""

from __future__ import annotations

import asyncio
import json
import logging
from typing import Any

from common.budget import Budget, BudgetExceeded, NeedsApproval
from common.cache import TTL_VERDICT_S, get_json, profile_fingerprint, set_json, verdict_key
from common.config import load_config
from common.http import ServiceClient
from common.llm import LLMClient
from common.settings import find_dir, get_settings
from common.tracing import Tracer
from contracts import Verdict
from pydantic import BaseModel, Field

from .fsm import EventEmitter, Machine, PauseRun, RunContext, Step, StopRun

log = logging.getLogger(__name__)


class _ClarifyQ(BaseModel):
    field: str
    question: str
    options: list[str] = Field(default_factory=list)


class _ClarifyOut(BaseModel):
    questions: list[_ClarifyQ] = Field(default_factory=list)


def _rubrics_version() -> str:
    try:
        rdir = find_dir("rubrics", marker="demand_pain.yaml")
        return (rdir / "VERSION").read_text(encoding="utf-8").strip()
    except Exception:
        return "r2"


def _load_clarifier_prompt() -> str:
    pdir = find_dir("prompts", marker="clarifier/CURRENT")
    cur = (pdir / "clarifier" / "CURRENT").read_text(encoding="utf-8").strip()
    return (pdir / "clarifier" / cur).read_text(encoding="utf-8")


def _scorer_version() -> str:
    try:
        return str(load_config("models").get("scorer", {}).get("version", "v1"))
    except Exception:
        return "v1"


def _verdict_versions(verdict_cfg: dict[str, Any]) -> tuple[str, str]:
    # The scorer model version is part of the engine key, so a model change invalidates
    # cached verdicts instead of serving scores from the previous model.
    return (
        f"{verdict_cfg.get('engine_version', 'm11@v1')}+scorer@{_scorer_version()}",
        str(verdict_cfg.get("weights_version", "w1")),
    )


def _field_bounds(field: str, ctx: RunContext) -> tuple[str, float, float, int | None, int | None]:
    f = field.lower()
    avail = max(
        10, ctx.profile.hours_per_week * ctx.profile.weeks_available * ctx.profile.team_size
    )
    if any(k in f for k in ("hour", "scope", "mvp", "effort", "stack", "compute")):
        return "feasibility", 1.5, 4.5, int(avail * 1.4), max(8, int(avail * 0.4))
    if any(k in f for k in ("risk", "legal", "privacy", "api", "platform", "compliance")):
        return "risk", 1.5, 4.0, None, None
    if any(k in f for k in ("comp", "market", "alt", "existing")):
        return "competition", 1.5, 4.0, None, None
    if any(k in f for k in ("pain", "demand", "problem")):
        return "demand_pain", 1.5, 4.0, None, None
    return "differentiation", 1.5, 4.5, None, None


async def _question_flips_verdict(
    clients: Clients,
    ctx: RunContext,
    q: dict[str, Any],
    rubric_v: str,
) -> bool:
    """Return True if probing the unknown field at plausible min vs max changes M11's verdict."""
    dim, lo, hi, h_lo, h_hi = _field_bounds(str(q.get("field", "")), ctx)
    dims = ("demand_pain", "competition", "differentiation", "feasibility", "risk", "learning")

    def _req(tag: str, val: float, est_h: int | None) -> dict[str, Any]:
        scores = []
        for d in dims:
            entry: dict[str, Any] = {
                "dimension": d,
                "score": val if d == dim else 3.2,
                "confidence": 0.85,
                "evidence_ids": ["probe#c0"],
                "features": {},
                "reason": "Clarify sensitivity probe.",
                "rubric_version": f"{d}@v1",
                "model": "probe",
                "abstained": False,
            }
            if d == "feasibility" and est_h is not None:
                entry["estimated_hours"] = est_h
            scores.append(entry)
        return {
            "idea_id": ctx.idea_id,
            "version": ctx.version,
            "run_id": f"{ctx.run_id}_{tag}",
            "profile": ctx.profile.model_dump(mode="json"),
            "scores": scores,
            "n_sources": 5,
            "n_platforms": 2,
            "rubrics_version": rubric_v,
        }

    try:
        r_min, r_max = await asyncio.gather(
            clients.verdict.post_json("/verdict", _req("cmin", lo, h_lo)),
            clients.verdict.post_json("/verdict", _req("cmax", hi, h_hi)),
        )
        return r_min.get("verdict") != r_max.get("verdict")
    except Exception:
        return True


async def _enforce_budget_and_policy(
    clients: Clients,
    emitter: EventEmitter,
    ctx: RunContext,
    *,
    action: str,
    estimate_usd: float,
) -> None:
    spent_usd = 0.0
    limit_usd = float(load_config("budgets").get("per_run", {}).get("max_cost_usd", 0.05))
    budget: Budget | None = None
    if clients.redis is not None:
        budget = Budget(clients.redis, ctx.run_id)
        if ctx.approved:
            await budget.approve()
        snap = await budget.usage()
        spent_usd = snap.cost

    try:
        pol = await clients.critic.post_json(
            "/approval-policy",
            {
                "estimate_usd": estimate_usd,
                "spent_usd": spent_usd,
                "approved": ctx.approved,
            },
        )
        decision = str(pol.get("decision", "allow"))
        if decision == "deny":
            raise StopRun(str(pol.get("reason") or "budget hard cap exceeded"))
        if decision == "ask" and not ctx.declined:
            ctx.data["pending_approval"] = {
                "action": action,
                "estimate_usd": estimate_usd,
                "spent_usd": spent_usd,
                "limit_usd": limit_usd,
            }
            await emitter.emit(
                ctx,
                "approval_required",
                str(pol.get("reason") or f"Estimated cost ${estimate_usd:.3f} requires approval"),
                data=ctx.data["pending_approval"],
            )
            raise PauseRun("approval_required")
    except (PauseRun, StopRun):
        raise
    except Exception as exc:
        log.debug("critic /approval-policy skipped (%s); relying on Budget", exc)

    if budget is not None:
        try:
            await budget.charge(steps=1, cost=estimate_usd)
        except NeedsApproval as na:
            ctx.data["pending_approval"] = {
                "action": action,
                "estimate_usd": estimate_usd,
                "spent_usd": na.used,
                "limit_usd": na.limit,
            }
            await emitter.emit(
                ctx,
                "approval_required",
                f"Estimated step cost ${estimate_usd:.3f} exceeds soft cap ${na.limit:.2f}",
                data=ctx.data["pending_approval"],
            )
            raise PauseRun("approval_required") from na
        except BudgetExceeded as be:
            raise StopRun(str(be)) from be


class Clients:
    def __init__(self, redis_client: Any) -> None:
        s = get_settings()
        self.redis = redis_client
        self.profile = ServiceClient(s.profile_url, name="profile", timeout=15.0)
        self.kb = ServiceClient(s.kb_url, name="kb", timeout=20.0)
        self.analyst = ServiceClient(s.analyst_url, name="analyst", timeout=30.0)
        self.validators = ServiceClient(
            s.validators_url, name="validators", timeout=420.0, retries=0
        )
        self.ideation = ServiceClient(s.ideation_url, name="ideation", timeout=360.0, retries=0)
        self.verdict = ServiceClient(s.verdict_url, name="verdict", timeout=15.0)
        self.critic = ServiceClient(s.critic_url, name="critic", timeout=20.0)

    async def aclose(self) -> None:
        await asyncio.gather(
            self.profile.aclose(),
            self.kb.aclose(),
            self.analyst.aclose(),
            self.validators.aclose(),
            self.ideation.aclose(),
            self.verdict.aclose(),
            self.critic.aclose(),
        )


def build_validate_machine(clients: Clients, emitter: EventEmitter, persist_fn: Any) -> Machine:
    verdict_cfg = load_config("verdict")
    engine_v, weights_v = _verdict_versions(verdict_cfg)
    rubric_v = _rubrics_version()
    retries_cfg = load_config("budgets").get("retries", {})
    tool_retries = int(retries_cfg.get("tool", 1))

    async def intake(ctx: RunContext) -> str:
        # Check Redis verdict cache (must include profile & rubric versions)
        if clients.redis is not None and not ctx.data.get("skip_cache"):
            vkey = verdict_key(
                ctx.idea_text,
                ctx.profile.user_id,
                ctx.profile.profile_version,
                rubric_v,
                engine_v,
                weights_v,
                profile_fingerprint(ctx.profile.model_dump(mode="json")),
            )
            cached = await get_json(clients.redis, vkey, "verdict")
            if cached is not None:
                cached["cache_hit"] = True
                ctx.result = cached
                await emitter.emit(ctx, "result", "verdict cache hit", data=cached)
                await Tracer(ctx.run_id, "verdict").event(
                    "final_verdict", output=json.dumps({"verdict": cached.get("verdict")})
                )
                return "done"
        return "clarify"

    async def clarify(ctx: RunContext) -> str:
        if ctx.data.get("clarify_done") or ctx.answers or ctx.data.get("skip_clarify"):
            if ctx.answers and not ctx.data.get("answers_applied"):
                extra = "; ".join(f"{k}: {v}" for k, v in ctx.answers.items())
                ctx.idea_text = f"{ctx.idea_text} ({extra})"
                ctx.data["answers_applied"] = True
            ctx.data["clarify_done"] = True
            return "budget_gate"

        # Only ask clarifying questions when idea text is brief/ambiguous (< 12 words)
        if len(ctx.idea_text.split()) >= 12:
            ctx.data["clarify_done"] = True
            return "budget_gate"

        try:
            llm = LLMClient(agent="clarifier", run_id=ctx.run_id)
            res = await llm.complete(
                _load_clarifier_prompt(),
                f"IDEA: {ctx.idea_text}\nPROFILE: {ctx.profile.model_dump_json()}",
                schema=_ClarifyOut,
                max_tokens=1200,
            )
            qs = [q.model_dump() for q in res.parsed.questions[:3]]
        except Exception:
            qs = [
                {
                    "field": "target_user",
                    "question": "Who is the primary target user and core MVP scope?",
                    "options": ["Solo students", "Small dev teams", "Local businesses"],
                }
            ]

        if qs:
            flips = await asyncio.gather(
                *[_question_flips_verdict(clients, ctx, q, rubric_v) for q in qs]
            )
            qs = [q for q, flipped in zip(qs, flips, strict=False) if flipped][:3]

        if not qs:
            ctx.data["clarify_done"] = True
            return "budget_gate"

        ctx.data["questions"] = qs
        ctx.data["clarify_done"] = True
        await emitter.emit(ctx, "question", qs[0]["question"], data={"questions": qs})
        raise PauseRun("clarifying_questions")

    async def budget_gate(ctx: RunContext) -> str:
        if ctx.declined:
            return "scorers"
        est = float(ctx.data.get("estimated_step_cost_usd", 0.015))
        await _enforce_budget_and_policy(
            clients,
            emitter,
            ctx,
            action="run_validation_scorers",
            estimate_usd=est,
        )
        return "scorers"

    async def scorers(ctx: RunContext) -> str:
        if ctx.declined:
            # User declined expensive step -> finish gracefully with INSUFFICIENT_EVIDENCE
            ctx.data["score_bundle"] = {
                "scores": [],
                "n_sources": 0,
                "n_platforms": 0,
                "evidence": [],
            }
            return "verdict"

        out = await clients.validators.post_json(
            "/score-all",
            {
                "run_id": ctx.run_id,
                "idea": ctx.idea_text,
                "profile": ctx.profile.model_dump(mode="json"),
            },
            headers={"X-Run-Id": ctx.run_id},
        )
        ctx.data["score_bundle"] = out
        return "verdict"

    async def verdict_step(ctx: RunContext) -> str:
        bundle = ctx.data.get("score_bundle") or {}
        scores = bundle.get("scores") or []
        if not scores:
            # Empty / declined -> ask M11 with minimal abstained set or build fallback
            scores = [
                {
                    "dimension": d,
                    "score": None,
                    "confidence": 0.1,
                    "evidence_ids": [],
                    "features": {},
                    "reason": "Step declined before scoring.",
                    "rubric_version": f"{d}@v1",
                    "model": "abstained",
                    "abstained": True,
                }
                for d in (
                    "demand_pain",
                    "competition",
                    "differentiation",
                    "feasibility",
                    "risk",
                    "learning",
                )
            ]

        vreq = {
            "idea_id": ctx.idea_id,
            "version": ctx.version,
            "run_id": ctx.run_id,
            "profile": ctx.profile.model_dump(mode="json"),
            "scores": scores,
            "n_sources": int(bundle.get("n_sources", 0)),
            "n_platforms": int(bundle.get("n_platforms", 0)),
            "rubrics_version": rubric_v,
        }
        v_raw = await clients.verdict.post_json("/verdict", vreq)
        ctx.data["verdict_raw"] = v_raw
        return "challenge"

    async def challenge_step(ctx: RunContext) -> str:
        v_raw = ctx.data.get("verdict_raw") or {}
        if v_raw.get("verdict") == "INSUFFICIENT_EVIDENCE" or ctx.declined:
            return "card"

        bundle = ctx.data.get("score_bundle") or {}
        ev = bundle.get("evidence") or []
        if not ev:
            return "card"

        try:
            obj_res = await clients.ideation.post_json(
                "/challenge-objections",
                {
                    "run_id": ctx.run_id,
                    "idea": ctx.idea_text,
                    "evidence": ev[:6],
                },
                headers={"X-Run-Id": ctx.run_id},
            )
            accepted = obj_res.get("objections") or []
        except Exception as exc:
            log.warning("challenge step skipped: %s", exc)
            accepted = []

        if accepted:
            mapped_objs = [
                {
                    "dimension": "competition",
                    "claim": o["claim"],
                    "evidence_ids": o.get("evidence_ids", []),
                }
                for o in accepted[:2]
            ]
            vreq = {
                "idea_id": ctx.idea_id,
                "version": ctx.version,
                "run_id": ctx.run_id,
                "profile": ctx.profile.model_dump(mode="json"),
                "scores": v_raw["scores"],
                "n_sources": int(v_raw.get("n_sources", 0)),
                "n_platforms": int(v_raw.get("n_platforms", 0)),
                "accepted_objections": mapped_objs,
                "rubrics_version": rubric_v,
            }
            v_raw = await clients.verdict.post_json("/challenge-apply", vreq)
            ctx.data["verdict_raw"] = v_raw
        return "card"

    async def card_step(ctx: RunContext) -> str:
        v_raw = ctx.data["verdict_raw"]
        verdict_obj = Verdict.model_validate(v_raw)
        ctx.result = verdict_obj.model_dump(mode="json")

        # Save to M2 profile service (best-effort if idea/version exists)
        try:
            await clients.profile.post_json("/verdicts", ctx.result)
        except Exception as exc:
            log.info("save verdict to profile skipped (%s)", exc)

        # Cache verdict in Redis
        if clients.redis is not None:
            vkey = verdict_key(
                ctx.idea_text,
                ctx.profile.user_id,
                ctx.profile.profile_version,
                rubric_v,
                engine_v,
                weights_v,
                profile_fingerprint(ctx.profile.model_dump(mode="json")),
            )
            await set_json(clients.redis, vkey, ctx.result, TTL_VERDICT_S)

        await Tracer(ctx.run_id, "verdict").event(
            "final_verdict", output=json.dumps({"verdict": verdict_obj.verdict})
        )
        await emitter.emit(
            ctx,
            "result",
            f"Verdict: {verdict_obj.verdict} ({verdict_obj.score})",
            data=ctx.result,
        )
        return "done"

    steps = {
        "start": Step("start", intake),
        "intake": Step("intake", intake),
        "clarify": Step("clarify", clarify),
        "budget_gate": Step("budget_gate", budget_gate),
        "scorers": Step(
            "scorers",
            scorers,
            hash_fn=lambda c: {
                "idea": c.idea_text,
                "profile": c.profile.model_dump(),
                "dec": c.declined,
            },
            retries=min(1, tool_retries),
        ),
        "verdict": Step(
            "verdict",
            verdict_step,
            hash_fn=lambda c: c.data.get("score_bundle"),
        ),
        "challenge": Step("challenge", challenge_step),
        "card": Step("card", card_step),
    }
    return Machine(steps, emitter=emitter, persist_fn=persist_fn, terminal_state="done")


def build_discover_machine(clients: Clients, emitter: EventEmitter, persist_fn: Any) -> Machine:
    async def niches_step(ctx: RunContext) -> str:
        niches = await clients.analyst.get_json("/niches")
        gaps = await clients.analyst.get_json("/gaps")
        ctx.data["niches"] = niches if isinstance(niches, list) else niches.get("niches", [])
        ctx.data["gaps"] = gaps if isinstance(gaps, list) else gaps.get("gaps", [])
        return "debate"

    async def debate_step(ctx: RunContext) -> str:
        if ctx.declined:
            ctx.data["survivors"] = []
            ctx.data["dropped"] = []
            return "rank"

        await _enforce_budget_and_policy(
            clients,
            emitter,
            ctx,
            action="run_ideation_debate",
            estimate_usd=0.02,
        )

        res = await clients.ideation.post_json(
            "/debate",
            {
                "run_id": ctx.run_id,
                "profile": ctx.profile.model_dump(mode="json"),
                "niches": ctx.data.get("niches", []),
                "gaps": ctx.data.get("gaps", []),
                "rounds_max": 3,
                "niche_hint": ctx.niche_hint,
            },
            headers={"X-Run-Id": ctx.run_id},
        )
        ctx.data["survivors"] = res.get("survivors") or []
        ctx.data["dropped"] = res.get("dropped") or []
        return "validate_each"

    async def validate_each_step(ctx: RunContext) -> str:
        # Serialize per-idea validation so single-node llama.cpp does not queue >420s across ideas.
        sem = asyncio.Semaphore(1)
        survivors = ctx.data.get("survivors") or []

        async def _val_one(idx: int, cand: dict[str, Any]) -> dict[str, Any]:
            async with sem:
                sub_ctx = RunContext(
                    run_id=f"{ctx.run_id}_s{idx}",
                    user_id=ctx.user_id,
                    kind="validate",
                    profile=ctx.profile,
                    idea_id=f"{ctx.run_id}_idea_{idx}",
                    version=1,
                    idea_text=f"{cand['title']}: {cand['one_liner']}",
                    state="intake",
                    data={"skip_clarify": True, "skip_cache": False},
                    approved=True,
                )
                m = build_validate_machine(clients, emitter, persist_fn=None)
                done_ctx = await m.execute(sub_ctx)
                return {"idea": cand, "verdict": done_ctx.result}

        validated = await asyncio.gather(*[_val_one(i, c) for i, c in enumerate(survivors[:2])])
        ctx.data["validated"] = list(validated)
        return "rank"

    async def rank_step(ctx: RunContext) -> str:
        validated = ctx.data.get("validated") or []
        ranked = sorted(
            validated,
            key=lambda x: (
                0 if (x.get("verdict") or {}).get("verdict") == "GO" else 1,
                -float((x.get("verdict") or {}).get("score") or 0.0),
            ),
        )
        ctx.result = {
            "ranked_ideas": ranked,
            "dropped_ideas": ctx.data.get("dropped") or [],
            "niches": ctx.data.get("niches", [])[:5],
        }
        await emitter.emit(
            ctx,
            "result",
            f"Discover complete: {len(ranked)} ranked ideas",
            data=ctx.result,
        )
        return "done"

    steps = {
        "start": Step("start", niches_step),
        "niches": Step("niches", niches_step),
        "debate": Step("debate", debate_step),
        "validate_each": Step("validate_each", validate_each_step),
        "rank": Step("rank", rank_step),
    }
    return Machine(steps, emitter=emitter, persist_fn=persist_fn, terminal_state="done")
