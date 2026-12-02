#!/usr/bin/env bash
# Restore a kb-db snapshot made by snapshot_kb.sh. REPLACES the current knowledge-base content.
# Usage: scripts/load_snapshot.sh [file-or-url]   (default data/snapshots/kb.sql.gz)
#        COMPOSE=1 scripts/load_snapshot.sh ...    (docker compose instead of kubectl)
#        FORCE=1 ...                               (do not ask for confirmation)
# A URL (e.g. the "kb-snapshot-v1" release asset) is downloaded to data/snapshots/ first.
set -euo pipefail
source "$(dirname "${BASH_SOURCE[0]}")/lib.sh"

SRC="${1:-data/snapshots/kb.sql.gz}"
case "$SRC" in
  http://*|https://*)
    mkdir -p data/snapshots
    dest="data/snapshots/$(basename "${SRC%%\?*}")"
    log "downloading $SRC -> $dest"
    curl -fL --retry 3 -o "$dest" "$SRC"
    SRC="$dest"
    ;;
esac
[ -f "$SRC" ] || die "snapshot $SRC not found"

target="kb-db-0 in namespace $NAMESPACE"
[ "${COMPOSE:-0}" = "1" ] && target="docker compose service kb-db"
if [ "${FORCE:-0}" != "1" ]; then
  if [ -t 0 ]; then
    read -r -p "Replace the knowledge base in $target with $SRC? [y/N] " ans
    [ "$ans" = "y" ] || [ "$ans" = "Y" ] || die "aborted"
  else
    die "refusing to overwrite $target without FORCE=1"
  fi
fi

PSQL='psql -v ON_ERROR_STOP=1 -q -U "$POSTGRES_USER" -d "$POSTGRES_DB"'
if [ "${COMPOSE:-0}" = "1" ]; then
  gunzip -c "$SRC" | docker compose exec -T kb-db sh -c "$PSQL"
else
  gunzip -c "$SRC" | kc exec -i kb-db-0 -c kb-db -- sh -c "$PSQL"
fi
log "restored $SRC into $target"
if [ "${COMPOSE:-0}" = "1" ]; then
  docker compose exec -T kb-db sh -c 'psql -U "$POSTGRES_USER" -d "$POSTGRES_DB" -c "select source, count(*) from cards group by source order by 2 desc"' || true
else
  kc exec kb-db-0 -c kb-db -- sh -c 'psql -U "$POSTGRES_USER" -d "$POSTGRES_DB" -c "select source, count(*) from cards group by source order by 2 desc"' || true
fi
