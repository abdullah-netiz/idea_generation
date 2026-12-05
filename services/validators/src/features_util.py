"""Rubric loading, deterministic feature mapping, and student-specific feature builders."""

from __future__ import annotations

import re
from typing import Any

import yaml
from common.settings import find_dir
from contracts import StudentProfile

# Component effort ranges (min_h, max_h) summed deterministically in code
COMPONENT_HOURS: tuple[tuple[re.Pattern[str], int], ...] = (
    (re.compile(r"\b(auth|oauth|login|rbac)\b", re.I), 10),
    (re.compile(r"\b(api|backend|fastapi|django|express|node)\b", re.I), 18),
    (re.compile(r"\b(ui|frontend|react|dashboard|extension|mobile|app)\b", re.I), 22),
    (re.compile(r"\b(database|postgres|sql|pgvector|redis|sync)\b", re.I), 14),
    (re.compile(r"\b(scrape|scraper|crawler|ingest|pipeline|etl)\b", re.I), 16),
    (re.compile(r"\b(llm|ai|ml|rag|ocr|embedding|nlp|model)\b", re.I), 22),
    (re.compile(r"\b(video|webrtc|3d|pose|realtime|streaming|cuda|kernel)\b", re.I), 45),
    (re.compile(r"\b(hardware|drone|firmware|iot|embedded|os|erp|swift)\b", re.I), 80),
)


def load_rubric(dimension: str) -> dict[str, Any]:
    rdir = find_dir("rubrics", marker="demand_pain.yaml")
    return yaml.safe_load((rdir / f"{dimension}.yaml").read_text(encoding="utf-8"))


def compute_feature_score(rubric: dict[str, Any], features: dict[str, float]) -> float:
    mapping = rubric.get("feature_mapping") or {}
    rules = mapping.get("rules") or {}
    total = 0.0
    weights = 0.0
    for name, rule in rules.items():
        sub = float(rule.get("else", 0))
        if name in features:
            val = float(features[name])
            op = rule.get("op", ">=")
            for thresh, sc in rule.get("thresholds", []):
                ok = val >= float(thresh) if op == ">=" else val <= float(thresh)
                if ok:
                    sub = float(sc)
                    break
        w = float(rule.get("weight", 1.0))
        total += w * sub
        weights += w
    if weights == 0:
        return 0.0
    return round(total / weights, int(mapping.get("round", 2)))


def estimate_effort_hours(idea: str) -> int:
    hours = 24  # base MVP setup + testing
    for pat, h in COMPONENT_HOURS:
        if pat.search(idea):
            hours += h
    return hours


def compute_student_features(idea: str, profile: StudentProfile) -> dict[str, float]:
    est_h = estimate_effort_hours(idea)
    avail_h = max(1, profile.hours_per_week * profile.weeks_available * profile.team_size)
    hours_ratio = round(avail_h / est_h, 3)

    idea_low = idea.lower()
    skills = [s.lower() for s in profile.skills]
    matched_skills = sum(1 for s in skills if s in idea_low)
    skill_overlap = round(
        min(1.0, (matched_skills + 1) / max(2, len(skills) + 1)) if skills else 0.3, 2
    )

    needs_gpu = bool(re.search(r"\b(cuda|train|foundation model|3d|tensorrt)\b", idea_low))
    if needs_gpu and profile.compute == "laptop":
        compute_fit = 0.2
    elif needs_gpu and profile.compute == "free_gpu":
        compute_fit = 0.7
    else:
        compute_fit = 1.0

    interests = [i.lower() for i in profile.interests]
    int_match = sum(1 for it in interests if it in idea_low)
    skill_interest_overlap = round(min(1.0, 0.4 + 0.3 * int_match + 0.2 * matched_skills), 2)
    stack_novelty = round(0.8 if len(idea_low) > 60 else 0.5, 2)
    cv_signal = round(min(1.0, 0.5 + 0.15 * est_h / 40.0), 2)

    return {
        "estimated_hours": float(est_h),
        "available_hours": float(avail_h),
        "hours_ratio": hours_ratio,
        "skill_overlap": skill_overlap,
        "compute_fit": compute_fit,
        "skill_interest_overlap": skill_interest_overlap,
        "stack_novelty": stack_novelty,
        "cv_signal": cv_signal,
    }


def compute_risk_features(idea: str) -> tuple[dict[str, float], str | None]:
    low = idea.lower()
    tos_flag = 1.0 if re.search(r"\b(bypass|scrape private|spoof|cheat|proctored)\b", low) else 0.0
    reg_flag = (
        1.0
        if re.search(
            r"\b(diagnos|prescription|dosage|clinical|tax evasion|kyc|aml|bank clearing)\b", low
        )
        else 0.0
    )
    priv_flag = (
        1.0
        if re.search(r"\b(surveillance|without opt-in|facial|patient|medical record)\b", low)
        else 0.5
        if re.search(r"\b(email|student|user account|health|sleep)\b", low)
        else 0.0
    )
    plat_flag = (
        1.0
        if re.search(r"\b(linkedin|doordash|uber|instagram|slack|gmail|chrome extension)\b", low)
        else 0.0
    )

    blocker: str | None = None
    if tos_flag >= 1.0:
        blocker = "ToS / unauthorized scraping or policy violation"
    elif reg_flag >= 1.0:
        blocker = "Regulated medical/financial advice or compliance blocker"

    return (
        {
            "privacy_flag": priv_flag,
            "regulated_domain_flag": reg_flag,
            "tos_scraping_flag": tos_flag,
            "single_platform_dependency": plat_flag,
        },
        blocker,
    )
