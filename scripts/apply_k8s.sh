#!/usr/bin/env bash
# Apply k8s/overlays/local WITHOUT changing the image of anything already running.
# Usage: scripts/apply_k8s.sh [tag]   (tag used only for workloads that do not exist yet; default dev)
#
# Why: the manifests carry a placeholder tag. A plain `kubectl apply -k` would roll every
# Deployment back to that placeholder and pollute the rollout history used by rollback.sh.
# Image changes are done only by deploy.sh (kubectl set image), so `rollout undo` is exact.
set -euo pipefail
source "$(dirname "${BASH_SOURCE[0]}")/lib.sh"

TAG="${1:-dev}"
OVERLAY="${OVERLAY:-k8s/overlays/local}"

bash scripts/sync_k8s_config.sh

kubectl get namespace "$NAMESPACE" >/dev/null 2>&1 \
  || kubectl create namespace "$NAMESPACE"

# repo -> image currently running (from Deployments and CronJobs)
declare -A current=()
while IFS= read -r img; do
  [ -n "$img" ] || continue
  case "$img" in */idea-gen-*:*) current["${img%:*}"]="$img" ;; esac
done < <(
  kc get deploy -o jsonpath='{range .items[*]}{range .spec.template.spec.containers[*]}{.image}{"\n"}{end}{end}' 2>/dev/null || true
  kc get cronjob -o jsonpath='{range .items[*]}{range .spec.jobTemplate.spec.template.spec.containers[*]}{.image}{"\n"}{end}{end}' 2>/dev/null || true
)

sed_args=(-e "s#${MANIFEST_REGISTRY}/idea-gen-#${REGISTRY}/idea-gen-#g")
for repo in "${!current[@]}"; do
  sed_args+=(-e "s#${repo}:[A-Za-z0-9._-]*#${current[$repo]}#g")
done

rendered="$(mktemp)"
trap 'rm -f "$rendered"' EXIT
kubectl kustomize "$OVERLAY" > "$rendered"

# 1) keep running images; 2) everything still on the placeholder tag gets $TAG
sed "${sed_args[@]}" "$rendered" \
  | sed -E "s#(${REGISTRY}/idea-gen-[a-z0-9-]+):dev([\"'[:space:]]|\$)#\1:${TAG}\2#g" \
  | kubectl apply -f -

log "applied $OVERLAY to namespace $NAMESPACE"
