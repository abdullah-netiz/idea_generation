import pytest
from src.metrics import (
    LABELS,
    accuracy,
    compare,
    confusion_matrix,
    false_go,
    markdown_matrix,
    per_class,
)

PAIRS = [
    ("GO", "GO"),
    ("GO", "PIVOT"),
    ("NO-GO", "NO-GO"),
    ("NO-GO", "GO"),  # false GO
    ("PIVOT", "PIVOT"),
    ("INSUFFICIENT_EVIDENCE", "INSUFFICIENT_EVIDENCE"),
    ("INSUFFICIENT_EVIDENCE", "NO-GO"),
    ("GO", "MAYBE"),  # unknown label: ignored
]


def test_confusion_matrix_and_accuracy():
    m = confusion_matrix(PAIRS)
    assert set(m) == set(LABELS) and all(set(r) == set(LABELS) for r in m.values())
    assert m["NO-GO"]["GO"] == 1
    assert m["GO"]["GO"] == 1
    assert sum(sum(r.values()) for r in m.values()) == 7
    assert accuracy(m) == pytest.approx(4 / 7)
    assert accuracy(confusion_matrix([])) is None


def test_per_class():
    pc = per_class(confusion_matrix(PAIRS))
    # system said GO twice (one correct); human GO twice (one recovered)
    assert pc["GO"]["precision"] == pytest.approx(0.5)
    assert pc["GO"]["recall"] == pytest.approx(0.5)
    assert pc["GO"]["f1"] == pytest.approx(0.5)
    assert pc["PIVOT"]["precision"] == pytest.approx(0.5)
    assert pc["PIVOT"]["recall"] == pytest.approx(1.0)
    assert pc["INSUFFICIENT_EVIDENCE"]["support"] == 2
    empty = per_class(confusion_matrix([("GO", "GO")]))
    assert empty["NO-GO"]["precision"] is None and empty["NO-GO"]["recall"] is None


def test_false_go():
    fg = false_go(PAIRS)
    assert fg["count"] == 1
    assert fg["human_nogo"] == 2
    assert fg["rate"] == pytest.approx(0.5)
    assert fg["rate_overall"] == pytest.approx(1 / 7)
    assert false_go([("GO", "GO")])["rate"] is None


def test_markdown_matrix():
    md = markdown_matrix(confusion_matrix(PAIRS))
    assert md.splitlines()[0].startswith("| human \\ system | GO | PIVOT")
    assert "| **NO-GO** | 1 | 0 | 1 | 0 | 2 |" in md


def test_compare_gate():
    base = {"accuracy": 0.70, "false_go_rate": 0.10}
    assert compare({"accuracy": 0.66, "false_go_rate": 0.10}, base)[0] is True
    assert compare({"accuracy": 0.64, "false_go_rate": 0.10}, base)[0] is False
    assert compare({"accuracy": 0.80, "false_go_rate": 0.20}, base)[0] is False
    assert compare({"accuracy": 0.80, "false_go_rate": None}, base)[0] is True
    assert compare({"accuracy": None, "false_go_rate": 0.0}, base)[0] is False


def _score(model="scorer-lora@v1", reason="ok", abstained=False):
    return {"model": model, "reason": reason, "abstained": abstained}


FAILED = _score("abstained", "Scorer unavailable or timed out (TimeoutError).", True)


def test_scorer_failures_counts_only_service_failures():
    from src.metrics import is_scorer_failure, scorer_failures

    model_abstain = _score(reason="no evidence", abstained=True)
    assert is_scorer_failure(FAILED)
    assert not is_scorer_failure(model_abstain)
    rows = [
        {"id": "L1", "scores": [FAILED, FAILED, _score()]},
        {"id": "L2", "scores": [model_abstain, _score(), _score()]},
    ]
    r = scorer_failures(rows)
    assert (r["failed"], r["total"], r["ideas_affected"]) == (2, 6, 1)
    assert r["share"] == pytest.approx(0.3333, abs=1e-4)
    assert r["ok"] is False
    assert scorer_failures([{"id": "L3", "scores": [_score()] * 10}])["ok"] is True
    assert scorer_failures([])["ok"] is True


def test_compare_fails_when_run_is_mostly_scorer_failures():
    from src.metrics import compare

    bad = {"accuracy": 0.9, "false_go_rate": 0.0, "items": [{"id": "L1", "scores": [FAILED] * 6}]}
    good = {
        "accuracy": 0.9,
        "false_go_rate": 0.0,
        "items": [{"id": "L1", "scores": [_score()] * 6}],
    }
    ok, msgs = compare(bad, good)
    assert not ok and any("scorer failures" in m and m.startswith("FAIL") for m in msgs)
    ok, msgs = compare(good, bad)
    assert ok and any(m.startswith("WARN baseline") for m in msgs)
