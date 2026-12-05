"""Evaluation gate: compare the newest eval/results/eval-*.json with eval/results/baseline.json.

    python -m src.check [--results-dir eval/results] [--baseline <dir>/baseline.json]
                        [--latest FILE] [--max-accuracy-drop 0.05]

Exit 1 if accuracy dropped by more than 0.05 or the false-GO rate rose; exit 0 (with a warning)
when there is no baseline yet; exit 1 when there is no eval result at all.
Standard library only, so scripts/check_eval.sh runs without the service dependencies.
"""

import argparse
import json
import sys
from collections.abc import Sequence
from pathlib import Path

from .metrics import compare


def latest_result(results_dir: Path) -> Path | None:
    files = [p for p in results_dir.glob("eval-*.json") if p.is_file()]
    if not files:
        return None
    return max(files, key=lambda p: (p.stat().st_mtime_ns, p.name))


def main(argv: Sequence[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="python -m src.check", description="Evaluation gate")
    ap.add_argument("--results-dir", default="eval/results")
    ap.add_argument("--baseline", default=None)
    ap.add_argument("--latest", default=None)
    ap.add_argument("--max-accuracy-drop", type=float, default=0.05)
    args = ap.parse_args(argv)

    results_dir = Path(args.results_dir)
    baseline_path = Path(args.baseline) if args.baseline else results_dir / "baseline.json"
    latest = Path(args.latest) if args.latest else latest_result(results_dir)
    if latest is None or not latest.is_file():
        print(f"ERROR: no eval-*.json found in {results_dir}; run the evaluation job first.")
        return 1
    if not baseline_path.is_file():
        print(
            f"WARNING: no baseline at {baseline_path}; gate skipped. "
            f"To set one: cp {latest} {baseline_path}"
        )
        return 0
    current = json.loads(latest.read_text(encoding="utf-8"))
    baseline = json.loads(baseline_path.read_text(encoding="utf-8"))
    ok, msgs = compare(current, baseline, args.max_accuracy_drop)
    print(f"Comparing {latest.name} with {baseline_path.name}:")
    for m in msgs:
        print("  " + m)
    print("PASS" if ok else "FAIL")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
