#!/usr/bin/env bash
# Push every image built by build_images.sh to $REGISTRY (default ghcr.io/abdullah-netiz).
# Usage: scripts/push_images.sh <tag>
# Log in first (docker login ghcr.io), or set GHCR_USER + GHCR_TOKEN and this script logs in.
set -euo pipefail
source "$(dirname "${BASH_SOURCE[0]}")/lib.sh"

TAG="${1:?usage: push_images.sh <tag>}"
if [ -n "${GHCR_USER:-}" ] && [ -n "${GHCR_TOKEN:-}" ]; then
  printf '%s' "$GHCR_TOKEN" | docker login "${REGISTRY%%/*}" -u "$GHCR_USER" --password-stdin
fi

n=0
while IFS= read -r dir; do
  name="$(basename "$dir")"
  img="$(image_for "$name" "$TAG")"
  log "pushing $img"
  # GHCR sometimes answers a manifest upload with "denied" although the same push
  # succeeds a moment later (seen in Jenkins builds 1 and 2): retry before failing.
  for attempt in 1 2 3; do
    if docker push "$img"; then break; fi
    [ "$attempt" -lt 3 ] || die "push of $img failed 3 times"
    log "push of $img failed (attempt $attempt), retrying in $((attempt * 10)) s"
    sleep $((attempt * 10))
  done
  n=$((n + 1))
done < <(discover_components)
[ "$n" -gt 0 ] || die "nothing to push"
log "pushed $n image(s)"
