"""What-if search: the smallest single change that turns the verdict into GO.

Candidates:
- evidence gate failed: the missing sources/platforms (a prerequisite; nothing else helps first);
- each of the six dimensions raised in steps of `step` up to 5 (smallest raise giving STABLE GO,
  else smallest raise giving GO);
- feasibility gate failed: scope reductions of estimated_hours, or more hours per week;
- risk gate failed: resolving the named blocker.
Ranking: stable GO first, then GO, then the rest; within a group by relative size of change
(score raise / 5, fraction of scope cut, relative hours increase).
"""

from __future__ import annotations

import math
from dataclasses import dataclass, replace

from contracts import DIMENSIONS

from .config import EPS, EngineConfig
from .core import DIM_INDEX, GO, Outcome, evaluate
from .inputs import Inputs
from .sensitivity import _num, run_sensitivity

MAX_HOURS_PER_WEEK = 80  # StudentProfile.hours_per_week upper bound


@dataclass(frozen=True)
class Suggestion:
    change: str
    dimension: str | None
    delta: float | None
    new_score: float | None  # rounded weighted score of the changed request
    new_verdict: str
    stable: bool
    size: float  # relative size of the change, for ranking

    def rank(self) -> tuple:
        if self.new_verdict == GO and self.stable:
            group = 0
        elif self.new_verdict == GO:
            group = 1
        else:
            group = 2
        return (group, round(self.size, 9), DIM_INDEX.get(self.dimension or "", 99), self.change)


def _outcome(inp: Inputs, cfg: EngineConfig) -> tuple[Outcome, bool]:
    o = evaluate(inp, cfg)
    stable = o.label == GO and run_sensitivity(inp, cfg, base=o).flipped == 0
    return o, stable


def _score(o: Outcome) -> float | None:
    return None if o.score is None else round(o.score, 2)


def raise_targets(current: float, step: float) -> list[float]:
    out: list[float] = []
    k = 1
    while True:
        t = round(current + k * step, 6)
        if t >= 5.0 - EPS:
            break
        out.append(t)
        k += 1
    if current < 5.0 - EPS:
        out.append(5.0)
    return out


def _best(cands: list[Suggestion]) -> Suggestion | None:
    """First stable GO, else first GO, else first candidate (candidates in size order)."""
    for want_stable in (True, False):
        for c in cands:
            if c.new_verdict == GO and (c.stable or not want_stable):
                return c
    return cands[0] if cands else None


def _evidence(inp: Inputs, cfg: EngineConfig) -> Suggestion:
    parts: list[str] = []
    if inp.n_sources < cfg.min_sources:
        k = cfg.min_sources - inp.n_sources
        parts.append(
            f"{k} more independent source{'s' if k != 1 else ''} " f"(≥{cfg.min_sources} total)"
        )
    if inp.n_platforms < cfg.min_platforms:
        k = cfg.min_platforms - inp.n_platforms
        parts.append(
            f"evidence from {k} more platform{'s' if k != 1 else ''} "
            f"(≥{cfg.min_platforms} total)"
        )
    v = replace(
        inp,
        n_sources=max(inp.n_sources, cfg.min_sources),
        n_platforms=max(inp.n_platforms, cfg.min_platforms),
    )
    o, st = _outcome(v, cfg)
    return Suggestion("collect " + " and ".join(parts), None, None, _score(o), o.label, st, 0.0)


def _raise_dimension(inp: Inputs, cfg: EngineConfig, dim: str) -> Suggestion | None:
    d = inp.dims.get(dim)
    if d is None or not d.available or d.score is None:
        return None
    first_go: Suggestion | None = None
    for t in raise_targets(d.score, cfg.whatif_step):
        o = evaluate(inp.with_dim(replace(d, score=t)), cfg)
        if o.label != GO:
            continue
        stable = run_sensitivity(inp.with_dim(replace(d, score=t)), cfg, base=o).flipped == 0
        delta = round(t - d.score, 6)
        s = Suggestion(
            f"raise {dim} {_num(d.score)}→{_num(t)}", dim, delta, _score(o), GO, stable, delta / 5.0
        )
        if stable:
            return s
        if first_go is None:
            first_go = s
    return first_go


def _feasibility_fixes(inp: Inputs, cfg: EngineConfig) -> list[Suggestion]:
    feas = inp.dims.get("feasibility")
    if feas is None or feas.estimated_hours is None:
        return []
    hours = feas.estimated_hours
    out: list[Suggestion] = []
    cands: list[Suggestion] = []
    for f in cfg.scope_reductions:  # largest fraction (= smallest cut) first
        new_h = int(math.floor(hours * f))
        v = inp.with_dim(replace(feas, estimated_hours=new_h))
        o, st = _outcome(v, cfg)
        if o.gates.get("feasibility") != "pass":
            continue
        cut = round((1 - f) * 100)
        cands.append(
            Suggestion(
                f"reduce scope by {cut}%: estimated_hours {hours}→{new_h} "
                f"(available {inp.available_hours} h)",
                "feasibility",
                float(new_h - hours),
                _score(o),
                o.label,
                st,
                1 - f,
            )
        )
    best = _best(cands)
    if best is not None:
        out.append(best)

    per_hour = inp.weeks_available * inp.team_size
    needed = math.ceil(hours / per_hour)
    if inp.hours_per_week < needed <= MAX_HOURS_PER_WEEK:
        v = replace(inp, hours_per_week=needed)
        o, st = _outcome(v, cfg)
        out.append(
            Suggestion(
                f"increase hours_per_week {inp.hours_per_week}→{needed} "
                f"(available {inp.available_hours}→{v.available_hours} h, needs {hours} h)",
                None,
                float(needed - inp.hours_per_week),
                _score(o),
                o.label,
                st,
                (needed - inp.hours_per_week) / inp.hours_per_week,
            )
        )
    return out


def _risk_fix(inp: Inputs, cfg: EngineConfig) -> Suggestion | None:
    risk = inp.dims.get("risk")
    if risk is None or not risk.risk_blocker:
        return None
    o, st = _outcome(inp.with_dim(replace(risk, risk_blocker=None)), cfg)
    return Suggestion(
        f"resolve risk blocker: {risk.risk_blocker}", "risk", None, _score(o), o.label, st, 1.0
    )


def search(inp: Inputs, cfg: EngineConfig, base: Outcome | None = None) -> list[Suggestion]:
    """All suggestions, best first (callers truncate to cfg.max_suggestions)."""
    base = base or evaluate(inp, cfg)
    if base.gates.get("evidence") == "fail":
        return [_evidence(inp, cfg)]
    out: list[Suggestion] = []
    if base.gates.get("feasibility") == "fail":
        out.extend(_feasibility_fixes(inp, cfg))
    if base.gates.get("risk") == "fail":
        r = _risk_fix(inp, cfg)
        if r is not None:
            out.append(r)
    for dim in DIMENSIONS:
        s = _raise_dimension(inp, cfg, dim)
        if s is not None:
            out.append(s)
    return sorted(out, key=Suggestion.rank)
