#!/usr/bin/env bash
# Run the evaluation Job (jobs/evaluation) in the cluster and copy its result out.
# Usage: scripts/run_eval.sh <tag>      -> eval/results/eval-<tag>.json
# The Job prints its result JSON between EVAL_RESULT_BEGIN / EVAL_RESULT_END markers
# (k8s/base/jobs/eval-job.yaml); this script extracts it from the Job log.
# Then compare with the baseline: scripts/check_eval.sh --latest eval/results/eval-<tag>.json
set -euo pipefail
source "$(dirname "${BASH_SOURCE[0]}")/lib.sh"

TAG="${1:?usage: run_eval.sh <tag>}"
OUT="eval/results/eval-$TAG.json"
LOG="eval/results/eval-job-$TAG.log"
mkdir -p eval/results

kc delete job eval --ignore-not-found --wait=true
render_tag "$TAG" < k8s/base/jobs/eval-job.yaml | kc apply -f -

job_ok=1
wait_job eval "${EVAL_TIMEOUT:-3600}" || job_ok=0
kc logs job/eval > "$LOG" 2>&1 || true

sed -n '/^EVAL_RESULT_BEGIN$/,/^EVAL_RESULT_END$/p' "$LOG" | sed '1d;$d' > "$OUT"
if [ ! -s "$OUT" ] || ! grep -q '[^[:space:]]' "$OUT"; then
  rm -f "$OUT"
  tail -n 50 "$LOG" || true
  die "no result found in the eval job log ($LOG)"
fi
log "wrote $OUT"
[ "$job_ok" -eq 1 ] || die "evaluation job failed (result kept in $OUT, log in $LOG)"
