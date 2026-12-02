#!/usr/bin/env bash
# Kustomize may not read files outside its root, so config/*.yaml is copied into
# k8s/base/config/files/ before every `kubectl kustomize` / `kubectl apply -k`.
# CI, Jenkins, deploy and the Makefile run this first. The copies are git-ignored.
set -euo pipefail
source "$(dirname "${BASH_SOURCE[0]}")/lib.sh"

dest="k8s/base/config/files"
mkdir -p "$dest"
n=0
for f in config/*.yaml; do
  [ -f "$f" ] || continue
  cp "$f" "$dest/$(basename "$f")"
  n=$((n + 1))
done
[ "$n" -gt 0 ] || die "no config/*.yaml files found"
log "copied $n config file(s) to $dest"
