"""Blind human labelling CLI for Member B (eval/labelled/ideas.jsonl).

Displays only id, idea text, and student profile (hiding label_A, notes_A, and
design_intent) so Member B can label all 40 ideas independently. Saves after every item.

Usage:
    python eval/labelled/label_b_cli.py
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

IDEAS_PATH = Path(__file__).resolve().parent / "ideas.jsonl"
CHOICES = {
    "1": "GO",
    "2": "PIVOT",
    "3": "NO-GO",
    "4": "INSUFFICIENT_EVIDENCE",
}


def load_rows(path: Path) -> list[dict]:
    lines = path.read_text(encoding="utf-8").splitlines()
    return [json.loads(line) for line in lines if line.strip()]


def save_rows(path: Path, rows: list[dict]) -> None:
    lines = [json.dumps(r, ensure_ascii=False) for r in rows]
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")


def main() -> int:
    if "--help" in sys.argv or "-h" in sys.argv:
        print(__doc__.strip())
        return 0

    rows = load_rows(IDEAS_PATH)
    total = len(rows)
    done = sum(1 for r in rows if r.get("label_B") in CHOICES.values())
    print(f"Blind Labeller (Member B) — {done}/{total} already labelled.\n")
    print("Labels:")
    print("  [1] GO                    — real demand, feasible for this student, no blocker")
    print("  [2] PIVOT                 — promising, but one weak dimension needs a concrete pivot")
    print("  [3] NO-GO                 — infeasible, legal/safety blocker, or no real problem")
    print("  [4] INSUFFICIENT_EVIDENCE — cannot judge from public evidence (very niche / new)")
    print("  [s] Skip for now   [q] Save & quit\n")

    for idx, row in enumerate(rows, 1):
        if row.get("label_B") in CHOICES.values():
            continue

        p = row["profile"]
        total_h = p["hours_per_week"] * p["weeks_available"] * p["team_size"]
        print("=" * 72)
        print(f"[{idx}/{total}] ID: {row['id']}")
        print(f"IDEA: {row['idea']}\n")
        print(
            f"PROFILE: skills={p['skills']} | "
            f"time={p['hours_per_week']}h/wk x {p['weeks_available']}w x team {p['team_size']} "
            f"= {total_h}h | compute={p['compute']} | goal={p['goal']} | "
            f"interests={p.get('interests', [])}"
        )

        while True:
            ans = (
                input("\nYour label [1=GO, 2=PIVOT, 3=NO-GO, 4=INSUFF, s=skip, q=quit]: ")
                .strip()
                .lower()
            )
            if ans == "q":
                save_rows(IDEAS_PATH, rows)
                done_now = sum(1 for r in rows if r.get("label_B") in CHOICES.values())
                print(f"Saved! Progress: {done_now}/{total}.")
                return 0
            if ans == "s":
                break
            if ans in CHOICES:
                label = CHOICES[ans]
                note = input(
                    f"Short 1-line reason for {label} (which dimension decided it): "
                ).strip()
                if not note:
                    note = f"Judged {label} based on profile fit, demand, and risk."
                row["label_B"] = label
                row["notes_B"] = note
                save_rows(IDEAS_PATH, rows)
                done += 1
                print(f"Saved {row['id']} -> {label} ({done}/{total} done)\n")
                break
            print("Please enter 1, 2, 3, 4, s, or q.")

    done_now = sum(1 for r in rows if r.get("label_B") in CHOICES.values())
    print(f"\nAll done! {done_now}/{total} labelled. Tell the assistant to run kappa.py!")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
