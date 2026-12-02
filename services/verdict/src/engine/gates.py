"""The four hard gates, checked in this order: evidence, feasibility, risk, duplicate."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass

from .config import EPS, EngineConfig
from .inputs import Dim


@dataclass(frozen=True)
class GateCheck:
    name: str
    passed: bool
    message: str
    # True when the gate could not be evaluated for lack of evidence -> INSUFFICIENT_EVIDENCE
    insufficient: bool = False
    missing: tuple[str, ...] = ()


def evidence_gate(n_sources: int, n_platforms: int, cfg: EngineConfig) -> GateCheck:
    missing: list[str] = []
    if n_sources < cfg.min_sources:
        k = cfg.min_sources - n_sources
        missing.append(
            f"need ≥{cfg.min_sources} independent sources, have {n_sources} "
            f"({k} more source{'s' if k != 1 else ''} needed)"
        )
    if n_platforms < cfg.min_platforms:
        k = cfg.min_platforms - n_platforms
        missing.append(
            f"need ≥{cfg.min_platforms} platforms, have {n_platforms} "
            f"({k} more platform{'s' if k != 1 else ''} needed)"
        )
    if missing:
        return GateCheck("evidence", False, "; ".join(missing), insufficient=True,
                         missing=tuple(missing))
    return GateCheck("evidence", True, f"{n_sources} sources on {n_platforms} platforms")


def feasibility_gate(dims: Mapping[str, Dim], available_hours: int) -> GateCheck:
    feas = dims.get("feasibility")
    hours = feas.estimated_hours if feas is not None else None
    if hours is None:
        msg = "feasibility: no estimated_hours (missing feasibility evidence)"
        return GateCheck("feasibility", False, msg, insufficient=True, missing=(msg,))
    text = f"needs {hours} h, has {available_hours} h"
    return GateCheck("feasibility", hours <= available_hours, text)


def risk_gate(dims: Mapping[str, Dim]) -> GateCheck:
    risk = dims.get("risk")
    blocker = risk.risk_blocker if risk is not None else None
    if blocker:
        return GateCheck("risk", False, f"risk blocker: {blocker}")
    return GateCheck("risk", True, "no risk blocker")


def duplicate_gate(dims: Mapping[str, Dim], cfg: EngineConfig) -> GateCheck:
    comp = dims.get("competition")
    dup = comp.duplicate_of if comp is not None else None
    if not dup:
        return GateCheck("duplicate", True, "no near-duplicate product")
    diff = dims.get("differentiation")
    s = diff.score if diff is not None and diff.available else None
    need = cfg.duplicate_min_differentiation
    if s is not None and s >= need - EPS:
        return GateCheck("duplicate", True,
                         f"near-duplicate of {dup}, but differentiation {s:.2f} ≥ {need:.1f}")
    shown = "n/a" if s is None else f"{s:.2f}"
    return GateCheck("duplicate", False,
                     f"near-duplicate of existing product {dup} "
                     f"(differentiation {shown} < {need:.1f})")
