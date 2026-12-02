#!/usr/bin/env bash
# Post-deploy smoke test, run from inside the cluster (NetworkPolicies allow tier=app -> app).
# Usage: scripts/smoke_test.sh
#   1. every Deployment in the namespace is Available;
#   2. GET /ready on every tier=app Service with port 8000 that has a Deployment;
#   3. M11 POST /verdict with a fixture returns a verdict;
#   4. if deploy/gateway exists: one validate run through the public API ends with a verdict.
# Exits non-zero on any failure.
set -euo pipefail
source "$(dirname "${BASH_SOURCE[0]}")/lib.sh"

kc wait --for=condition=available deploy --all --timeout="${SMOKE_WAIT:-180s}"

PROBE="$(probe_target)" || die "no deployment to run checks from (need agentops, verdict, profile or kb)"
log "running in-cluster checks from $PROBE"

# Services on port 8000 (ui uses 80 -> 8080 and is covered by the availability check).
targets=()
while IFS=' ' read -r svc port; do
  [ -n "${svc:-}" ] || continue
  [ "$port" = "8000" ] || continue
  if has_deploy "$svc"; then targets+=("$svc"); fi
done < <(kc get svc -l tier=app -o jsonpath='{range .items[*]}{.metadata.name}{" "}{.spec.ports[0].port}{"\n"}{end}')
[ "${#targets[@]}" -gt 0 ] || die "no tier=app services found"

with_gateway=0
if has_deploy gateway; then with_gateway=1; fi
has_verdict=0
if has_deploy verdict; then has_verdict=1; fi
target_csv="$(IFS=,; echo "${targets[*]}")"
fixture="$(verdict_fixture_json | tr -d '\n')"

{
  gateway_client_py
  cat <<'PY'
import sys
import urllib.request

targets = sys.argv[1].split(",")
with_gateway = sys.argv[2] == "1"
has_verdict = sys.argv[3] == "1"
fixture = json.loads(sys.argv[4])
failures = 0
for name in targets:
    try:
        with urllib.request.urlopen("http://%s:8000/ready" % name, timeout=10) as r:
            print("PASS  %-14s /ready %s" % (name, r.status))
    except Exception as e:
        print("FAIL  %-14s /ready %s" % (name, e))
        failures += 1
if has_verdict:
    try:
        st, body = http("POST", "http://verdict:8000/verdict", fixture)
        if st == 200 and find_verdict(body):
            print("PASS  verdict        POST /verdict -> %s score=%s" % (body["verdict"], body.get("score")))
        else:
            print("FAIL  verdict        POST /verdict -> %s %s" % (st, str(body)[:300]))
            failures += 1
    except Exception as e:
        print("FAIL  verdict        POST /verdict %s" % e)
        failures += 1
if with_gateway:
    try:
        print("PASS  gateway        validate run -> %s" % validate_once("http://gateway:8000"))
    except Exception as e:
        print("FAIL  gateway        validate run: %s" % e)
        failures += 1
print("SMOKE %s (%d failure(s))" % ("PASSED" if failures == 0 else "FAILED", failures))
sys.exit(1 if failures else 0)
PY
} | kc exec -i "$PROBE" -- python - "$target_csv" "$with_gateway" "$has_verdict" "$fixture"
