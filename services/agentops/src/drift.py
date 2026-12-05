"""Drift checks after ingestion (pure functions + report save/load).

1. Freshness: share of KB cards fetched within the last 30 days.
2. Niche coverage delta: per-niche card counts now vs the previous drift snapshot.
3. Verdict distribution shift: Population Stability Index over the four verdict labels,
   last 7 days of final verdicts vs a baseline window (the 28 days before that).

       PSI = sum_i (a_i - e_i) * ln(a_i / e_i),  proportions floored at EPSILON (smoothing)

   Bands: < 0.10 stable, < 0.25 moderate shift, >= 0.25 significant shift.

Verdicts come from trace records following the final-verdict convention in aggregate.py
(kind "decision", tool "final_verdict", agent "verdict", output JSON with "verdict").
"""

import json
import math
from collections.abc import Iterable, Mapping
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from typing import Any

VERDICT_LABELS: tuple[str, ...] = ("GO", "PIVOT", "NO-GO", "INSUFFICIENT_EVIDENCE")
EPSILON = 1e-4
FRESH_WINDOW_DAYS = 30
RECENT_DAYS = 7
BASELINE_DAYS = 28


# ---------------- freshness ----------------
def to_date(v: Any) -> date | None:
    if isinstance(v, datetime):
        return v.date()
    if isinstance(v, date):
        return v
    if isinstance(v, str) and len(v) >= 10:
        try:
            return date.fromisoformat(v[:10])
        except ValueError:
            return None
    return None


def freshness(
    fetched: Iterable[Any], today: date, window_days: int = FRESH_WINDOW_DAYS
) -> float | None:
    """Share of cards whose fetched_at is within `window_days` of `today`. None if no dates."""
    dates = [d for d in (to_date(v) for v in fetched) if d is not None]
    if not dates:
        return None
    cutoff = today - timedelta(days=window_days)
    return round(sum(1 for d in dates if d >= cutoff) / len(dates), 4)


def freshness_from_histogram(
    hist: Mapping[str, int], today: date, window_days: int = FRESH_WINDOW_DAYS
) -> float | None:
    """Same as freshness() for a {"YYYY-MM-DD": n_cards} histogram."""
    total = fresh = 0
    cutoff = today - timedelta(days=window_days)
    for k, n in hist.items():
        d = to_date(k)
        if d is None:
            continue
        total += int(n)
        if d >= cutoff:
            fresh += int(n)
    return round(fresh / total, 4) if total else None


# ---------------- niche coverage ----------------
def niche_coverage_delta(
    current: Mapping[str, int], previous: Mapping[str, int] | None
) -> dict[str, Any]:
    prev = previous or {}
    per: dict[str, dict[str, Any]] = {}
    for n in sorted(set(current) | set(prev)):
        c, p = int(current.get(n, 0)), int(prev.get(n, 0))
        per[n] = {
            "previous": p,
            "current": c,
            "delta": c - p,
            "pct_change": round((c - p) / p, 4) if p else None,
        }
    return {
        "has_previous": previous is not None,
        "per_niche": per,
        "new_niches": [n for n in per if previous is not None and n not in prev],
        "lost_niches": [n for n, v in per.items() if v["previous"] > 0 and v["current"] == 0],
        "total_previous": sum(int(v) for v in prev.values()),
        "total_current": sum(int(v) for v in current.values()),
    }


# ---------------- verdict distribution (PSI) ----------------
def verdict_counts(labels: Iterable[str]) -> dict[str, int]:
    counts = dict.fromkeys(VERDICT_LABELS, 0)
    for label in labels:
        if label in counts:
            counts[label] += 1
    return counts


def proportions(counts: Mapping[str, int], eps: float = EPSILON) -> list[float] | None:
    total = sum(int(counts.get(label, 0)) for label in VERDICT_LABELS)
    if total <= 0:
        return None
    return [max(int(counts.get(label, 0)) / total, eps) for label in VERDICT_LABELS]


