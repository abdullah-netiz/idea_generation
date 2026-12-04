"""The Part A rubrics use exactly the feature names this service computes."""

import pytest
import yaml
from common.settings import find_dir
from src.features import FEATURE_NAMES

RUBRICS = ("demand_pain", "competition", "differentiation")


def load(name: str) -> dict:
    path = find_dir("rubrics", marker="demand_pain.yaml") / f"{name}.yaml"
    with path.open(encoding="utf-8") as f:
        return yaml.safe_load(f)


def feature_score(mapping: dict, features: dict[str, float]) -> float:
    """Reference implementation of the rubric feature_mapping (see rubrics/README.md)."""
    total = weights = 0.0
    for name, rule in mapping["rules"].items():
        sub = rule["else"]
        if name in features:
            for value, score in rule["thresholds"]:
                ok = features[name] >= value if rule["op"] == ">=" else features[name] <= value
                if ok:
                    sub = score
                    break
        total += rule["weight"] * sub
        weights += rule["weight"]
    return round(total / weights, mapping.get("round", 2))


@pytest.mark.parametrize("name", RUBRICS)
def test_rubric_format(name):
    r = load(name)
    assert r["dimension"] == name
    assert r["version"] == 1
    assert r["alpha"] == 0.6
    assert set(r["anchors"]) == {0, 1, 2, 3, 4, 5}
    assert {e["level"] for e in r["examples"]} >= {0, 1, 2, 3, 4, 5}
    assert set(r["features"]) <= set(FEATURE_NAMES)
    assert set(r["feature_mapping"]["rules"]) == set(r["features"])
    for rule in r["feature_mapping"]["rules"].values():
        assert rule["op"] in (">=", "<=")
        assert all(0 <= s <= 5 for _, s in rule["thresholds"]) and 0 <= rule["else"] <= 5
    assert {"score", "confidence", "evidence_ids", "reason", "abstained"} <= set(
        r["output_schema"]["properties"]
    )


def test_version_file():
    assert (find_dir("rubrics", marker="demand_pain.yaml") / "VERSION").read_text().strip() == "r1"


def test_competition_is_inverted():
    m = load("competition")["feature_mapping"]
    crowded = {
        "n_direct_competitors": 12,
        "n_funded_competitors": 5,
        "max_competitor_funding_usd": 1e8,
        "niche_saturation": 1.0,
        "max_similarity_to_existing": 0.95,
    }
    empty = {
        "n_direct_competitors": 0,
        "n_funded_competitors": 0,
        "max_competitor_funding_usd": 0,
        "niche_saturation": 0.0,
        "max_similarity_to_existing": 0.4,
    }
    assert feature_score(m, crowded) <= 0.5
    assert feature_score(m, empty) == 5.0


def test_demand_mapping_monotone():
    m = load("demand_pain")["feature_mapping"]
    weak = {
        "complaint_count": 0,
        "unmet_feature_mentions": 0,
        "n_sources": 1,
        "n_platforms": 1,
        "trend_growth": -0.5,
    }
    strong = {
        "complaint_count": 25,
        "unmet_feature_mentions": 9,
        "n_sources": 12,
        "n_platforms": 4,
        "trend_growth": 0.4,
    }
    assert feature_score(m, weak) < 1.0
    assert feature_score(m, strong) == 5.0
