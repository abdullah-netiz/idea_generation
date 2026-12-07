#!/usr/bin/env bash
# Load locally built component images into the kind cluster so pods never pull from remote.
# Usage: scripts/kind_load.sh <tag>
set -euo pipefail
source "$(dirname "${BASH_SOURCE[0]}")/lib.sh"

TAG="${1:?usage: kind_load.sh <tag>}"
CLUSTER="${KIND_CLUSTER:-idea-validator}"

while IFS= read -r dir; do
  name="$(basename "$dir")"
  img="$(image_for "$name" "$TAG")"
  log "loading $img into kind cluster '$CLUSTER'"
  kind load docker-image "$img" --name "$CLUSTER"
done < <(discover_components)
log "loaded all component images for tag $TAG into kind '$CLUSTER'"
