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
  docker push "$img"
  n=$((n + 1))
done < <(discover_components)
[ "$n" -gt 0 ] || die "nothing to push"
log "pushed $n image(s)"
