"""decide(req, cfg) -> Verdict: the only place where a verdict is made. Pure, deterministic."""

from __future__ import annotations

from contracts import (
    DIMENSIONS,
    DimensionScore,
    GateResult,
    StudentProfile,
    Verdict,
    VerdictRequest,
    WhatIfChange,
    WhatIfRequest,
)
from pydantic import ValidationError

from .config import EngineConfig
from .core import GO, NO_GO, PIVOT, Outcome, evaluate
from .errors import EngineInputError
from .inputs import inputs_from_request
from .sensitivity import SensitivityResult, _num, run_sensitivity
from .whatif import search

SCORED_LABELS = (GO, PIVOT, NO_GO)
PROFILE_CHANGE_KEYS = ("hours_per_week", "weeks_available", "team_size")


def _output_scores(req: VerdictRequest, out: Outcome) -> list[DimensionScore]:
    """The request's scores after the challenge, in fixed dimension order."""
    by_dim = {s.dimension: s for s in req.scores}
    result: list[DimensionScore] = []
    for d in DIMENSIONS:
        s = by_dim.get(d)
        if s is None:
            continue
        eff = out.dims[d]
        if eff.score != s.score or eff.confidence != s.confidence:
            s = s.model_copy(
                update={
                    "score": None if eff.score is None else round(eff.score, 4),
                    "confidence": round(eff.confidence, 6),
                }
            )
        result.append(s)
    return result


def decide(req: VerdictRequest, cfg: EngineConfig, with_extras: bool = True) -> Verdict:
    inp = inputs_from_request(req, cfg)
    out = evaluate(inp, cfg)

    stability: str | None = None
    flips: list[str] = []
    sensitivity: dict[str, int] = {}
    suggestions: list[WhatIfChange] = []
    if with_extras:
        if out.label in SCORED_LABELS and out.score is not None:
            sens = run_sensitivity(inp, cfg, base=out)
            stability = sens.stability
            flips = list(sens.flips)
            sensitivity = {"runs": sens.runs, "flipped": sens.flipped}
        if out.label != GO or stability == "BORDERLINE":
            suggestions = [
                WhatIfChange(
                    change=s.change,
                    dimension=s.dimension,
                    delta=s.delta,
                    new_score=s.new_score,
                    new_verdict=s.new_verdict,  # type: ignore[arg-type]
                    stable=s.stable,
                )
                for s in search(inp, cfg, base=out)[: cfg.max_suggestions]
            ]

    override = req.weights_override is not None
    return Verdict(
        idea_id=req.idea_id,
        version=req.version,
        run_id=req.run_id,
        verdict=out.label,  # type: ignore[arg-type]
        stability=stability,  # type: ignore[arg-type]
        score=None if out.score is None else round(out.score, 2),
        confidence=round(out.confidence, 4),
        gates=GateResult(
            evidence=out.gates["evidence"],  # type: ignore[arg-type]
            feasibility=out.gates["feasibility"],  # type: ignore[arg-type]
            risk=out.gates["risk"],  # type: ignore[arg-type]
            duplicate=out.gates["duplicate"],  # type: ignore[arg-type]
            detail=dict(out.gate_detail),
        ),
        weights={d: round(out.weights_used[d], 6) for d in DIMENSIONS},
        thresholds=cfg.thresholds(),
        scores=_output_scores(req, out),
        weakest_dimension=out.weakest,
        reasons=list(out.reasons),
        flips=flips,
        what_would_make_go=suggestions,
        sensitivity=sensitivity,
        versions={
            "engine": cfg.engine_version,
            "weights": cfg.weights_version,
            "profile_weights": ("override" if override else req.profile.goal)
            + f"@{cfg.weights_version}",
            "rubrics": req.rubrics_version,
        },
        n_sources=req.n_sources,
        n_platforms=req.n_platforms,
    )


def sensitivity_report(req: VerdictRequest, cfg: EngineConfig) -> SensitivityResult:
    inp = inputs_from_request(req, cfg)
    return run_sensitivity(inp, cfg)


def apply_whatif_request(wreq: WhatIfRequest) -> tuple[VerdictRequest, list[str]]:
    """Apply the explicit changes of a WhatIfRequest; returns the new request + descriptions."""
    base = wreq.base
    notes: list[str] = []
    by_dim = {s.dimension: s for s in base.scores}
    for dim, new in sorted(wreq.score_changes.items(), key=lambda kv: kv[0]):
        if dim not in DIMENSIONS:
            raise EngineInputError(f"score_changes names unknown dimension {dim!r}")
        if not 0 <= new <= 5:
            raise EngineInputError(f"score_changes.{dim} must be within 0..5, got {new}")
        if dim not in by_dim:
            raise EngineInputError(f"cannot change {dim}: no score for it in the request")
        old = by_dim[dim]
        if not old.evidence_ids:
            # a score must cite evidence (contracts.DimensionScore): never invent evidence ids
            raise EngineInputError(f"cannot set a score for {dim}: it has no evidence ids")
        by_dim[dim] = old.model_copy(update={"score": float(new), "abstained": False})
        was = "abstained" if old.score is None else _num(old.score)
        notes.append(f"what-if: {dim} {was}→{_num(float(new))}")
    if wreq.estimated_hours is not None:
        if wreq.estimated_hours < 0:
            raise EngineInputError("estimated_hours must be >= 0")
        feas = by_dim.get("feasibility")
        if feas is None:
            raise EngineInputError("cannot change estimated_hours: no feasibility score")
        by_dim["feasibility"] = feas.model_copy(update={"estimated_hours": wreq.estimated_hours})
        notes.append(f"what-if: estimated_hours {feas.estimated_hours}→{wreq.estimated_hours}")
    profile = base.profile
    if wreq.profile_changes:
        unknown = sorted(set(wreq.profile_changes) - set(PROFILE_CHANGE_KEYS))
        if unknown:
            raise EngineInputError(
                f"profile_changes may only change {list(PROFILE_CHANGE_KEYS)}" f"; got {unknown}"
            )
        try:
            profile = StudentProfile.model_validate(
                {**base.profile.model_dump(), **wreq.profile_changes}
            )
        except ValidationError as e:
            raise EngineInputError(f"invalid profile_changes: {e.errors()}") from e
        for k in sorted(wreq.profile_changes):
            notes.append(f"what-if: {k} {getattr(base.profile, k)}→{getattr(profile, k)}")
    scores = [by_dim[s.dimension] for s in base.scores]
    return base.model_copy(update={"scores": scores, "profile": profile}), notes


def decide_whatif(wreq: WhatIfRequest, cfg: EngineConfig) -> Verdict:
    """Explicit changes -> verdict of the changed request; no changes -> base verdict with the
    what-if search filled (what_would_make_go)."""
    req, notes = apply_whatif_request(wreq)
    v = decide(req, cfg)
    if notes:
        v = v.model_copy(update={"reasons": notes + list(v.reasons)})
    return v
