#!/usr/bin/env bash
# Start a local cluster for the project (Calico CNI so NetworkPolicies are enforced).
# Usage: scripts/minikube_up.sh
# Extra minikube flags can be passed via MINIKUBE_FLAGS, e.g.
#   MINIKUBE_FLAGS="--apiserver-names=host.docker.internal" (Jenkins in Docker, see jenkins/README.md)
set -euo pipefail
source "$(dirname "${BASH_SOURCE[0]}")/lib.sh"

if minikube status >/dev/null 2>&1; then
  log "minikube already running"
elif minikube profile list -o json 2>/dev/null | grep -q '"Name":"minikube"'; then
  # Existing profile: resume with its configured CPU/memory/CNI settings.
  # shellcheck disable=SC2086
  minikube start ${MINIKUBE_FLAGS:-}
else
  mem_total_mb="$(awk '/MemTotal/ {printf "%d", $2/1024}' /proc/meminfo 2>/dev/null || echo 8192)"
  default_mem=$(( mem_total_mb >= 9000 ? 8192 : (mem_total_mb * 3 / 4) ))
  # shellcheck disable=SC2086
  minikube start --cni=calico --cpus="${MINIKUBE_CPUS:-4}" --memory="${MINIKUBE_MEMORY:-$default_mem}" --disk-size=40g ${MINIKUBE_FLAGS:-}
fi
minikube addons enable ingress
minikube addons enable metrics-server

kubectl create namespace "$NAMESPACE" --dry-run=client -o yaml | kubectl apply -f -

if kubectl -n "$NAMESPACE" get secret app-secrets >/dev/null 2>&1; then
  log "secret app-secrets exists"
else
  cat <<MSG

------------------------------------------------------------------------------
HUMAN STEP: create the Secret app-secrets from your local .env (never commit it):

  kubectl -n $NAMESPACE create secret generic app-secrets \
    --from-env-file=<(grep -E '^(POSTGRES_PASSWORD|KB_DB_PASSWORD|JWT_SECRET|HOSTED_LLM_API_KEY|GITHUB_TOKEN|PRODUCTHUNT_TOKEN|REDDIT_CLIENT_ID|REDDIT_CLIENT_SECRET)=' .env)

Keys: POSTGRES_PASSWORD KB_DB_PASSWORD JWT_SECRET HOSTED_LLM_API_KEY GITHUB_TOKEN
      PRODUCTHUNT_TOKEN REDDIT_CLIENT_ID REDDIT_CLIENT_SECRET
POSTGRES_PASSWORD and KB_DB_PASSWORD must be non-empty; the others may be empty.

If ghcr.io packages are private, also create the pull secret:
  kubectl -n $NAMESPACE create secret docker-registry ghcr-pull \
    --docker-server=ghcr.io --docker-username=<github-user> --docker-password=<read:packages token>
------------------------------------------------------------------------------
MSG
fi
log "cluster ready. Next: make k8s-up (or scripts/apply_k8s.sh <tag> && scripts/run_migrations.sh <tag>)"
