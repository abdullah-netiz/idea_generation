#!/usr/bin/env bash
# Start a local kind cluster with Calico CNI (so NetworkPolicies are enforced) and nginx ingress.
# Lighter alternative to minikube (per Project Guide §4.3: kind, minikube, or k3d).
# Usage: scripts/kind_up.sh
set -euo pipefail
source "$(dirname "${BASH_SOURCE[0]}")/lib.sh"

CLUSTER="${KIND_CLUSTER:-idea-validator}"
CALICO_TAG="${CALICO_TAG:-v3.33.1}"

if kind get clusters 2>/dev/null | grep -qx "$CLUSTER"; then
  log "kind cluster '$CLUSTER' already exists"
else
  log "creating kind cluster '$CLUSTER' (disableDefaultCNI for Calico NetworkPolicy)"
  kind create cluster --name "$CLUSTER" --config - <<YAML
kind: Cluster
apiVersion: kind.x-k8s.io/v1alpha4
nodes:
  - role: control-plane
    kubeadmConfigPatches:
      - |
        kind: InitConfiguration
        nodeRegistration:
          kubeletExtraArgs:
            node-labels: "ingress-ready=true"
    extraPortMappings:
      - containerPort: 80
        hostPort: 8080
        protocol: TCP
      - containerPort: 443
        hostPort: 8443
        protocol: TCP
networking:
  disableDefaultCNI: true
  podSubnet: "192.168.0.0/16"
YAML
fi

kubectl config use-context "kind-${CLUSTER}" >/dev/null
log "installing Calico ($CALICO_TAG) and ingress-nginx for kind"
kubectl apply -f "https://raw.githubusercontent.com/projectcalico/calico/${CALICO_TAG}/manifests/calico.yaml"
kubectl -n kube-system rollout status daemonset/calico-node --timeout=240s
kubectl apply -f "https://raw.githubusercontent.com/kubernetes/ingress-nginx/main/deploy/static/provider/kind/deploy.yaml"
kubectl create namespace "$NAMESPACE" --dry-run=client -o yaml | kubectl apply -f -

if kubectl -n "$NAMESPACE" get secret app-secrets >/dev/null 2>&1; then
  log "secret app-secrets exists"
else
  cat <<MSG

------------------------------------------------------------------------------
HUMAN STEP: create the Secret app-secrets from your local .env (never commit it):

  kubectl -n $NAMESPACE create secret generic app-secrets \\
    --from-env-file=<(grep -E '^(POSTGRES_PASSWORD|KB_DB_PASSWORD|JWT_SECRET|HOSTED_LLM_API_KEY|GITHUB_TOKEN|PRODUCTHUNT_TOKEN|REDDIT_CLIENT_ID|REDDIT_CLIENT_SECRET)=' .env)
------------------------------------------------------------------------------
MSG
fi
log "kind cluster '$CLUSTER' ready. Next: scripts/build_images.sh <tag> && scripts/kind_load.sh <tag> && scripts/apply_k8s.sh <tag> && scripts/run_migrations.sh <tag>"
