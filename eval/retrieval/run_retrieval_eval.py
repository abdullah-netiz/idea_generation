"""Retrieval evaluation: Recall@5, Recall@10, MRR, nDCG@10 for every search mode.

    # synthetic fixture, in-process (kb's InMemoryRetriever + the real models)
    python eval/retrieval/run_retrieval_eval.py --fixture
    # the deployed KB (uses relevant_card_ids_live from queries.jsonl)
    KB_URL=http://localhost:8106 python eval/retrieval/run_retrieval_eval.py --live
    # store the current fixture numbers as the gate baseline
    python eval/retrieval/run_retrieval_eval.py --fixture --write-baseline

Writes eval/results/retrieval.json (or --out).
"""

import argparse
import asyncio
import json
import os
import sys
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

HERE = Path(__file__).resolve().parent
REPO = HERE.parent.parent
KB_DIR = REPO / "services" / "kb"
RESULTS = REPO / "eval" / "results"
DEFAULT_OUT = RESULTS / "retrieval.json"
BASELINE = RESULTS / "retrieval_baseline.json"
MODES = ("vector", "keyword", "hybrid", "hybrid_rerank")
FETCH_K = 20  # results requested per query (ids are reduced to distinct cards)

for p in (HERE, KB_DIR, REPO / "libs" / "contracts", REPO / "libs" / "common"):
    if str(p) not in sys.path:
        sys.path.insert(0, str(p))

from metrics import card_ranking, evaluate, query_metrics  # noqa: E402


def load_jsonl(path: Path) -> list[dict[str, Any]]:
    with path.open(encoding="utf-8") as f:
        return [json.loads(line) for line in f if line.strip()]


def load_queries(path: Path = HERE / "queries.jsonl") -> list[dict[str, Any]]:
    return load_jsonl(path)


def load_fixture_cards(path: Path = HERE / "fixture_cards.jsonl") -> list[dict[str, Any]]:
    return load_jsonl(path)


class FixtureIndex:
    """kb InMemoryRetriever over the fixture cards with the real embedder and reranker."""

    def __init__(self, cards: list[dict[str, Any]] | None = None) -> None:
        from src.embedder import Embedder
        from src.reranker import Reranker
        from src.retrieval import InMemoryRetriever

        self.embedder = Embedder()
        self.reranker = Reranker()
        self.embedder.load()
        self.reranker.load()
        self.retriever = InMemoryRetriever.from_cards(
            cards if cards is not None else load_fixture_cards(), self.embedder
        )

    async def rank(self, query: str, mode: str, k: int = FETCH_K) -> list[str]:
        from contracts import SearchRequest
        from src.retrieval import search

        req = SearchRequest(query=query, k=k, mode=mode)
        items = await search(req, self.retriever, self.embedder, self.reranker)
        return card_ranking(i.evidence_id for i in items)


async def rankings_fixture(
    queries: list[dict[str, Any]], index: FixtureIndex | None = None
) -> dict[str, dict[str, list[str]]]:
    index = index or FixtureIndex()
    out: dict[str, dict[str, list[str]]] = {}
    for mode in MODES:
        out[mode] = {q["id"]: await index.rank(q["query"], mode) for q in queries}
    return out


def rankings_live(queries: list[dict[str, Any]], kb_url: str) -> dict[str, dict[str, list[str]]]:
    import httpx

    out: dict[str, dict[str, list[str]]] = {}
    with httpx.Client(base_url=kb_url.rstrip("/"), timeout=60) as client:
        for mode in MODES:
            out[mode] = {}
            for q in queries:
                resp = client.post(
                    "/search", json={"query": q["query"], "k": FETCH_K, "mode": mode}
                )
                resp.raise_for_status()
                out[mode][q["id"]] = card_ranking(i["evidence_id"] for i in resp.json()["items"])
    return out


def summarise(
    rankings: dict[str, dict[str, list[str]]],
    queries: list[dict[str, Any]],
    field: str,
    target: str,
) -> dict[str, Any]:
    judgements = {q["id"]: q.get(field) or [] for q in queries}
    report: dict[str, Any] = {
        "generated_at": datetime.now(UTC).isoformat(),
        "target": target,
        "judgement_field": field,
        "n_queries": sum(1 for r in judgements.values() if r),
        "modes": {},
        "per_query": {},
    }
    for mode, ranked in rankings.items():
        report["modes"][mode] = evaluate(ranked, judgements)
        report["per_query"][mode] = {
            qid: {**query_metrics(ranked.get(qid, []), rel), "top5": ranked.get(qid, [])[:5]}
            for qid, rel in judgements.items()
            if rel
        }
    return report


def print_table(report: dict[str, Any]) -> None:
    print(f"\nRetrieval ({report['target']}, {report['n_queries']} judged queries)")
    print(f"{'mode':<15}{'R@5':>8}{'R@10':>8}{'MRR':>8}{'nDCG@10':>10}")
    for mode, m in report["modes"].items():
        print(
            f"{mode:<15}{m['recall@5']:>8.3f}{m['recall@10']:>8.3f}{m['mrr']:>8.3f}"
            f"{m['ndcg@10']:>10.3f}"
        )


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawTextHelpFormatter)
    target = p.add_mutually_exclusive_group(required=True)
    target.add_argument("--fixture", action="store_true", help="in-process over fixture_cards")
    target.add_argument("--live", action="store_true", help="call KB_URL /search")
    p.add_argument("--kb-url", default=os.environ.get("KB_URL", "http://localhost:8106"))
    p.add_argument("--queries", type=Path, default=HERE / "queries.jsonl")
    p.add_argument("--out", type=Path, default=DEFAULT_OUT)
    p.add_argument(
        "--write-baseline",
        action="store_true",
        help="also write eval/results/retrieval_baseline.json (fixture only)",
    )
    args = p.parse_args(argv)

    queries = load_queries(args.queries)
    if args.fixture:
        rankings = asyncio.run(rankings_fixture(queries))
        report = summarise(rankings, queries, "relevant_card_ids", "fixture")
    else:
        live_queries = [q for q in queries if q.get("relevant_card_ids_live")]
        if not live_queries:
            print(
                "no query has relevant_card_ids_live yet; judge live results first "
                "(see eval/retrieval/README.md)",
                file=sys.stderr,
            )
            return 2
        rankings = rankings_live(live_queries, args.kb_url)
        report = summarise(rankings, live_queries, "relevant_card_ids_live", "live")

    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    if args.write_baseline:
        if not args.fixture:
            print("--write-baseline only applies to --fixture", file=sys.stderr)
        else:
            baseline = {"generated_at": report["generated_at"], "modes": report["modes"]}
            BASELINE.write_text(json.dumps(baseline, indent=2) + "\n", encoding="utf-8")
    print_table(report)
    print(f"\nwritten: {args.out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
