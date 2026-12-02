#!/usr/bin/env bash
# Run the Alembic migration Jobs (k8s/base/jobs/migrate-*.yaml) with the given image tag.
# Usage: scripts/run_migrations.sh <tag>
# Each Job is deleted, re-created from its manifest (with __TAG__ replaced) and waited for.
set -euo pipefail
source "$(dirname "${BASH_SOURCE[0]}")/lib.sh"

TAG="${1:?usage: run_migrations.sh <tag>}"
TIMEOUT="${MIGRATION_TIMEOUT:-600}"

found=0
for f in k8s/base/jobs/migrate-*.yaml; do
  [ -f "$f" ] || continue
  found=1
  job="$(basename "$f" .yaml)"
  log "running job/$job with tag $TAG"
  kc delete job "$job" --ignore-not-found --wait=true
  render_tag "$TAG" < "$f" | kc apply -f -
  if wait_job "$job" "$TIMEOUT"; then
    log "job/$job completed"
    kc logs "job/$job" --tail=20 || true
  else
    log "job/$job FAILED; logs:"
    kc logs "job/$job" --all-containers --tail=200 || true
    exit 1
  fi
done
[ "$found" -eq 1 ] || die "no k8s/base/jobs/migrate-*.yaml found"
