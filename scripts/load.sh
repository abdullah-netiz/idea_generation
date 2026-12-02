#!/usr/bin/env bash
# Load test used to size requests/limits.
# Usage: N=20 C=5 scripts/load.sh
#   With deploy/gateway: N validate runs (C concurrent) through the public API.
#   Without gateway (Part A only): N POST /verdict calls to M11 with a fixture.
# Meanwhile `kubectl top pods` is sampled every ${SAMPLE_EVERY:-10}s into
# eval/results/kubectl_top.csv (timestamp,pod,cpu_millicores,memory_mib).
set -euo pipefail
source "$(dirname "${BASH_SOURCE[0]}")/lib.sh"

N="${N:-20}"
C="${C:-5}"
SAMPLE_EVERY="${SAMPLE_EVERY:-10}"
OUT_DIR="eval/results"
CSV="$OUT_DIR/kubectl_top.csv"
mkdir -p "$OUT_DIR"

PROBE="$(probe_target)" || die "no deployment to run the load generator from"
mode=verdict
if has_deploy gateway; then mode=gateway; fi
log "load: mode=$mode N=$N C=$C from $PROBE; sampling to $CSV"

echo "timestamp,pod,cpu_millicores,memory_mib" > "$CSV"
sampler() {
  while true; do
    ts="$(date -u +%Y-%m-%dT%H:%M:%SZ)"
    kc top pods --no-headers 2>/dev/null | while read -r pod cpu mem _rest; do
      cpu="${cpu%m}"
      case "$mem" in
        *Gi) mem="$(( ${mem%Gi} * 1024 ))" ;;
        *Mi) mem="${mem%Mi}" ;;
        *Ki) mem="$(( ${mem%Ki} / 1024 ))" ;;
      esac
      echo "$ts,$pod,$cpu,$mem" >> "$CSV"
    done || true
    sleep "$SAMPLE_EVERY"
  done
}
sampler &
SAMPLER_PID=$!
trap 'kill "$SAMPLER_PID" 2>/dev/null || true' EXIT

fixture="$(verdict_fixture_json | tr -d '\n')"
set +e
{
  gateway_client_py
  cat <<'PY'
import statistics
import sys
from concurrent.futures import ThreadPoolExecutor

mode, n, c, fixture = sys.argv[1], int(sys.argv[2]), int(sys.argv[3]), json.loads(sys.argv[4])


def one(i):
    t0 = time.time()
    try:
        if mode == "gateway":
            v = validate_once("http://gateway:8000", timeout_s=600)
        else:
            body = dict(fixture, run_id="load-%d" % i)
            st, resp = http("POST", "http://verdict:8000/verdict", body)
            v = find_verdict(resp) if st == 200 else None
            if not v:
                raise RuntimeError("status %s: %s" % (st, str(resp)[:200]))
        return True, time.time() - t0, v
    except Exception as e:
        print("run %d failed: %s" % (i, e), flush=True)
        return False, time.time() - t0, None


with ThreadPoolExecutor(max_workers=c) as ex:
    results = list(ex.map(one, range(n)))
lat = sorted(r[1] for r in results if r[0])
ok = len(lat)
summary = {"mode": mode, "runs": n, "concurrency": c, "ok": ok, "failed": n - ok}
if lat:
    summary.update(p50_s=round(statistics.median(lat), 3),
                   p95_s=round(lat[min(len(lat) - 1, int(0.95 * len(lat)))], 3),
                   max_s=round(lat[-1], 3))
print("LOAD_SUMMARY " + json.dumps(summary), flush=True)
sys.exit(0 if ok == n else 1)
PY
} | kc exec -i "$PROBE" -- python - "$mode" "$N" "$C" "$fixture" | tee "$OUT_DIR/load_output.txt"
rc=${PIPESTATUS[1]}
set -e

# one final sample after the load
sleep "$SAMPLE_EVERY"
kill "$SAMPLER_PID" 2>/dev/null || true
grep '^LOAD_SUMMARY ' "$OUT_DIR/load_output.txt" | sed 's/^LOAD_SUMMARY //' > "$OUT_DIR/load_summary.json" || true
log "samples: $(($(wc -l < "$CSV") - 1)) rows in $CSV; summary in $OUT_DIR/load_summary.json"
echo "Per-pod peak (cpu m, mem Mi):"
awk -F, 'NR>1 { if ($3>c[$2]) c[$2]=$3; if ($4>m[$2]) m[$2]=$4 } END { for (p in c) printf "  %-45s %6d %6d\n", p, c[p], m[p] }' "$CSV" | sort
exit "$rc"
