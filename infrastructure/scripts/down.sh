#!/usr/bin/env bash
# Graceful shutdown — stops containers, KEEPS volumes (no data loss).
# Destructive purge (--purge) requires typing PURGE to confirm.
set -euo pipefail
cd "$(dirname "$0")/../.."

PURGE=0
[ "${1:-}" = "--purge" ] && PURGE=1

if ! docker info >/dev/null 2>&1; then
  echo "docker not running — nothing to stop."; exit 0
fi

docker compose -f infrastructure/docker/docker-compose.dev.yml down --remove-orphans

if [ "$PURGE" -eq 1 ]; then
  echo "PURGE removes ALL volumes (postgres data, qdrant, mlflow, artifacts)."
  read -r -p "Type PURGE to confirm volume deletion: " ans
  if [ "$ans" = "PURGE" ]; then
    docker compose -f infrastructure/docker/docker-compose.dev.yml down -v
    echo "volumes deleted"
  else
    echo "aborted — volumes kept"
  fi
else
  echo "stopped. Volumes preserved. Use --purge to also delete data volumes."
fi
