#!/usr/bin/env bash
# Roll every existing Deployment and CronJob to $REGISTRY/idea-gen-<name>:<tag>.
# Usage: scripts/deploy.sh <tag>
#
# - Deployment <name> (container <name>) gets idea-gen-<name>:<tag> for every discovered
#   services/<name> or jobs/<name>; components without a Deployment are skipped.
# - CronJobs whose image is idea-gen-<x>:* get idea-gen-<x>:<tag>.
# - What changed is written to .deploy-state so rollback.sh can undo exactly that.
# - Waits for `kubectl rollout status` of each changed Deployment (180 s each).
set -euo pipefail
source "$(dirname "${BASH_SOURCE[0]}")/lib.sh"

TAG="${1:?usage: deploy.sh <tag>}"
STATE="$REPO_ROOT/.deploy-state"
: > "$STATE"

declare -A known=()
changed=()
while IFS= read -r dir; do
  name="$(basename "$dir")"
  known["$name"]=1
  has_deploy "$name" || { log "skip $name (no deployment)"; continue; }
  new="$(image_for "$name" "$TAG")"
  old="$(kc get deploy "$name" -o jsonpath="{.spec.template.spec.containers[?(@.name==\"$name\")].image}")"
  [ -n "$old" ] || die "deploy/$name has no container named '$name' (container name must equal app name)"
  if [ "$old" = "$new" ]; then
    log "deploy/$name already at $new"
    continue
  fi
  # every container / initContainer running this component's image (e.g. kb's copy-models)
  args=()
  while IFS=' ' read -r cname cimg; do
    [ -n "${cname:-}" ] || continue
    if [ "${cimg%:*}" = "${old%:*}" ]; then args+=("$cname=$new"); fi
  done < <(kc get deploy "$name" -o jsonpath='{range .spec.template.spec.initContainers[*]}{.name}{" "}{.image}{"\n"}{end}{range .spec.template.spec.containers[*]}{.name}{" "}{.image}{"\n"}{end}')
  log "deploy/$name: $old -> $new (${args[*]%%=*})"
  printf 'deploy %s %s\n' "$name" "$old" >> "$STATE"
  kc set image "deploy/$name" "${args[@]}"
  changed+=("$name")
done < <(discover_components)

# CronJobs (scouts, ingestion, analyst-cluster, drift, ...)
while IFS=' ' read -r cj img; do
  [ -n "${cj:-}" ] || continue
  case "$img" in */idea-gen-*:*) ;; *) continue ;; esac
  repo="${img%:*}"
  comp="${repo##*/idea-gen-}"
  [ -n "${known[$comp]:-}" ] || continue
  new="$(image_for "$comp" "$TAG")"
  [ "$img" = "$new" ] && continue
  log "cronjob/$cj: $img -> $new"
  printf 'cronjob %s %s\n' "$cj" "$img" >> "$STATE"
  kc patch cronjob "$cj" --type=json \
    -p "[{\"op\":\"replace\",\"path\":\"/spec/jobTemplate/spec/template/spec/containers/0/image\",\"value\":\"$new\"}]"
done < <(kc get cronjob -o jsonpath='{range .items[*]}{.metadata.name}{" "}{.spec.jobTemplate.spec.template.spec.containers[0].image}{"\n"}{end}' 2>/dev/null || true)

failed=()
for name in "${changed[@]}"; do
  if ! kc rollout status "deploy/$name" --timeout=180s; then
    failed+=("$name")
  fi
done

if [ "${#failed[@]}" -gt 0 ]; then
  log "rollout FAILED for: ${failed[*]} (run scripts/rollback.sh)"
  kc get pods -o wide || true
  exit 1
fi
log "deployed tag $TAG (${#changed[@]} deployment(s) changed); state in .deploy-state"