def psi(
    expected: Mapping[str, int], actual: Mapping[str, int], eps: float = EPSILON
) -> float | None:
    """Population Stability Index of `actual` vs `expected` counts; None if a side is empty."""
    e = proportions(expected, eps)
    a = proportions(actual, eps)
    if e is None or a is None:
        return None
    return sum((ai - ei) * math.log(ai / ei) for ai, ei in zip(a, e, strict=True))


def psi_band(value: float | None) -> str:
    if value is None:
        return "insufficient_data"
    if value < 0.10:
        return "stable"
    if value < 0.25:
        return "moderate"
    return "significant"


def _aware(ts: datetime) -> datetime:
    return ts if ts.tzinfo is not None else ts.replace(tzinfo=UTC)


def split_windows(
    events: Iterable[tuple[datetime, str]],
    now: datetime,
    recent_days: int = RECENT_DAYS,
    baseline_days: int = BASELINE_DAYS,
) -> tuple[dict[str, int], dict[str, int]]:
    """(recent counts, baseline counts). recent = (now-7d, now]; baseline = the 28 days before."""
    now = _aware(now)
    recent_start = now - timedelta(days=recent_days)
    base_start = recent_start - timedelta(days=baseline_days)
    recent, base = [], []
    for ts, label in events:
        t = _aware(ts)
        if recent_start < t <= now:
            recent.append(label)
        elif base_start < t <= recent_start:
            base.append(label)
    return verdict_counts(recent), verdict_counts(base)


# ---------------- KB coverage parsing ----------------
_NICHE_KEYS = ("cards_per_niche", "niches", "by_niche", "per_niche", "niche_counts")
_NAME_KEYS = ("niche", "niche_id", "name", "id")
_COUNT_KEYS = ("cards", "n_cards", "count", "size")


def _count(v: Any) -> int | None:
    if isinstance(v, bool):
        return None
    if isinstance(v, int | float):
        return int(v)
    if isinstance(v, Mapping):
        for k in _COUNT_KEYS:
            if isinstance(v.get(k), int | float):
                return int(v[k])
    return None


def parse_coverage(cov: Mapping[str, Any], today: date) -> dict[str, Any]:
    """Tolerant reader for kb GET /stats/coverage.

    Niche counts from the first of niches/by_niche/per_niche/niche_counts, given either as
    {niche: n} / {niche: {"cards": n}} or as [{"niche"|"name"|"id": ..., "cards"|"count": n}].
    Freshness from (first match): "freshness" (0..1), "fetched_last_30d"/"fetched_within_30d"
    with "total_cards"/"cards", "fetched_at_histogram" {date: n}, or "fetched_at" [dates].
    """
    niche_counts: dict[str, int] = {}
    for key in _NICHE_KEYS:
        raw = cov.get(key)
        if isinstance(raw, Mapping):
            for name, v in raw.items():
                c = _count(v)
                if c is not None:
                    niche_counts[str(name)] = c
            break
        if isinstance(raw, list):
            for item in raw:
                if not isinstance(item, Mapping):
                    continue
                name = next((item[k] for k in _NAME_KEYS if item.get(k) is not None), None)
                c = _count(item)
                if name is not None and c is not None:
                    niche_counts[str(name)] = c
            break

    total = cov.get("cards_total", cov.get("total_cards", cov.get("cards")))
    total_cards = int(total) if isinstance(total, int | float) else None
    fresh: float | None = None
    fresh_n = cov.get("fetched_last_30d", cov.get("fetched_within_30d"))
    if isinstance(cov.get("freshness_30d_share"), int | float):  # kb /stats/coverage
        fresh = round(float(cov["freshness_30d_share"]), 4)
    elif isinstance(cov.get("freshness"), int | float):
        fresh = round(float(cov["freshness"]), 4)
    elif isinstance(fresh_n, int | float) and total_cards:
        fresh = round(float(fresh_n) / total_cards, 4)
    elif isinstance(cov.get("fetched_at_histogram"), Mapping):
        fresh = freshness_from_histogram(cov["fetched_at_histogram"], today)
    elif isinstance(cov.get("fetched_at"), list):
        fresh = freshness(cov["fetched_at"], today)
    return {"niche_counts": niche_counts, "freshness": fresh, "total_cards": total_cards}


