"""CI retrieval gate: hybrid_rerank Recall@5 on the synthetic fixture must stay high.

Builds kb's InMemoryRetriever over fixture_cards.jsonl with the REAL embedder and reranker
(downloads ~150 MB of models on first run). Fails if
  * hybrid_rerank Recall@5 < 0.70 (absolute floor), or
  * eval/results/retrieval_baseline.json exists and Recall@5 < baseline - 0.03.

Skipped when sentence-transformers is not installed, unless RETRIEVAL_GATE_REQUIRED=1
(the CI retrieval-gate job sets it, so a missing dependency fails instead of skipping).
"""

import importlib.util
import json
import os

import pytest
from metrics import evaluate
from run_retrieval_eval import BASELINE, FixtureIndex, load_queries, rankings_fixture

ABS_FLOOR = 0.70
MAX_DROP = 0.03

if importlib.util.find_spec("sentence_transformers") is None:
    if os.environ.get("RETRIEVAL_GATE_REQUIRED") == "1":
        raise RuntimeError("sentence-transformers is required for the retrieval gate")
    pytestmark = [
        pytest.mark.models,
        pytest.mark.skip(reason="sentence-transformers not installed"),
    ]
else:
    pytestmark = [pytest.mark.models]


@pytest.fixture(scope="module")
def report():
    import asyncio

    queries = load_queries()
    rankings = asyncio.run(rankings_fixture(queries, FixtureIndex()))
    judgements = {q["id"]: q["relevant_card_ids"] for q in queries}
    return {mode: evaluate(r, judgements) for mode, r in rankings.items()}


def test_hybrid_rerank_recall_at_5_floor(report):
    r5 = report["hybrid_rerank"]["recall@5"]
    print(json.dumps(report, indent=2))
    assert r5 >= ABS_FLOOR, f"hybrid_rerank Recall@5 {r5:.3f} < floor {ABS_FLOOR}"


def test_no_regression_against_baseline(report):
    if not BASELINE.exists():
        pytest.skip("no eval/results/retrieval_baseline.json committed yet")
    baseline = json.loads(BASELINE.read_text(encoding="utf-8"))
    base_r5 = float(baseline["modes"]["hybrid_rerank"]["recall@5"])
    r5 = report["hybrid_rerank"]["recall@5"]
    assert r5 >= base_r5 - MAX_DROP, f"Recall@5 {r5:.3f} < baseline {base_r5:.3f} - {MAX_DROP}"


def test_every_mode_reports_all_metrics(report):
    for mode in ("vector", "keyword", "hybrid", "hybrid_rerank"):
        assert set(report[mode]) >= {"recall@5", "recall@10", "mrr", "ndcg@10", "n_queries"}
        assert report[mode]["n_queries"] >= 10
