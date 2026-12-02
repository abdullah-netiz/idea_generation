#!/usr/bin/env bash
# Evaluation gate: fail if verdict accuracy dropped > 5 points vs eval/results/baseline.json
# or the false-GO rate rose. Exits 0 with a warning when no baseline exists yet.
#   scripts/check_eval.sh [--latest eval/results/eval-<sha>.json]
set -euo pipefail
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
PY="${PYTHON:-python3}"
command -v "$PY" >/dev/null 2>&1 || PY=python
cd "$ROOT/jobs/evaluation"
exec "$PY" -m src.check \
  --results-dir "$ROOT/eval/results" \
  --baseline "$ROOT/eval/results/baseline.json" \
  "$@"
