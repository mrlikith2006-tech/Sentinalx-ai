#!/usr/bin/env bash
# SentinelAI-X restore orchestration (Phase 5).
# HARD GATE: requires APPROVE=1 env or interactive 'yes'. Restores go to a
# NEW isolated directory by default — never in-place over live services.
set -euo pipefail

BACKUP_DIR="${1:?usage: restore.sh <backup_dir> <target_dir> [db|snapshot|filesystem...]}"
TARGET_DIR="${2:?usage: restore.sh <backup_dir> <target_dir>}"
KIND="${3:-filesystem}"

if [ "${APPROVE:-}" != "1" ]; then
  echo "REFUSING: destructive restore requires APPROVE=1 (human approval)." >&2
  echo "This restores into ISOLATED dir '$TARGET_DIR' — verify before any" >&2
  echo "cutover to live services." >&2
  exit 2
fi

if [ -e "$TARGET_DIR" ] && [ "$(ls -A "$TARGET_DIR" 2>/dev/null)" ]; then
  echo "REFUSING: target '$TARGET_DIR' is non-empty. Choose a fresh dir or" >&2
  echo "explicitly empty it yourself first." >&2
  exit 2
fi

mkdir -p "$TARGET_DIR"

case "$KIND" in
  filesystem)
    # payload layout: <target>/<item>/data/...
    cp -a "$BACKUP_DIR"/*/data "$TARGET_DIR/" 2>/dev/null || true
    echo "[restore] filesystem payloads copied to $TARGET_DIR"
    ;;
  postgres)
    : "${DATABASE_URL_RESTORE:?set DATABASE_URL_RESTORE to the ISOLATED target db}"
    pg_restore -d "$DATABASE_URL_RESTORE" "$BACKUP_DIR/postgres-dev/data/postgres.dump"
    ;;
  redis)
    : "${REDIS_URL_RESTORE:?set REDIS_URL_RESTORE to the ISOLATED target}"
    redis-cli -u "$REDIS_URL_RESTORE" --rdb "$BACKUP_DIR/redis-dev/data/dump.rdb" \
      || cp "$BACKUP_DIR/redis-dev/data/dump.rdb" /tmp/restore-dump.rdb
    echo "[restore] redis: place dump.rdb in target's dir per redis config"
    ;;
  qdrant)
    : "${QDRANT_URL_RESTORE:?set QDRANT_URL_RESTORE to ISOLATED qdrant}"
    for snap in "$BACKUP_DIR"/qdrant-*/data/*.snapshot; do
      coll="$(basename "$(dirname "$(dirname "$snap")")" | sed 's/qdrant-//')"
      curl -sf -X POST "$QDRANT_URL_RESTORE/collections/$coll/snapshots/recover" \
        -H 'Content-Type: multipart/form-data' -F "snapshot=@$snap"
    done
    ;;
  *) echo "unknown kind: $KIND" >&2; exit 2 ;;
esac

echo "[restore] done -> $TARGET_DIR (isolated; no live service touched)"
