"""The decision pipeline without extras (no sensitivity, no what-if).

evaluate() is called once for the verdict itself and many times by sensitivity analysis and the
what-if search, so it works on the frozen `Inputs` and never touches pydantic models.

Order (Project §5.3):
  evidence gate -> feasibility gate -> risk gate -> duplicate gate
  -> abstained/missing first-five dimension -> challenge -> weighted score
  -> confidence -> GO / PIVOT / NO-GO by thresholds and floor.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field

from contracts import DIMENSIONS, GATED_DIMENSIONS

from .challenge import AppliedChange, apply_challenge
from .confidence import overall_confidence
from .config import EPS, EngineConfig
from .gates import GateCheck, duplicate_gate, evidence_gate, feasibility_gate, risk_gate
from .inputs import Dim, Inputs
from .scoring import renormalise, weighted_score

GO = "GO"
PIVOT = "PIVOT"
NO_GO = "NO-GO"
INSUFFICIENT = "INSUFFICIENT_EVIDENCE"
GATE_NAMES = ("evidence", "feasibility", "risk", "duplicate")
DIM_INDEX = {d: i for i, d in enumerate(DIMENSIONS)}


@dataclass(frozen=True)
class Outcome:
    label: str
    score: float | None  # unrounded weighted score; None when a gate stopped the decision
    confidence: float
    gates: Mapping[str, str]  # gate -> "pass" | "fail" | "skipped"
    gate_detail: Mapping[str, str]
    weakest: str | None
    reasons: tuple[str, ...]
    weights_used: Mapping[str, float]
    dims: Mapping[str, Dim]  # after challenge
    changes: tuple[AppliedChange, ...] = field(default=())


def _min_dim(dims: Mapping[str, Dim], names: list[str]) -> str | None:
    """Lowest-scoring dimension; ties broken by the fixed dimension order."""
    cands = [n for n in names if n in dims and dims[n].score is not None]
    if not cands:
        return None
    return min(cands, key=lambda n: (dims[n].score, DIM_INDEX[n]))


def evaluate(inp: Inputs, cfg: EngineConfig) -> Outcome:
    eff, changes = apply_challenge(inp.dims, inp.objections, cfg)
    conf = overall_confidence(
        [eff[d].confidence for d in DIMENSIONS if d in eff and eff[d].available],
        inp.n_sources,
        cfg,
    )
    gates = {g: "skipped" for g in GATE_NAMES}
    detail: dict[str, str] = {}
    reasons: list[str] = [c.describe() for c in changes]
    weights = dict(inp.weights)

    def stop(label: str, why: list[str]) -> Outcome:
        return Outcome(
            label,
            None,
            conf,
            gates,
            detail,
            None,
            tuple(why + reasons),
            weights,
            eff,
            tuple(changes),
        )

    def record(check: GateCheck) -> None:
        detail[check.name] = check.message
        if check.passed:
            gates[check.name] = "pass"
        elif not check.insufficient:
            gates[check.name] = "fail"
        # an "insufficient" gate stays "skipped": it could not be evaluated

    # 1. evidence gate
    ev = evidence_gate(inp.n_sources, inp.n_platforms, cfg)
    if ev.insufficient:
        gates["evidence"] = "fail"
        detail["evidence"] = ev.message
        return stop(INSUFFICIENT, [f"insufficient evidence: {m}" for m in ev.missing])
    record(ev)

    # 2. feasibility gate (uses raw scorer output: challenge never changes hours)
    fe = feasibility_gate(inp.dims, inp.available_hours)
    record(fe)
    if fe.insufficient:
        return stop(INSUFFICIENT, [f"insufficient evidence: {m}" for m in fe.missing])
    if not fe.passed:
        return stop(NO_GO, [f"feasibility gate failed: {fe.message}"])

    # 3. risk gate
    rk = risk_gate(inp.dims)
    record(rk)
    if not rk.passed:
        return stop(NO_GO, [f"risk gate failed: {rk.message}"])

    # 4. duplicate gate
    du = duplicate_gate(inp.dims, cfg)
    record(du)
    if not du.passed:
        return stop(NO_GO, [f"duplicate gate failed: {du.message}"])

    # 5. every first-five dimension needs an evidence-backed score
    missing = [d for d in GATED_DIMENSIONS if d not in inp.dims or not inp.dims[d].available]
    if missing:
        return stop(
            INSUFFICIENT,
            [
                "insufficient evidence: no evidence-backed score for "
                + ", ".join(missing)
                + " (abstained or missing)"
            ],
        )

    # learning is not gated: if it abstained, score over the other five (weights renormalised)
    scored = [d for d in DIMENSIONS if d in eff and eff[d].available]
    if "learning" not in scored:
        weights = renormalise(inp.weights, scored)
        reasons.append("learning abstained: weights renormalised over the other five dimensions")

    # 6. challenge already applied to eff; 7. weighted score
    score = weighted_score({d: eff[d].score for d in scored}, weights)  # type: ignore[misc]

    breaches = [d for d in GATED_DIMENSIONS if eff[d].score < cfg.floor - EPS]  # type: ignore[operator]
    weakest = _min_dim(eff, breaches) if breaches else _min_dim(eff, list(GATED_DIMENSIONS))
    w_score = eff[weakest].score if weakest else None

    # 8. confidence
    if conf < cfg.conf_min - EPS:
        return Outcome(
            INSUFFICIENT,
            score,
            conf,
            gates,
            detail,
            weakest,
            tuple(
                [f"insufficient evidence: confidence too low ({conf:.2f} < " f"{cfg.conf_min:.2f})"]
                + reasons
            ),
            weights,
            eff,
            tuple(changes),
        )

    # 9. thresholds
    why: list[str] = []
    if score >= cfg.t_go - EPS and not breaches:
        label = GO
        why.append(
            f"weighted score {score:.2f} ≥ T_go {cfg.t_go:g} and no first-five "
            f"dimension below floor {cfg.floor:g}"
        )
    elif score >= cfg.t_no - EPS:
        label = PIVOT
        if score >= cfg.t_go - EPS:
            why.append(
                f"weighted score {score:.2f} ≥ T_go {cfg.t_go:g} but {weakest} "
                f"{w_score:.2f} is below floor {cfg.floor:g}"
            )
        else:
            why.append(
                f"weighted score {score:.2f} is between T_no {cfg.t_no:g} and " f"T_go {cfg.t_go:g}"
            )
        why.append(f"weakest dimension: {weakest} ({w_score:.2f}) — fix it to pivot")
    else:
        label = NO_GO
        why.append(f"weighted score {score:.2f} < T_no {cfg.t_no:g}")
        why.append(f"weakest dimension: {weakest} ({w_score:.2f})")
    if breaches and label != PIVOT:
        why.append("below floor: " + ", ".join(f"{d} {eff[d].score:.2f}" for d in breaches))
    return Outcome(
        label,
        score,
        conf,
        gates,
        detail,
        weakest,
        tuple(why + reasons),
        weights,
        eff,
        tuple(changes),
    )
