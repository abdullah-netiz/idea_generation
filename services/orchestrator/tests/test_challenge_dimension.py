"""U8: an accepted objection applies to the challenged dimension, not always to competition."""

from src.main import resolve_challenge_dimension

SCORES = [
    {"dimension": "demand_pain", "reason": "Evidence shows isolated mentions of overdue invoices."},
    {"dimension": "competition", "reason": "Direct competitor to funded products like Alder."},
]


def test_explicit_dimension_wins() -> None:
    assert resolve_challenge_dimension("anything", "risk", SCORES) == "risk"


def test_claim_matched_to_reason() -> None:
    claim = "Evidence shows isolated   mentions of overdue invoices."
    assert resolve_challenge_dimension(claim, None, SCORES) == "demand_pain"


def test_unknown_dimension_and_unmatched_claim() -> None:
    assert resolve_challenge_dimension("no such claim here", "bogus", SCORES) is None
