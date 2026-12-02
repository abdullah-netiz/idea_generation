#!/usr/bin/env bash
# Build one image per services/*/Dockerfile and jobs/*/Dockerfile (services/_template skipped).
# Usage: scripts/build_images.sh <tag>
# Tags each image as idea-gen-<name>:<tag> and $REGISTRY/idea-gen-<name>:<tag>.
set -euo pipefail
source "$(dirname "${BASH_SOURCE[0]}")/lib.sh"

TAG="${1:?usage: build_images.sh <tag>}"
built=()
while IFS= read -r dir; do
  name="$(basename "$dir")"
  log "building idea-gen-$name:$TAG from $dir/Dockerfile"
  docker build \
    -f "$dir/Dockerfile" \
    --build-arg "SERVICE=$name" \
    --build-arg "GIT_SHA=$TAG" \
    -t "idea-gen-$name:$TAG" \
    -t "$(image_for "$name" "$TAG")" \
    .
  built+=("$name")
done < <(discover_components)

[ "${#built[@]}" -gt 0 ] || die "no services/*/Dockerfile or jobs/*/Dockerfile found"
log "built ${#built[@]} image(s): ${built[*]}"
