"""Interactive CLI for hand-checking at least 60 drafted fine-tuning labels."""

from __future__ import annotations

import argparse
import json
import os
from pathlib import Path
from typing import Any

DATA_DIR = Path(__file__).resolve().parent / "data"


def save_rows(path: Path, rows: list[dict[str, Any]]) -> None:
    tmp = path.with_suffix(".jsonl.tmp")
    with tmp.open("w", encoding="utf-8") as f:
        for r in rows:
            f.write(json.dumps(r, ensure_ascii=False) + "\n")
    tmp.replace(path)


def prioritize_indices(rows: list[dict[str, Any]]) -> list[int]:
    """Group unchecked rows by idea_id so checked rows stay concentrated on ~20% of ideas."""
    by_idea: dict[str, list[int]] = {}
    for idx, r in enumerate(rows):
        if not r.get("checked"):
            by_idea.setdefault(r["idea_id"], []).append(idx)
    # Prefer ideas with all 6 dimensions drafted first, spreading across idea ids
    ordered_ideas = sorted(by_idea, key=lambda iid: (-len(by_idea[iid]), iid))
    ordered: list[int] = []
    for iid in ordered_ideas:
        ordered.extend(by_idea[iid])
    return ordered


def main() -> None:
    parser = argparse.ArgumentParser(description="Hand-check drafted fine-tuning labels.")
    parser.add_argument("--file", default=str(DATA_DIR / "drafted.jsonl"))
    parser.add_argument("--target", type=int, default=66, help="Target number of checked rows.")
    parser.add_argument("--reviewer", default=os.environ.get("USER", "Muhammad Anas"))
    args = parser.parse_args()

    path = Path(args.file)
    rows = [json.loads(line) for line in path.open(encoding="utf-8") if line.strip()]
    checked_count = sum(1 for r in rows if r.get("checked"))
    print(f"Loaded {len(rows)} rows ({checked_count} already checked). Target: {args.target}.")

    order = prioritize_indices(rows)
    for idx in order:
        if checked_count >= args.target:
            print(f"\nReached target of {checked_count} checked rows!")
            break
        r = rows[idx]
        lbl = r["label"]
        print("\n" + "=" * 78)
        print(
            f"[{checked_count}/{args.target}] {r['example_id']} | "
            f"DIM: {r['dimension']} ({r['rubric_version']})"
        )
        print(f"IDEA: {r['idea']}")
        prof = r["profile"]
        print(
            f"PROFILE: skills={prof['skills']} {prof['hours_per_week']}h/wk x "
            f"{prof['weeks_available']}w team={prof['team_size']} "
            f"compute={prof['compute']} goal={prof['goal']}"
        )
        print("EVIDENCE:")
        for e in r["evidence"]:
            print(f"  - [{e['evidence_id']}] ({e['source']}) {e['quote'][:160]}")
        if not r["evidence"]:
            print("  - (none)")
        print(
            f"DRAFT -> score={lbl['score']} conf={lbl['confidence']} "
            f"abstained={lbl['abstained']} evidence_ids={lbl['evidence_ids']}"
        )
        print(f"REASON -> {lbl['reason']}")
        choice = input("[Enter/a=accept, e=edit, s=skip, q=quit]: ").strip().lower()

        if choice == "q":
            break
        if choice == "s":
            continue
        if choice == "e":
            prompt_sc = f"  score (0..5 step 0.5, or 'none' to abstain) [{lbl['score']}]: "
            raw_sc = input(prompt_sc).strip()
            if raw_sc.lower() == "none":
                lbl["score"] = None
                lbl["abstained"] = True
                lbl["evidence_ids"] = []
            elif raw_sc:
                val = round(max(0.0, min(5.0, float(raw_sc))) * 2) / 2
                lbl["score"] = val
                lbl["abstained"] = False
            raw_conf = input(f"  confidence (0..1) [{lbl['confidence']}]: ").strip()
            if raw_conf:
                lbl["confidence"] = round(max(0.0, min(1.0, float(raw_conf))), 2)
            raw_reason = input(f"  reason [{lbl['reason']}]: ").strip()
            if raw_reason:
                lbl["reason"] = raw_reason
            r["label"] = lbl
            r["messages"][2]["content"] = json.dumps(lbl, ensure_ascii=False)

        r["checked"] = True
        r["checked_by"] = args.reviewer
        checked_count += 1
        save_rows(path, rows)

    print(f"\nSaved {path} ({checked_count} checked rows total).")


if __name__ == "__main__":
    main()
