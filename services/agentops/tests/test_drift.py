import math
from datetime import UTC, date, datetime, timedelta

import pytest
import respx
from httpx import Response
from src.drift import (
    compute_report,
    freshness,
    freshness_from_histogram,
    niche_coverage_delta,
    parse_coverage,
    psi,
    psi_band,
    render_markdown,
    split_windows,
)

NOW = datetime(2026, 12, 1, 12, 0, tzinfo=UTC)


def test_psi_identical_distributions_is_zero():
    counts = {"GO": 10, "PIVOT": 20, "NO-GO": 5, "INSUFFICIENT_EVIDENCE": 0}
    assert psi(counts, counts) == pytest.approx(0.0, abs=1e-12)
    # same proportions, different totals
    double = {k: 2 * v for k, v in counts.items()}
    assert psi(counts, double) == pytest.approx(0.0, abs=1e-12)


def test_psi_known_example():
    expected = {"GO": 25, "PIVOT": 25, "NO-GO": 25, "INSUFFICIENT_EVIDENCE": 25}
    actual = {"GO": 40, "PIVOT": 30, "NO-GO": 20, "INSUFFICIENT_EVIDENCE": 10}
    by_hand = (
        0.15 * math.log(1.6)
        + 0.05 * math.log(1.2)
        + (-0.05) * math.log(0.8)
        + (-0.15) * math.log(0.4)
    )
    assert psi(expected, actual) == pytest.approx(by_hand, abs=1e-12)
    assert psi(expected, actual) == pytest.approx(0.2282174, abs=1e-6)
    assert psi_band(psi(expected, actual)) == "moderate"


def test_psi_zero_bucket_is_smoothed_and_empty_is_none():
    v = psi({"GO": 10}, {"NO-GO": 10})
    assert v is not None and math.isfinite(v) and v > 1
    assert psi_band(v) == "significant"
    assert psi({}, {"GO": 3}) is None
    assert psi_band(None) == "insufficient_data"
    assert psi_band(0.01) == "stable"


def test_freshness():
    today = date(2026, 12, 1)
    fetched = ["2026-11-30", "2026-11-01", "2026-10-31", date(2026, 6, 1), "garbage"]
    # cutoff = 2026-11-01 (inclusive): 2 of 4 valid dates are fresh
    assert freshness(fetched, today) == 0.5
    assert freshness([], today) is None
    assert freshness_from_histogram({"2026-11-20": 3, "2026-01-01": 1}, today) == 0.75


def test_niche_coverage_delta():
    d = niche_coverage_delta({"edtech": 12, "fintech": 5}, {"edtech": 10, "health": 4})
    assert d["per_niche"]["edtech"] == {
        "previous": 10,
        "current": 12,
        "delta": 2,
        "pct_change": 0.2,
    }
    assert d["per_niche"]["fintech"]["pct_change"] is None
    assert d["new_niches"] == ["fintech"]
    assert d["lost_niches"] == ["health"]
    first = niche_coverage_delta({"edtech": 1}, None)
    assert first["has_previous"] is False and first["new_niches"] == []


def test_split_windows():
    events = [
        (NOW - timedelta(days=1), "GO"),
        (NOW - timedelta(days=6), "PIVOT"),
        (NOW - timedelta(days=8), "NO-GO"),
        (NOW - timedelta(days=30), "NO-GO"),
        (NOW - timedelta(days=40), "GO"),  # outside both windows
        (datetime(2026, 11, 30, 12, 0), "GO"),  # naive -> treated as UTC, recent
    ]
    recent, base = split_windows(events, NOW)
    assert recent == {"GO": 2, "PIVOT": 1, "NO-GO": 0, "INSUFFICIENT_EVIDENCE": 0}
    assert base == {"GO": 0, "PIVOT": 0, "NO-GO": 2, "INSUFFICIENT_EVIDENCE": 0}


@pytest.mark.parametrize(
    "cov",
    [
        {"niches": {"edtech": 3, "devtools": 2}, "total_cards": 5, "fetched_last_30d": 4},
        {
            "by_niche": [{"niche": "edtech", "cards": 3}, {"name": "devtools", "count": 2}],
            "cards": 5,
            "freshness": 0.8,
        },
        {
            "per_niche": {"edtech": {"cards": 3}, "devtools": {"cards": 2}},
            "fetched_at_histogram": {"2026-11-25": 4, "2026-01-01": 1},
        },
    ],
)
def test_parse_coverage_shapes(cov):
    out = parse_coverage(cov, NOW.date())
    assert out["niche_counts"] == {"edtech": 3, "devtools": 2}
    assert out["freshness"] == 0.8


def test_report_and_markdown():
    events = [(NOW - timedelta(days=1), "GO"), (NOW - timedelta(days=10), "NO-GO")]
    prev = {"computed_at": "2026-11-01T00:00:00+00:00", "niche_counts": {"edtech": 1}}
    rep = compute_report({"niches": {"edtech": 3}}, prev, events, NOW)
    assert rep["niche_coverage"]["per_niche"]["edtech"]["delta"] == 2
    assert rep["verdict_shift"]["psi"] is not None
    md = render_markdown(rep)
    assert "# Drift report" in md and "| edtech | 1 | 3 | +2 |" in md


def test_drift_compute_endpoint(client, make_record, verdict_json):
    rec = make_record(
        "run-d",
        1,
        agent="verdict",
        kind="decision",
        tool="final_verdict",
        output=verdict_json("GO"),
        ts=datetime.now(UTC).isoformat(),
    )
    client.post("/trace", json=rec.model_dump(mode="json"))
    assert client.get("/drift/latest").status_code == 404
    with respx.mock(assert_all_called=True) as mock:
        mock.get("http://kb:8000/stats/coverage").mock(
            return_value=Response(
                200, json={"niches": {"edtech": 7}, "total_cards": 7, "fetched_last_30d": 7}
            )
        )
        r = client.post("/drift/compute")
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["freshness"]["share_fetched_30d"] == 1.0
    assert body["verdict_shift"]["recent"]["GO"] == 1
    assert body["verdict_shift"]["band"] == "insufficient_data"  # no baseline yet
    latest = client.get("/drift/latest").json()
    assert latest["niche_counts"] == {"edtech": 7}
    assert "Drift report" in latest["markdown"]


def test_drift_compute_kb_down_is_502(client):
    with respx.mock() as mock:
        mock.get("http://kb:8000/stats/coverage").mock(return_value=Response(500))
        r = client.post("/drift/compute")
    assert r.status_code == 502
