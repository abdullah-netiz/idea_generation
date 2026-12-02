#!/usr/bin/env bash
# Undo the last deploy.sh.
# Usage: scripts/rollback.sh [--all]
# With .deploy-state (written by deploy.sh): `rollout undo` the Deployments it changed and put
# the CronJobs back on their previous image. Without it (or with --all): `rollout undo` every
# tier=app Deployment.
set -euo pipefail
source "$(dirname "${BASH_SOURCE[0]}")/lib.sh"

STATE="$REPO_ROOT/.deploy-state"
deploys=()

if [ "${1:-}" != "--all" ] && [ -s "$STATE" ]; then
  while IFS=' ' read -r kind name old; do
    case "$kind" in
      deploy)
        log "rollout undo deploy/$name (was $old)"
        kc rollout undo "deploy/$name"
        deploys+=("$name")
        ;;
      cronjob)
        log "cronjob/$name -> $old"
        kc patch cronjob "$name" --type=json \
          -p "[{\"op\":\"replace\",\"path\":\"/spec/jobTemplate/spec/template/spec/containers/0/image\",\"value\":\"$old\"}]"
        ;;
    esac
  done < "$STATE"
  mv "$STATE" "$STATE.rolledback"
else
  log "no .deploy-state: rolling back every tier=app deployment"
  while IFS= read -r name; do
    [ -n "$name" ] || continue
    kc rollout undo "deploy/$name" || log "nothing to undo for deploy/$name"
    deploys+=("$name")
  done < <(kc get deploy -l tier=app -o jsonpath='{range .items[*]}{.metadata.name}{"\n"}{end}')
fi

rc=0
for name in "${deploys[@]}"; do
  kc rollout status "deploy/$name" --timeout=180s || rc=1
done
[ "$rc" -eq 0 ] && log "rollback finished" || log "rollback finished with errors"
exit "$rc"
