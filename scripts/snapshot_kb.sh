#!/usr/bin/env bash
# Dump the knowledge base (kb-db) to a gzipped SQL file.
# Usage: scripts/snapshot_kb.sh [out]           (default data/snapshots/kb.sql.gz)
#        COMPOSE=1 scripts/snapshot_kb.sh        (use docker compose instead of kubectl)
# The dump uses --clean --if-exists so load_snapshot.sh can restore over a migrated database.
# Upload the file as GitHub release asset "kb-snapshot-v1".
set -euo pipefail
source "$(dirname "${BASH_SOURCE[0]}")/lib.sh"

OUT="${1:-data/snapshots/kb.sql.gz}"
mkdir -p "$(dirname "$OUT")"
DUMP='pg_dump -U "$POSTGRES_USER" -d "$POSTGRES_DB" --no-owner --no-privileges --clean --if-exists'

tmp="$OUT.partial"
if [ "${COMPOSE:-0}" = "1" ]; then
  docker compose exec -T kb-db sh -c "$DUMP" | gzip -9 > "$tmp"
else
  kc exec -i kb-db-0 -c kb-db -- sh -c "$DUMP" | gzip -9 > "$tmp"
fi
mv "$tmp" "$OUT"
log "wrote $OUT ($(du -h "$OUT" | cut -f1))"
if command -v sha256sum >/dev/null 2>&1; then sha256sum "$OUT"; fi
