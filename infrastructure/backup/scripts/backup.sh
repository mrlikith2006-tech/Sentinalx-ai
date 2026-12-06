#!/usr/bin/env bash
# SentinelAI-X backup orchestration (Phase 5).
# Uses established tooling: pg_dump -Fc, redis --rdb, qdrant snapshot API,
# filesystem copy. Produces artifacts under <item>/<name>/data which
# backup_recovery.create_backup() then hashes into the manifest.
# NEVER stores credentials — conn strings come from env at runtime.
set -euo pipefail

BACKUP_ROOT="${SENTINEL_BACKUP_ROOT:-./backups}"
STAMP="$(date -u +%Y%m%dT%H%M%SZ)"
DEST="$BACKUP_ROOT/backup-$STAMP"
mkdir -p "$DEST"

run_item() { # name dir command...
  local name="$1"; shift
  local dir="$DEST/$name"; mkdir -p "$dir"
  echo "[backup] $name"
  "$@" >"$dir/log.txt" 2>&1 || echo "[backup] $name FAILED (see log.txt)"
}

# --- postgres dev ---
if [ -n "${DATABASE_URL:-}" ]; then
  run_item postgres-dev "$DEST/postgres-dev" \
    sh -c 'pg_dump -Fc -f "'"$DEST"'/postgres-dev/data.dump" "$DATABASE_URL" && mkdir -p "'"$DEST"'/postgres-dev/data" && mv "'"$DEST"'/postgres-dev/data.dump" "'"$DEST"'/postgres-dev/data/postgres.dump"'
fi

# --- redis dev (RDB snapshot via BGSAVE to replica dir is complex;
#     simplest reliable: SAVE then copy dump.rdb) ---
if [ -n "${REDIS_URL:-}" ]; then
  run_item redis-dev "$DEST/redis-dev" \
    sh -c 'mkdir -p "'"$DEST"'/redis-dev/data" && redis-cli -u "$REDIS_URL" --rdb "'"$DEST"'/redis-dev/data/dump.rdb"'
fi

# --- qdrant collections ---
if [ -n "${QDRANT_URL:-}" ]; then
  for coll in $(curl -sf "$QDRANT_URL/collections" | python -c 'import sys,json;print(" ".join(c["name"] for c in json.load(sys.stdin)["result"]["collections"]))' 2>/dev/null || true); do
    run_item "qdrant-$coll" "$DEST/qdrant-$coll" \
      sh -c 'mkdir -p "'"$DEST"'/qdrant-'"$coll"'/data" && curl -sf -X POST "'"$QDRANT_URL"'/collections/'"$coll"'/snapshots" | python -c "import sys,json;print(json.load(sys.stdin)[\"result\"][\"name\"])" > /tmp/snap.txt && curl -sf "'"$QDRANT_URL"'/collections/'"$coll"'/snapshots/$(cat /tmp/snap.txt)" -o "'"$DEST"'/qdrant-'"$coll"'/data/'"$coll"'.snapshot"'
  done
fi

# --- filesystem items ---
for pair in \
  "model-artifacts:./artifacts/models" \
  "research-results:./ml_engine/docs/reports" \
  "simulation-configs:./digital_twin/configs" \
  "synthetic-datasets:./digital_twin/synthetic_data/exports" \
  "monitoring-configs:./infrastructure/monitoring" \
  "deployment-configs:./infrastructure"; do
  name="${pair%%:*}"; src="${pair#*:}"
  [ -e "$src" ] && run_item "$name" "$DEST/$name" cp -a "$src" "$DEST/$name/data"
done

echo "[backup] complete: $DEST"
echo "[backup] next: python -m digital_twin.api.backup_recovery manifest step, or run create_backup() over $DEST items"
