import os

# Unit tests never post traces over the network.
os.environ.setdefault("TRACE_SINK", "stdout")

from collections.abc import Callable  # noqa: E402
from typing import Any  # noqa: E402

import pytest  # noqa: E402
from common.config import load_config  # noqa: E402
from contracts import (  # noqa: E402
    DIMENSIONS,
    DimensionScore,
    Objection,
    StudentProfile,
    VerdictRequest,
)
from src.engine.config import EngineConfig  # noqa: E402

# Project §5.4 worked example (goal "portfolio": weights 15/15/15/25/10/20).
WORKED = {
    "demand_pain": 3.5,
    "competition": 2.0,
    "differentiation": 3.0,
    "feasibility": 4.0,
    "risk": 3.5,
    "learning": 4.5,
}

# Frozen Project §5.3/§5.4 specification ruleset for worked-example / gate unit tests.
# Kept separate from config/verdict.yaml so threshold/weight tuning (e.g. chore/tune-tgo-*)
# does not break mathematical regression checks while live_cfg still validates the YAML file.
SPEC_VERDICT_DICT: dict[str, Any] = {
    "engine_version": "m11@v1",
    "weights_version": "w1",
    "presets": {
        "startup": {
            "demand_pain": 25,
            "competition": 20,
            "differentiation": 20,
            "feasibility": 15,
            "risk": 15,
            "learning": 5,
        },
        "portfolio": {
            "demand_pain": 15,
            "competition": 15,
            "differentiation": 15,
            "feasibility": 25,
            "risk": 10,
            "learning": 20,
        },
        "course_project": {
            "demand_pain": 10,
            "competition": 10,
            "differentiation": 15,
            "feasibility": 35,
            "risk": 10,
            "learning": 20,
        },
    },
    "thresholds": {"T_go": 70, "T_no": 50, "floor": 1.5},
    "confidence": {"min": 0.5, "w_mean_conf": 0.7, "w_sources": 0.3, "sources_saturation": 5},
    "gates": {"min_sources": 3, "min_platforms": 2, "duplicate_min_differentiation": 3.0},
    "challenge": {"penalty_per_objection": 0.5, "max_penalty": 1.0, "confidence_penalty": 0.1},
    "sensitivity": {"weight_shift": 0.20, "score_shift": 1.0},
    "whatif": {
        "step": 0.5,
        "max_suggestions": 3,
        "scope_reductions": [0.9, 0.8, 0.7, 0.6, 0.5],
    },
}


def build_request(
    scores: dict[str, float | None] | None = None,
    *,
    confidence: float | dict[str, float] = 0.8,
    goal: str = "portfolio",
    hours_per_week: int = 10,
    weeks_available: int = 24,  # 10 h x 24 weeks x 1 person = 240 h available
    team_size: int = 1,
    estimated_hours: int | None = 100,
    risk_blocker: str | None = None,
    duplicate_of: str | None = None,
    n_sources: int = 5,
    n_platforms: int = 2,
    objections: list[tuple[str, int]] | None = None,
    weights_override: dict[str, float] | None = None,
    omit: tuple[str, ...] = (),
) -> VerdictRequest:
    """A valid VerdictRequest; scores=None entries mean "abstained"."""
    scores = dict(WORKED if scores is None else scores)
    out: list[DimensionScore] = []
    for i, d in enumerate(DIMENSIONS):
        if d in omit or d not in scores:
            continue
        s = scores[d]
        conf = confidence[d] if isinstance(confidence, dict) else confidence
        out.append(
            DimensionScore(
                dimension=d,  # type: ignore[arg-type]
                score=s,
                confidence=conf,
                evidence_ids=[] if s is None else [f"card_0000000{i}#c0"],
                rubric_version=f"{d}@v1",
                model="rules",
                abstained=s is None,
                estimated_hours=estimated_hours if d == "feasibility" else None,
                risk_blocker=risk_blocker if d == "risk" else None,
                duplicate_of=duplicate_of if d == "competition" else None,
            )
        )
    objs = [
        Objection(dimension=dim, claim=f"objection {k} on {dim}", evidence_ids=[f"card_x#c{k}"])
        for dim, n in (objections or [])
        for k in range(n)
    ]
    return VerdictRequest(
        idea_id="idea_1",
        version=1,
        run_id="run_test",
        profile=StudentProfile(
            user_id="u1",
            hours_per_week=hours_per_week,
            weeks_available=weeks_available,
            team_size=team_size,
            goal=goal,  # type: ignore[arg-type]
        ),
        scores=out,
        n_sources=n_sources,
        n_platforms=n_platforms,
        accepted_objections=objs,
        weights_override=weights_override,
    )


@pytest.fixture(scope="session")
def cfg() -> EngineConfig:
    return EngineConfig.from_dict(SPEC_VERDICT_DICT)


@pytest.fixture(scope="session")
def live_cfg() -> EngineConfig:
    return EngineConfig.from_dict(load_config("verdict"))


@pytest.fixture(scope="session")
def make_req() -> Callable[..., VerdictRequest]:
    return build_request


@pytest.fixture(scope="session")
def worked() -> dict[str, Any]:
    return dict(WORKED)
