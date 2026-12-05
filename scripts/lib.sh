#!/usr/bin/env bash
# Shared helpers for scripts/*.sh. Source it, do not run it:
#   source "$(dirname "$0")/lib.sh"
# Every script works from the repository root, whatever the caller's cwd is.

REPO_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$REPO_ROOT"

REGISTRY="${REGISTRY:-ghcr.io/abdullah-netiz}"
NAMESPACE="${NAMESPACE:-idea-validator}"
# Registry written in the k8s manifests; scripts replace it with $REGISTRY when they differ.
MANIFEST_REGISTRY="ghcr.io/abdullah-netiz"

log() { printf '[%s] %s\n' "$(date +%H:%M:%S)" "$*" >&2; }
die() { log "ERROR: $*"; exit 1; }

# Prints one component directory per line (services/<name> or jobs/<name>) that has a
# Dockerfile. services/_template is skipped. New Part B folders are picked up automatically.
discover_components() {
  local d
  for d in services/*/ jobs/*/; do
    d="${d%/}"
    [ -f "$d/Dockerfile" ] || continue
    [ "$(basename "$d")" = "_template" ] && continue
    printf '%s\n' "$d"
  done
}

image_for() { # image_for <name> <tag>
  printf '%s/idea-gen-%s:%s\n' "$REGISTRY" "$1" "$2"
}

kc() { kubectl -n "$NAMESPACE" "$@"; }

has_deploy() { kc get deploy "$1" >/dev/null 2>&1; }

# Replace the default registry in a manifest stream with $REGISTRY and __TAG__ with the tag.
render_tag() { # render_tag <tag>  (stdin -> stdout)
  sed -e "s#${MANIFEST_REGISTRY}/idea-gen-#${REGISTRY}/idea-gen-#g" -e "s#__TAG__#$1#g"
}

# Wait until a Job completes (exit 0) or fails / times out (exit 1).
wait_job() { # wait_job <name> <timeout_seconds>
  local name="$1" timeout="${2:-600}" waited=0 ok failed
  while [ "$waited" -lt "$timeout" ]; do
    ok="$(kc get job "$name" -o jsonpath='{.status.conditions[?(@.type=="Complete")].status}' 2>/dev/null || true)"
    failed="$(kc get job "$name" -o jsonpath='{.status.conditions[?(@.type=="Failed")].status}' 2>/dev/null || true)"
    if [ "$ok" = "True" ]; then return 0; fi
    if [ "$failed" = "True" ]; then return 1; fi
    sleep 5
    waited=$((waited + 5))
  done
  log "timeout after ${timeout}s waiting for job/$name"
  return 1
}

# A pod (as deploy/<name>) used to run in-cluster HTTP checks with python's urllib.
# It must be tier=app so the NetworkPolicies let it reach every service.
probe_target() {
  local d
  for d in ${PROBE_DEPLOY:-agentops verdict profile kb}; do
    if has_deploy "$d"; then printf 'deploy/%s\n' "$d"; return 0; fi
  done
  return 1
}

# A valid M11 VerdictRequest (worked example of Project section 5.4: portfolio, 70.5 -> GO).
verdict_fixture_json() {
  cat <<'JSON'
{"idea_id": "smoke-idea", "version": 1, "run_id": "smoke-run",
 "profile": {"user_id": "smoke-user", "skills": ["python", "react"], "hours_per_week": 10,
             "weeks_available": 12, "team_size": 1, "compute": "laptop", "goal": "portfolio",
             "interests": ["developer tools"], "profile_version": 1},
 "scores": [
  {"dimension": "demand_pain", "score": 3.5, "confidence": 0.8, "evidence_ids": ["card_smoke01#c0"], "rubric_version": "r1", "model": "fixture"},
  {"dimension": "competition", "score": 2.0, "confidence": 0.8, "evidence_ids": ["card_smoke01#c0"], "rubric_version": "r1", "model": "fixture"},
  {"dimension": "differentiation", "score": 3.0, "confidence": 0.8, "evidence_ids": ["card_smoke01#c0"], "rubric_version": "r1", "model": "fixture"},
  {"dimension": "feasibility", "score": 4.0, "confidence": 0.8, "evidence_ids": ["card_smoke01#c0"], "rubric_version": "r1", "model": "fixture", "estimated_hours": 80},
  {"dimension": "risk", "score": 3.5, "confidence": 0.8, "evidence_ids": ["card_smoke01#c0"], "rubric_version": "r1", "model": "fixture"},
  {"dimension": "learning", "score": 4.5, "confidence": 0.8, "evidence_ids": ["card_smoke01#c0"], "rubric_version": "r1", "model": "fixture"}
 ],
 "n_sources": 5, "n_platforms": 3}
JSON
}

