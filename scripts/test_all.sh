#!/usr/bin/env bash
# Run every test suite: each libs/*, services/*, jobs/* folder with a pytest.ini
# (`pytest -q` inside the folder), then eval/retrieval and tests/behaviour.
# Usage: scripts/test_all.sh [--install]
#   --install  create a venv (VENV_DIR, default /tmp/idea-gen-venv) and install
#              requirements-dev.txt + libs + each folder's requirements before its tests
#              (used by Jenkins inside a python:3.12 container).
# DB tests run only when TEST_DATABASE_URL / TEST_KB_DATABASE_URL are set.
# Exits non-zero if any suite fails.
set -euo pipefail
source "$(dirname "${BASH_SOURCE[0]}")/lib.sh"

INSTALL=0
[ "${1:-}" = "--install" ] && INSTALL=1
export TRACE_SINK="${TRACE_SINK:-stdout}"

pipi() { python -m pip install --disable-pip-version-check -q "$@"; }

if [ "$INSTALL" = 1 ]; then
  VENV_DIR="${VENV_DIR:-/tmp/idea-gen-venv}"
  [ -x "$VENV_DIR/bin/python" ] || python3 -m venv "$VENV_DIR"
  # shellcheck disable=SC1091
  source "$VENV_DIR/bin/activate"
  pipi -r requirements-dev.txt ./libs/contracts ./libs/common
fi

passed=()
failed=()

run_suite() { # run_suite <dir>
  local d="$1" rc
  if [ "$INSTALL" = 1 ]; then
    for r in "$d/requirements.txt" "$d/requirements-test.txt"; do
      if [ -f "$r" ]; then pipi -r "$r" || { failed+=("$d (pip install)"); return; }; fi
    done
  fi
  log "pytest $d"
  set +e
  if [ -f "$d/pytest.ini" ]; then
    (cd "$d" && python -m pytest -q)
  else
    python -m pytest -q "$d"
  fi
  rc=$?
  set -e
  # 5 = no tests collected: not a failure
  if [ "$rc" -eq 0 ] || [ "$rc" -eq 5 ]; then passed+=("$d"); else failed+=("$d"); fi
}

for d in libs/*/ services/*/ jobs/*/; do
  d="${d%/}"
  [ -f "$d/pytest.ini" ] || continue
  run_suite "$d"
done
for d in eval/retrieval tests/behaviour; do
  [ -d "$d" ] || continue
  run_suite "$d"
done

echo
echo "passed (${#passed[@]}): ${passed[*]:-}"
if [ "${#failed[@]}" -gt 0 ]; then
  echo "FAILED (${#failed[@]}): ${failed[*]}"
  exit 1
fi
echo "ALL TESTS PASSED"
