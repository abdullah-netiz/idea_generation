"""Split drafted/checked examples 80/20 BY IDEA into train.jsonl and test.jsonl.

All hand-checked rows are placed in test.jsonl (holding out their entire idea_id so no idea
appears in both train and test). Never uses any idea from eval/labelled/ideas.jsonl.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parents[2]
DATA_DIR = Path(__file__).resolve().parent / "data"
LABELLED_PATH = REPO_ROOT / "eval" / "labelled" / "ideas.jsonl"


def load_jsonl(path: Path) -> list[dict[str, Any]]:
    with path.open(encoding="utf-8") as f:
        return [json.loads(line) for line in f if line.strip()]


def load_labelled_texts() -> set[str]:
    if not LABELLED_PATH.exists():
        return set()
    return {row["idea"].strip().lower() for row in load_jsonl(LABELLED_PATH)}


def split_rows(
    rows: list[dict[str, Any]],
    *,
    min_total: int = 300,
    min_checked_test: int = 60,
) -> tuple[list[dict[str, Any]], list[dict[str, Any]], list[dict[str, Any]]]:
    if len(rows) < min_total:
        raise ValueError(f"Need at least {min_total} examples, got {len(rows)}")

    labelled_texts = load_labelled_texts()
    for r in rows:
        idea_txt = r["idea"].strip().lower()
        if idea_txt in labelled_texts:
            raise ValueError(f"Leakage: {r['example_id']} matches eval/labelled/ideas.jsonl")

    checked_ideas = {r["idea_id"] for r in rows if r.get("checked")}
    all_ideas = sorted({r["idea_id"] for r in rows})
    test_ideas = set(checked_ideas)

    # Ensure at least ~20% of ideas are in test if fewer ideas were checked
    target_test_ideas = max(1, round(len(all_ideas) * 0.2))
    for iid in all_ideas:
        if len(test_ideas) >= target_test_ideas:
            break
        if iid not in test_ideas:
            test_ideas.add(iid)

    train_rows = [r for r in rows if r["idea_id"] not in test_ideas]
    test_rows = [r for r in rows if r["idea_id"] in test_ideas]
    checked_in_test = sum(1 for r in test_rows if r.get("checked"))
    if checked_in_test < min_checked_test:
        raise ValueError(
            f"Need at least {min_checked_test} hand-checked rows in test set, got {checked_in_test}"
        )

    train_chat = [{"messages": r["messages"]} for r in train_rows]
    test_chat = [{"messages": r["messages"]} for r in test_rows]
    return train_chat, test_chat, test_rows


def check_splits(
    train_path: Path,
    test_path: Path,
    test_meta_path: Path,
    *,
    min_total: int = 300,
    min_checked_test: int = 60,
) -> dict[str, Any]:
    train = load_jsonl(train_path)
    test = load_jsonl(test_path)
    test_meta = load_jsonl(test_meta_path)
    assert len(train) + len(test) >= min_total, f"Total rows {len(train) + len(test)} < {min_total}"
    assert len(test) == len(test_meta)
    checked = sum(1 for r in test_meta if r.get("checked"))
    assert checked >= min_checked_test, f"Checked test rows {checked} < {min_checked_test}"

    # Verify valid Guide §6.1 JSON chat format and zero leakage with eval/labelled
    labelled = load_labelled_texts()
    train_ideas: set[str] = set()
    for row in train:
        msgs = row["messages"]
        assert [m["role"] for m in msgs] == ["system", "user", "assistant"]
        json.loads(msgs[2]["content"])
        for line in msgs[1]["content"].splitlines():
            if line.startswith("IDEA: "):
                idea_txt = line[6:].strip()
                train_ideas.add(idea_txt)
                assert idea_txt.lower() not in labelled, "Train idea overlaps eval/labelled"

    test_ideas = {r["idea"].strip() for r in test_meta}
    overlap = train_ideas & test_ideas
    assert not overlap, f"Idea overlap between train and test: {overlap}"

    return {
        "train_rows": len(train),
        "test_rows": len(test),
        "checked_test_rows": checked,
        "train_ideas": len(train_ideas),
        "test_ideas": len(test_ideas),
        "overlap": 0,
    }


def main() -> None:
    parser = argparse.ArgumentParser(description="Split drafted examples 80/20 by idea.")
    parser.add_argument("--in", dest="inp", default=str(DATA_DIR / "drafted.jsonl"))
    parser.add_argument("--train-out", default=str(DATA_DIR / "train.jsonl"))
    parser.add_argument("--test-out", default=str(DATA_DIR / "test.jsonl"))
    parser.add_argument("--test-meta-out", default=str(DATA_DIR / "test_meta.jsonl"))
    parser.add_argument("--check", action="store_true", help="Verify split integrity only.")
    args = parser.parse_args()

    train_p = Path(args.train_out)
    test_p = Path(args.test_out)
    meta_p = Path(args.test_meta_out)

    if args.check:
        if not (train_p.exists() and test_p.exists() and meta_p.exists()):
            # Build first if not yet generated
            rows = load_jsonl(Path(args.inp))
            tr, te, te_meta = split_rows(rows)
            for p, data in ((train_p, tr), (test_p, te), (meta_p, te_meta)):
                p.parent.mkdir(parents=True, exist_ok=True)
                with p.open("w", encoding="utf-8") as f:
                    for r in data:
                        f.write(json.dumps(r, ensure_ascii=False) + "\n")
        stats = check_splits(train_p, test_p, meta_p)
        print(json.dumps(stats, indent=2))
        return

    rows = load_jsonl(Path(args.inp))
    tr, te, te_meta = split_rows(rows)
    for p, data in ((train_p, tr), (test_p, te), (meta_p, te_meta)):
        p.parent.mkdir(parents=True, exist_ok=True)
        with p.open("w", encoding="utf-8") as f:
            for r in data:
                f.write(json.dumps(r, ensure_ascii=False) + "\n")
    stats = check_splits(train_p, test_p, meta_p)
    print("Split OK:", json.dumps(stats, indent=2))


if __name__ == "__main__":
    try:
        main()
    except Exception as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        sys.exit(1)
