"""Build >=300 (idea, evidence, dimension) examples from M6 (kb) for fine-tuning.

Strictly excludes every idea in eval/labelled/ideas.jsonl so evaluation stays leak-free.
"""

from __future__ import annotations

import argparse
import json
import os
import random
from pathlib import Path
from typing import Any

import httpx
import yaml

REPO_ROOT = Path(__file__).resolve().parents[2]
HERE = Path(__file__).resolve().parent
DATA_DIR = HERE / "data"
SEED_PATH = HERE / "seed_ideas.json"
LABELLED_PATH = REPO_ROOT / "eval" / "labelled" / "ideas.jsonl"
RUBRICS_DIR = REPO_ROOT / "rubrics"

DIMENSIONS = (
    "demand_pain",
    "competition",
    "differentiation",
    "feasibility",
    "risk",
    "learning",
)


def load_seed_ideas() -> list[dict[str, Any]]:
    return json.loads(SEED_PATH.read_text(encoding="utf-8"))


def load_labelled_texts() -> set[str]:
    if not LABELLED_PATH.exists():
        return set()
    out: set[str] = set()
    with LABELLED_PATH.open(encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if not line:
                continue
            out.add(json.loads(line)["idea"].strip().lower())
    return out


def load_rubric_versions() -> dict[str, str]:
    versions: dict[str, str] = {}
    for dim in DIMENSIONS:
        data = yaml.safe_load((RUBRICS_DIR / f"{dim}.yaml").read_text(encoding="utf-8"))
        versions[dim] = f"{dim}@v{data['version']}"
    return versions


def fetch_evidence(
    client: httpx.Client, kb_url: str, query: str, k: int = 5
) -> list[dict[str, Any]]:
    resp = client.post(
        f"{kb_url.rstrip('/')}/search",
        json={"query": query, "k": k, "mode": "hybrid_rerank"},
        timeout=30.0,
    )
    resp.raise_for_status()
    items = resp.json().get("items") or []
    return [
        {
            "evidence_id": item["evidence_id"],
            "card_id": item["card_id"],
            "quote": item["quote"],
            "source": item["source"],
            "url": item.get("url", ""),
        }
        for item in items
    ]


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Build >=300 fine-tuning examples from live M6 KB."
    )
    parser.add_argument("--kb-url", default=os.environ.get("KB_URL", "http://localhost:8106"))
    parser.add_argument("--k", type=int, default=5, help="Evidence items per idea.")
    parser.add_argument("--out", default=str(DATA_DIR / "raw_examples.jsonl"))
    parser.add_argument("--seed", type=int, default=42)
    args = parser.parse_args()

    seeds = load_seed_ideas()
    labelled = load_labelled_texts()
    rubric_versions = load_rubric_versions()
    out_path = Path(args.out)
    out_path.parent.mkdir(parents=True, exist_ok=True)

    rng = random.Random(args.seed)
    rows: list[dict[str, Any]] = []

    with httpx.Client() as client:
        ready = client.get(f"{args.kb_url.rstrip('/')}/ready", timeout=10.0)
        ready.raise_for_status()

        for idea_obj in seeds:
            desc = f"{idea_obj['title']}: {idea_obj['idea']}"
            if desc.lower() in labelled or idea_obj["idea"].strip().lower() in labelled:
                raise RuntimeError(f"Idea {idea_obj['idea_id']} overlaps eval/labelled!")

            # Include 2 explicit zero-evidence ideas to train abstention
            if idea_obj["idea_id"] in {"ft_43", "ft_45"}:
                evidence: list[dict[str, Any]] = []
            else:
                evidence = fetch_evidence(client, args.kb_url, idea_obj["query"], k=args.k)

            for dim in DIMENSIONS:
                ev_slice = list(evidence)
                if len(ev_slice) > 3 and rng.random() < 0.3:
                    ev_slice = ev_slice[:3]
                rows.append(
                    {
                        "example_id": f"{idea_obj['idea_id']}__{dim}",
                        "idea_id": idea_obj["idea_id"],
                        "idea_title": idea_obj["title"],
                        "idea": desc,
                        "profile": idea_obj["profile"],
                        "dimension": dim,
                        "rubric_version": rubric_versions[dim],
                        "evidence": ev_slice,
                        "valid_evidence_ids": [e["evidence_id"] for e in ev_slice],
                    }
                )

    with out_path.open("w", encoding="utf-8") as f:
        for row in rows:
            f.write(json.dumps(row, ensure_ascii=False) + "\n")

    print(
        f"Wrote {len(rows)} examples across {len(seeds)} ideas "
        f"and {len(DIMENSIONS)} dimensions -> {out_path}"
    )


if __name__ == "__main__":
    main()
