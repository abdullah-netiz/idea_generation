#!/usr/bin/env bash
# NetworkPolicy test. Only M5 (tools) may reach the internet.
# Usage: scripts/netpol_test.sh [url]   (default https://example.com)
#   verdict -> internet       must FAIL  (default-deny egress)
#   tools   -> internet       must SUCCEED (allow-tools-egress)
#   verdict -> tools /health  must SUCCEED (allow-internal, app <-> app still works)
set -euo pipefail
source "$(dirname "${BASH_SOURCE[0]}")/lib.sh"

URL="${1:-https://example.com}"
failures=0

# Prints REACHED (exit 0) or BLOCKED (exit 3); any other exit code means the exec itself failed.
try_url() { # try_url <deploy> <url>
  kc exec "deploy/$1" -- python -c "
import sys, urllib.request
try:
    with urllib.request.urlopen(sys.argv[1], timeout=8) as r:
        print('REACHED', r.status)
except Exception as e:
    print('BLOCKED', type(e).__name__, e)
    sys.exit(3)
" "$2"
}

check() { # check <deploy> <url> <expect: reach|block>
  local dep="$1" url="$2" expect="$3" out rc
  if ! has_deploy "$dep"; then
    echo "FAIL  $dep -> $url : deployment $dep not found"
    failures=$((failures + 1))
    return
  fi
  set +e
  out="$(try_url "$dep" "$url" 2>&1)"
  rc=$?
  set -e
  if { [ "$expect" = reach ] && [ "$rc" -eq 0 ]; } || { [ "$expect" = block ] && [ "$rc" -eq 3 ]; }; then
    echo "PASS  $dep -> $url : expected $expect, got: $out"
  else
    echo "FAIL  $dep -> $url : expected $expect, got (rc=$rc): $out"
    failures=$((failures + 1))
  fi
}

echo "== NetworkPolicy test in namespace $NAMESPACE =="
check verdict "$URL" block
check tools "$URL" reach
check verdict "http://tools:8000/health" reach

if [ "$failures" -eq 0 ]; then
  echo "NETPOL TEST: PASS"
else
  echo "NETPOL TEST: FAIL ($failures check(s) failed)"
  exit 1
fi
