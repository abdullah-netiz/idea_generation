from datetime import UTC, date, datetime

import pytest
from contracts import (
    DimensionScore,
    EvidenceItem,
    IdeaCard,
    StudentProfile,
    TraceRecord,
    Verdict,
)
from contracts.export import export
from pydantic import ValidationError

GUIDE_CARD = {
    "id": "card_8f21",
    "name": "ExampleApp",
    "summary": "One line on what it does",
    "problem": "...",
    "customer": "...",
    "niche_tags": ["devtools"],
    "stage": "launched",
    "funding_usd": 1500000,
    "source": "hackernews",
    "url": "https://example.com/app",
    "published_at": "2026-03-02",
    "fetched_at": "2026-11-10",
    "text": "Cleaned text used for embeddings",
}

GUIDE_SCORE = {
    "dimension": "demand_pain",
    "score": 3.5,
    "confidence": 0.7,
    "evidence_ids": ["card_8f21#c2", "card_77a1#c0"],
    "features": {"n_sources": 4, "trend_growth": 0.31},
    "reason": "Short explanation that cites the ids above",
    "rubric_version": "demand_pain@v3",
    "model": "scorer-lora@v2",
}


def test_card_parses_guide_example():
    card = IdeaCard.model_validate(GUIDE_CARD)
    assert card.published_at == date(2026, 3, 2)


def test_extra_field_rejected():
    with pytest.raises(ValidationError):
        IdeaCard.model_validate({**GUIDE_CARD, "unexpected": 1})


def test_profile_available_hours():
    p = StudentProfile(user_id="u_12", hours_per_week=10, weeks_available=12, team_size=2)
    assert p.available_hours == 240


def test_score_parses_guide_example():
    assert DimensionScore.model_validate(GUIDE_SCORE).score == 3.5


def test_score_without_evidence_rejected():
    with pytest.raises(ValidationError):
        DimensionScore.model_validate({**GUIDE_SCORE, "evidence_ids": []})


def test_abstained_score_allowed_without_evidence():
    s = DimensionScore.model_validate(
        {**GUIDE_SCORE, "score": None, "evidence_ids": [], "abstained": True}
    )
    assert s.abstained


def test_abstained_with_score_rejected():
    with pytest.raises(ValidationError):
        DimensionScore.model_validate({**GUIDE_SCORE, "abstained": True})


def test_score_out_of_range_rejected():
    with pytest.raises(ValidationError):
        DimensionScore.model_validate({**GUIDE_SCORE, "score": 5.5})


def test_evidence_item():
    e = EvidenceItem(
        evidence_id="card_8f21#c2",
        card_id="card_8f21",
        quote="Export is slow",
        source="hackernews",
        url="https://example.com",
        retrieved_at=datetime.now(UTC),
    )
    assert e.card_id == "card_8f21"


def test_trace_truncates_long_io():
    t = TraceRecord(
        run_id="r",
        step_id=1,
        agent="a",
        kind="tool_call",
        input="x" * 10000,
        ts=datetime.now(UTC),
    )
    assert len(t.input) <= 4096


def test_verdict_guide_example():
    v = Verdict.model_validate(
        {
            "idea_id": "idea_5",
            "version": 2,
            "run_id": "run_90",
            "verdict": "GO",
            "stability": "BORDERLINE",
            "score": 70.5,
            "confidence": 0.74,
            "gates": {
                "evidence": "pass",
                "feasibility": "pass",
                "risk": "pass",
                "duplicate": "pass",
            },
            "weights": {
                "demand_pain": 15,
                "competition": 15,
                "differentiation": 15,
                "feasibility": 25,
                "risk": 10,
                "learning": 20,
            },
            "thresholds": {"T_go": 70, "T_no": 50, "floor": 1.5},
            "scores": [GUIDE_SCORE],
            "weakest_dimension": "competition",
            "sensitivity": {"runs": 14, "flipped": 3},
            "versions": {"engine": "m11@v1"},
            "n_sources": 4,
            "n_platforms": 2,
        }
    )
    assert v.verdict == "GO"


def test_export_writes_schemas(tmp_path):
    paths = export(tmp_path)
    names = {p.name for p in paths}
    assert "Verdict.json" in names and "IdeaCard.json" in names


def test_verdict_accepts_cache_hit_flag():
    """M3 marks verdicts served from its cache; the strict contract must accept the flag."""
    from contracts import Verdict

    fields = Verdict.model_fields
    assert "cache_hit" in fields and fields["cache_hit"].default is False