# Python (stdlib only) with http(), find_verdict() and validate_once(base) -> verdict label.
# validate_once runs one validate run through the Part B gateway; used by smoke_test.sh/load.sh.
# Part B: adjust the paths/fields here if the gateway API changes.
gateway_client_py() {
  cat <<'PY'
import json, os, time, uuid, urllib.error, urllib.request

LABELS = {"GO", "PIVOT", "NO-GO", "INSUFFICIENT_EVIDENCE"}


def http(method, url, body=None, token=None, timeout=30):
    data = None if body is None else json.dumps(body).encode()
    req = urllib.request.Request(url, data=data, method=method)
    req.add_header("Content-Type", "application/json")
    if token:
        req.add_header("Authorization", "Bearer " + token)
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            raw = r.read().decode() or "null"
            return r.status, json.loads(raw)
    except urllib.error.HTTPError as e:
        raw = e.read().decode(errors="replace")
        try:
            return e.code, json.loads(raw)
        except ValueError:
            return e.code, raw


def find_verdict(obj):
    if isinstance(obj, dict):
        v = obj.get("verdict")
        if isinstance(v, str) and v in LABELS:
            return v
        for x in obj.values():
            found = find_verdict(x)
            if found:
                return found
    elif isinstance(obj, list):
        for x in obj:
            found = find_verdict(x)
            if found:
                return found
    return None


def validate_once(base, timeout_s=None):
    timeout_s = timeout_s or int(os.environ.get("SMOKE_TIMEOUT", "300"))
    email = "smoke-%s@example.com" % uuid.uuid4().hex[:10]
    password = "smoke-" + uuid.uuid4().hex
    http("POST", base + "/auth/register", {"email": email, "password": password})
    st, tok = http("POST", base + "/auth/login", {"email": email, "password": password})
    if st >= 300 or not isinstance(tok, dict):
        raise RuntimeError("login failed: %s %s" % (st, tok))
    token = tok.get("access_token") or tok.get("token")
    profile = {"skills": ["python", "react"], "hours_per_week": 10, "weeks_available": 12,
               "team_size": 1, "compute": "laptop", "goal": "portfolio",
               "interests": ["developer tools"]}
    st, body = http("PUT", base + "/profile", profile, token)
    if st >= 300:
        raise RuntimeError("profile update failed: %s %s" % (st, body))
    idea = {"title": "CSV export doctor",
            "text": "A small web tool that finds why large CSV exports from SaaS dashboards "
                    "are slow or broken and suggests fixes for the export settings."}
    st, body = http("POST", base + "/validate", idea, token, timeout=60)
    if st >= 300 or not isinstance(body, dict) or "run_id" not in body:
        raise RuntimeError("validate failed: %s %s" % (st, body))
    run_id = body["run_id"]
    deadline = time.time() + timeout_s
    while time.time() < deadline:
        st, run = http("GET", base + "/runs/" + run_id, token=token)
        if st == 200 and isinstance(run, dict):
            status = run.get("status")
            if status == "waiting_user":
                http("POST", base + "/runs/%s/approve" % run_id, {"decision": "approve"}, token)
            if status in ("done", "failed", "stopped"):
                v = find_verdict(run.get("result"))
                if status == "done" and v:
                    return v
                raise RuntimeError("run %s ended %s: %s" % (run_id, status, str(run)[:500]))
        time.sleep(3)
    raise RuntimeError("run %s did not finish in %ss" % (run_id, timeout_s))
PY
}