# ---------------- report ----------------
def compute_report(
    coverage: Mapping[str, Any],
    previous: Mapping[str, Any] | None,
    verdict_events: Iterable[tuple[datetime, str]],
    now: datetime,
    recent_days: int = RECENT_DAYS,
    baseline_days: int = BASELINE_DAYS,
) -> dict[str, Any]:
    now = _aware(now)
    cov = parse_coverage(coverage, now.date())
    prev_counts = previous.get("niche_counts") if previous else None
    recent, base = split_windows(verdict_events, now, recent_days, baseline_days)
    value = psi(base, recent)
    return {
        "computed_at": now.isoformat(),
        "previous_computed_at": previous.get("computed_at") if previous else None,
        "total_cards": cov["total_cards"],
        "freshness": {"share_fetched_30d": cov["freshness"], "window_days": FRESH_WINDOW_DAYS},
        "niche_counts": cov["niche_counts"],
        "niche_coverage": niche_coverage_delta(cov["niche_counts"], prev_counts),
        "verdict_shift": {
            "recent_days": recent_days,
            "baseline_days": baseline_days,
            "recent": recent,
            "baseline": base,
            "psi": round(value, 6) if value is not None else None,
            "band": psi_band(value),
        },
    }


def _fmt(v: Any) -> str:
    return "n/a" if v is None else str(v)


def render_markdown(report: Mapping[str, Any]) -> str:
    vs = report["verdict_shift"]
    nc = report["niche_coverage"]
    lines = [
        f"# Drift report {report['computed_at']}",
        "",
        f"- Previous report: {_fmt(report.get('previous_computed_at'))}",
        f"- Cards in KB: {_fmt(report.get('total_cards'))}",
        f"- Freshness (share fetched in last {report['freshness']['window_days']} days): "
        f"{_fmt(report['freshness']['share_fetched_30d'])}",
        f"- Verdict PSI (last {vs['recent_days']}d vs previous {vs['baseline_days']}d): "
        f"{_fmt(vs['psi'])} ({vs['band']})",
        "",
        "## Verdict distribution",
        "",
        "| Verdict | Baseline | Recent |",
        "|---|---:|---:|",
    ]
    for label in VERDICT_LABELS:
        lines.append(f"| {label} | {vs['baseline'].get(label, 0)} | {vs['recent'].get(label, 0)} |")
    lines += [
        "",
        "## Niche coverage",
        "",
        "| Niche | Previous | Current | Delta |",
        "|---|---:|---:|---:|",
    ]
    for niche, v in nc["per_niche"].items():
        lines.append(f"| {niche} | {v['previous']} | {v['current']} | {v['delta']:+d} |")
    if nc["new_niches"]:
        lines += ["", "New niches: " + ", ".join(nc["new_niches"])]
    if nc["lost_niches"]:
        lines += ["", "Lost niches: " + ", ".join(nc["lost_niches"])]
    return "\n".join(lines) + "\n"


def report_stem(now: datetime) -> str:
    return _aware(now).astimezone(UTC).strftime("%Y%m%dT%H%M%SZ")


def save_report(report: Mapping[str, Any], directory: Path) -> dict[str, str]:
    directory.mkdir(parents=True, exist_ok=True)
    stem = report_stem(datetime.fromisoformat(str(report["computed_at"])))
    jp, mp = directory / f"{stem}.json", directory / f"{stem}.md"
    jp.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    mp.write_text(render_markdown(report), encoding="utf-8")
    return {"json": str(jp), "markdown": str(mp)}


def load_latest(directory: Path) -> dict[str, Any] | None:
    if not directory.is_dir():
        return None
    files = sorted(directory.glob("*.json"))
    if not files:
        return None
    data: dict[str, Any] = json.loads(files[-1].read_text(encoding="utf-8"))
    return data
