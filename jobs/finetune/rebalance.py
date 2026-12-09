"""Cap the share of abstentions in the training set (scorer v2).

scorer-lora@v1 was trained on data/train.jsonl, where 88 of 238 examples (37%) are abstentions.
On the 72 hand-checked test examples it abstained on every one (see results/comparison.json),
so v2 keeps every scored example and only a seeded, per-dimension sample of abstentions.

    python jobs/finetune/rebalance.py --max-abstain-share 0.15 --out data/train_v2.jsonl

Only rows of the existing train split are used, so the split by idea (split.py) still holds and
no test idea can leak in.
"""

from __future__ import annotations

import argparse
import json
import random
import re
from collections import defaultdict
from pathlib import Path
from typing import Any

HERE = Path(__file__).resolve().parent
DIM_RE = re.compile(r"Score the idea on (\w+)")


def dimension_of(row: dict[str, Any]) -> str:
    m = DIM_RE.search(row["messages"][0]["content"])
    return m.group(1) if m else "unknown"


def is_abstention(row: dict[str, Any]) -> bool:
    answer = json.loads(row["messages"][-1]["content"])
    return bool(answer.get("abstained")) or answer.get("score") is None


def rebalance(
    rows: list[dict[str, Any]], max_share: float, seed: int = 42
) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    if not 0.0 <= max_share < 1.0:
        raise ValueError("max_share must be in [0, 1)")
    scored = [r for r in rows if not is_abstention(r)]
    abstained = [r for r in rows if is_abstention(r)]
    # a / (s + a) <= max_share  ->  a <= max_share * s / (1 - max_share)
    budget = min(len(abstained), int(max_share * len(scored) / (1.0 - max_share)))

    by_dim: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for r in abstained:
        by_dim[dimension_of(r)].append(r)
    rng = random.Random(seed)
    for lst in by_dim.values():
        rng.shuffle(lst)
    # round-robin over dimensions so every dimension keeps some abstentions
    kept: list[dict[str, Any]] = []
    dims = sorted(by_dim)
    while len(kept) < budget:
        progressed = False
        for d in dims:
            if by_dim[d] and len(kept) < budget:
                kept.append(by_dim[d].pop())
                progressed = True
        if not progressed:
            break

    keep_ids = {id(r) for r in scored} | {id(r) for r in kept}
    out = [r for r in rows if id(r) in keep_ids]  # original order
    stats = {
        "input_rows": len(rows),
        "input_abstentions": len(abstained),
        "output_rows": len(out),
        "output_abstentions": len(kept),
        "output_abstain_share": round(len(kept) / len(out), 4) if out else 0.0,
        "max_share": max_share,
        "seed": seed,
    }
    return out, stats


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--train", type=Path, default=HERE / "data" / "train.jsonl")
    ap.add_argument("--out", type=Path, default=HERE / "data" / "train_v2.jsonl")
    ap.add_argument("--max-abstain-share", type=float, default=0.15)
    ap.add_argument("--seed", type=int, default=42)
    args = ap.parse_args()

    rows = [json.loads(line) for line in args.train.open(encoding="utf-8") if line.strip()]
    out, stats = rebalance(rows, args.max_abstain_share, args.seed)
    with args.out.open("w", encoding="utf-8") as f:
        for r in out:
            f.write(json.dumps(r, ensure_ascii=False) + "\n")
    print(json.dumps(stats))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
