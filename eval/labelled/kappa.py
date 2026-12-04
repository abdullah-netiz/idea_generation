"""Cohen's kappa between the two annotators of eval/labelled/ideas.jsonl.

    python eval/labelled/kappa.py [path/to/ideas.jsonl]

kappa = (p_o - p_e) / (1 - p_e), where p_o is observed agreement and p_e the agreement
expected by chance from each annotator's label frequencies. Only ideas labelled by both
annotators count. Standard library only.
"""

import json
import sys
from collections import Counter
from collections.abc import Iterable, Sequence
from pathlib import Path

LABELS: tuple[str, ...] = ("GO", "PIVOT", "NO-GO", "INSUFFICIENT_EVIDENCE")


def cohens_kappa(
    a: Sequence[str | None], b: Sequence[str | None], labels: Iterable[str] = LABELS
) -> float | None:
    """Kappa over the positions where both a and b hold a known label; None if there are none."""
    allowed = set(labels)
    pairs = [(x, y) for x, y in zip(a, b, strict=True) if x in allowed and y in allowed]
    n = len(pairs)
    if n == 0:
        return None
    p_o = sum(1 for x, y in pairs if x == y) / n
    ca = Counter(x for x, _ in pairs)
    cb = Counter(y for _, y in pairs)
    p_e = sum((ca[label] / n) * (cb[label] / n) for label in allowed)
    if p_e >= 1.0:  # both annotators always used the same single label
        return 1.0 if p_o == 1.0 else 0.0
    return (p_o - p_e) / (1 - p_e)


def interpret(k: float | None) -> str:
    if k is None:
        return "no ideas labelled by both annotators"
    for limit, text in (
        (0.0, "poor"),
        (0.2, "slight"),
        (0.4, "fair"),
        (0.6, "moderate"),
        (0.8, "substantial"),
    ):
        if k <= limit:
            return text
    return "almost perfect"


def main(argv: Sequence[str]) -> int:
    path = Path(argv[0]) if argv else Path(__file__).resolve().parent / "ideas.jsonl"
    rows = [
        json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()
    ]
    a = [r.get("label_A") for r in rows]
    b = [r.get("label_B") for r in rows]
    both = [r for r in rows if r.get("label_A") in LABELS and r.get("label_B") in LABELS]
    k = cohens_kappa(a, b)
    agree = sum(1 for r in both if r["label_A"] == r["label_B"])
    print(f"ideas: {len(rows)}, labelled by both: {len(both)}, raw agreement: {agree}")
    print(f"Cohen's kappa: {'n/a' if k is None else f'{k:.3f}'} ({interpret(k)})")
    disagreements = [r["id"] for r in both if r["label_A"] != r["label_B"]]
    if disagreements:
        print("disagreements (resolve into label_final): " + ", ".join(disagreements))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
