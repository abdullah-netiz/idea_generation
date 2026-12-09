"""Unit tests for M10t fine-tuning split and evaluation metrics."""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from evaluate import compute_metrics, score_record
from split import check_splits, split_rows


def _make_rows(n_ideas: int = 55, dims: int = 6, checked_ideas: int = 12) -> list[dict]:
    rows = []
    for i in range(n_ideas):
        idea_id = f"ft_{i:02d}"
        idea_txt = f"Synthetic test idea number {i}"
        for d in range(dims):
            dim = f"dim_{d}"
            lbl = {
                "score": 3.5,
                "confidence": 0.8,
                "evidence_ids": ["card_1#c0"],
                "reason": "Evidence supports score.",
                "abstained": False,
            }
            rows.append(
                {
                    "example_id": f"{idea_id}__{dim}",
                    "idea_id": idea_id,
                    "idea": idea_txt,
                    "dimension": dim,
                    "valid_evidence_ids": ["card_1#c0"],
                    "label": lbl,
                    "checked": i < checked_ideas,
                    "messages": [
                        {"role": "system", "content": "Score JSON only."},
                        {
                            "role": "user",
                            "content": f"IDEA: {idea_txt}\nEVIDENCE: [card_1#c0] text",
                        },
                        {"role": "assistant", "content": json.dumps(lbl)},
                    ],
                }
            )
    return rows


def test_split_by_idea_no_overlap(tmp_path: Path) -> None:
    rows = _make_rows(55, 6, checked_ideas=12)
    train_chat, test_chat, test_meta = split_rows(rows, min_total=300, min_checked_test=60)
    assert len(train_chat) + len(test_chat) == 330
    assert len(test_chat) == 72

    tr_p = tmp_path / "train.jsonl"
    te_p = tmp_path / "test.jsonl"
    me_p = tmp_path / "test_meta.jsonl"
    for p, data in ((tr_p, train_chat), (te_p, test_chat), (me_p, test_meta)):
        p.write_text("\n".join(json.dumps(r) for r in data) + "\n", encoding="utf-8")

    stats = check_splits(tr_p, te_p, me_p, min_total=300, min_checked_test=60)
    assert stats["overlap"] == 0
    assert stats["checked_test_rows"] == 72


def test_split_rejects_eval_labelled_leakage() -> None:
    labelled_path = Path(__file__).resolve().parents[3] / "eval" / "labelled" / "ideas.jsonl"
    first_idea = json.loads(labelled_path.read_text(encoding="utf-8").splitlines()[0])["idea"]
    rows = _make_rows(55, 6, checked_ideas=12)
    rows[0]["idea"] = first_idea
    with pytest.raises(ValueError, match="Leakage"):
        split_rows(rows)


def test_compute_metrics() -> None:
    row = _make_rows(1, 1, checked_ideas=1)[0]
    ok = score_record(
        row,
        json.dumps(
            {
                "score": 4.0,
                "confidence": 0.8,
                "evidence_ids": ["card_1#c0"],
                "reason": "good",
                "abstained": False,
            }
        ),
        latency_ms=120.0,
        cost_usd=0.0001,
    )
    bad = score_record(row, "not json", latency_ms=200.0, cost_usd=0.0)
    m = compute_metrics([ok, bad])
    assert m["valid_json_rate"] == 0.5
    assert m["real_evidence_rate"] == 0.5
    assert m["mae"] == 0.5
    assert m["within_1_pt_rate"] == 1.0


def _row(dim: str, score: float | None) -> dict:
    ans = {"score": score, "confidence": 0.5, "evidence_ids": [], "abstained": score is None}
    return {
        "messages": [
            {"role": "system", "content": f"Score the idea on {dim} using rubric {dim}@v1."},
            {"role": "user", "content": "IDEA: x"},
            {"role": "assistant", "content": json.dumps(ans)},
        ]
    }


def test_rebalance_caps_abstentions_and_keeps_every_scored_row() -> None:
    from rebalance import is_abstention, rebalance

    rows = [_row(d, 3.0) for d in ("risk", "learning") for _ in range(17)]
    rows += [_row(d, None) for d in ("risk", "learning") for _ in range(20)]
    out, stats = rebalance(rows, 0.15, seed=1)
    kept_abs = [r for r in out if is_abstention(r)]
    assert stats["output_abstentions"] == len(kept_abs) == 6  # 0.15 * 34 / 0.85
    assert sum(1 for r in out if not is_abstention(r)) == 34
    assert stats["output_abstain_share"] <= 0.15
    dims = {r["messages"][0]["content"].split()[4] for r in kept_abs}
    assert dims == {"risk", "learning"}  # spread over dimensions
    assert rebalance(rows, 0.15, seed=1)[0] == out  # deterministic
    with pytest.raises(ValueError):
        rebalance(rows, 1.0)
