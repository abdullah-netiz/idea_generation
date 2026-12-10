#!/usr/bin/env bash
# Bring the local rootless kind cluster and the host Ollama back after a laptop reboot.
# Usage: scripts/local_recover.sh
#
# Each step is safe to repeat and only acts when something is actually broken:
#   1. Ollama + its Unix-socket bridge (systemd user units; not reboot-persistent).
#   2. containerd inside the kind node: restarted (with the kubelet) if it does not answer.
#   3. Pods left in "Unknown" by the restart, and pods whose init container crash-loops
#      (kb's copy-models cannot overwrite files left in the old pod's emptyDir): recreated.
#   4. Stale hostPort DNAT rules that still point at a dead ingress pod: removed. They come
#      first in CNI-HOSTPORT-DNAT and make localhost:8080 answer with an empty reply.
#   5. Ingress check + a warning when fs.inotify.max_user_instances is too low for
#      ingress-nginx ("too many open files"; raising it needs sudo).
# Env: OLLAMA_BIND (default 0.0.0.0:11434; 127.0.0.1:11434 is enough for the bridge and does
# not expose the unauthenticated API to the LAN), KIND_NODE, DOCKER_HOST.
set -euo pipefail
source "$(dirname "${BASH_SOURCE[0]}")/lib.sh"

export DOCKER_HOST="${DOCKER_HOST:-unix:///run/user/$(id -u)/docker.sock}"
NODE="${KIND_NODE:-idea-validator-control-plane}"
OLLAMA_HOME="${OLLAMA_HOME:-$HOME/ollama}"
OLLAMA_BIND="${OLLAMA_BIND:-0.0.0.0:11434}"
node() { docker exec "$NODE" "$@"; }

# 1. Ollama and the bridge --------------------------------------------------------------
if [ -x "$OLLAMA_HOME/bin/ollama" ]; then
  if ! systemctl --user is-active -q ollama; then
    systemctl --user reset-failed ollama 2>/dev/null || true
    systemd-run --user --unit=ollama \
      --setenv=OLLAMA_HOST="$OLLAMA_BIND" --setenv=OLLAMA_MODELS="$OLLAMA_HOME/models" \
      --setenv=OLLAMA_KEEP_ALIVE=24h --setenv=OLLAMA_NUM_PARALLEL=4 \
      --setenv=LD_LIBRARY_PATH="$OLLAMA_HOME/lib/ollama" "$OLLAMA_HOME/bin/ollama" serve
    log "started ollama on $OLLAMA_BIND"
  fi
  if ! systemctl --user is-active -q ollama-sock; then
    systemctl --user reset-failed ollama-sock 2>/dev/null || true
    mkdir -p "$OLLAMA_HOME/run"
    systemd-run --user --unit=ollama-sock /usr/bin/socat \
      "UNIX-LISTEN:$OLLAMA_HOME/run/ollama.sock,fork,unlink-early,mode=600" TCP:127.0.0.1:11434
    log "started ollama socket bridge"
    docker restart ollama-proxy >/dev/null 2>&1 || log "WARN: container ollama-proxy not found (see docs/ollama-local.md)"
  fi
  for _ in $(seq 1 30); do curl -sf -m 2 http://127.0.0.1:11434/api/version >/dev/null && break; sleep 1; done
  if node curl -sf -m 5 http://172.18.0.100:11434/api/version >/dev/null; then
    log "ollama reachable from the kind node"
  else
    log "WARN: ollama not reachable from the kind node at 172.18.0.100:11434"
  fi
else
  log "skip ollama: $OLLAMA_HOME/bin/ollama not found"
fi

# 2. containerd in the kind node --------------------------------------------------------
docker inspect -f '{{.State.Running}}' "$NODE" 2>/dev/null | grep -q true || docker start "$NODE" >/dev/null
if ! node timeout 15 crictl info >/dev/null 2>&1; then
  log "containerd in $NODE does not answer: restarting containerd and kubelet"
  node systemctl restart containerd
  node systemctl restart kubelet
fi
log "waiting for node Ready"
kubectl wait --for=condition=Ready "node/$NODE" --timeout=300s >/dev/null

# 3. pods the restart left behind -----------------------------------------------------------
sleep 20
stuck="$(kubectl get pods -A --no-headers 2>/dev/null \
  | awk '$4=="Unknown" || $4 ~ /^Init:(CrashLoopBackOff|Error)/ {print $1"/"$2}')"
for p in $stuck; do
  log "recreating pod $p"
  kubectl -n "${p%%/*}" delete pod "${p#*/}" --wait=false >/dev/null || true
done

# 4. stale hostPort rules --------------------------------------------------------------------
removed=0
while IFS= read -r rule; do
  [ -n "$rule" ] || continue
  id="$(printf '%s' "$rule" | sed -n 's/.*id: \\"\([0-9a-f]*\)\\".*/\1/p')"
  [ -n "$id" ] || continue
  state="$(node crictl inspectp -o go-template --template '{{.status.state}}' "$id" 2>/dev/null || true)"
  if [ "$state" != "SANDBOX_READY" ]; then
    # iptables-save quotes the comment for the shell, so eval re-reads it exactly
    eval "node iptables -t nat ${rule/-A /-D }"
    removed=$((removed + 1))
  fi
done < <(node iptables-save -t nat | grep '^-A CNI-HOSTPORT-DNAT ' || true)
[ "$removed" -eq 0 ] || log "removed $removed stale hostPort rule(s)"

# 5. ingress -----------------------------------------------------------------------------------
limit="$(cat /proc/sys/fs/inotify/max_user_instances)"
if [ "$limit" -lt 512 ]; then
  log "WARN: fs.inotify.max_user_instances=$limit; ingress-nginx may fail with 'too many open files'."
  log "      fix (needs sudo): sudo sysctl -w fs.inotify.max_user_instances=512"
fi
kubectl -n ingress-nginx wait --for=condition=Ready pod -l app.kubernetes.io/component=controller \
  --timeout=300s >/dev/null || log "WARN: ingress-nginx is not ready"
log "waiting for the app deployments"
kc wait --for=condition=Available deploy --all --timeout=600s >/dev/null || log "WARN: some deployments are not available"
ui="$(curl -s -o /dev/null -w '%{http_code}' -m 10 http://localhost:8080/ || true)"
api="$(curl -s -o /dev/null -w '%{http_code}' -m 10 http://localhost:8080/api/health || true)"
log "http://localhost:8080/ -> $ui, /api/health -> $api"
[ "$ui" = 200 ] && [ "$api" = 200 ]
