#!/usr/bin/env bash
# Evaluation gate: fail if verdict accuracy dropped > 5 points vs eval/results/baseline.json
# or the false-GO rate rose. Exits 0 with a warning when no baseline exists yet.
#   scripts/check_eval.sh [--latest eval/results/eval-<sha>.json]
set -euo pipefail
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
PY="${PYTHON:-python3}"
command -v "$PY" >/dev/null 2>&1 || PY=python
# Paths given by the caller (e.g. the Jenkinsfile's --latest eval/results/eval-$TAG.json) are
# relative to the caller's directory: make them absolute before changing directory.
args=()
prev=""
for a in "$@"; do
  if { [ "$prev" = "--latest" ] || [ "$prev" = "--baseline" ]; } && [ "${a#/}" = "$a" ]; then
    a="$PWD/$a"
  fi
  args+=("$a")
  prev="$a"
done
cd "$ROOT/jobs/evaluation"
exec "$PY" -m src.check \
  --results-dir "$ROOT/eval/results" \
  --baseline "$ROOT/eval/results/baseline.json" \
  ${args[@]+"${args[@]}"}
