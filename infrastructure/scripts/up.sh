#!/usr/bin/env bash
# Start local SentinelAI-X dev infrastructure (CPU-only friendly).
# Usage: up.sh [profile ...]   e.g. up.sh monitoring   up.sh frontend
# Does NOT install anything, does NOT delete volumes, does NOT expose
# internal services publicly (compose binds 127.0.0.1 only).
set -euo pipefail
cd "$(dirname "$0")/../.."   # repo root

if ! docker info >/dev/null 2>&1; then
  echo "ERROR: docker daemon not reachable. Start Docker Desktop/Engine first." >&2
  exit 1
fi
docker compose version >/dev/null 2>&1 || { echo "ERROR: docker compose v2 required." >&2; exit 1; }

PROFILES=("${@:-}")
# Student-friendly default: core services only, no GPU.
if [ ${#PROFILES[@]} -eq 0 ]; then
  PROFILES=("phase2" "phase3" "phase4" "frontend")
fi

ARGS=()
for p in "${PROFILES[@]}"; do ARGS+=(--profile "$p"); done

echo "Starting with profiles: ${PROFILES[*]}"
docker compose -f infrastructure/docker/docker-compose.dev.yml "${ARGS[@]}" up -d --build

echo "Waiting for health (max 90s)..."
for i in $(seq 1 18); do
  sleep 5
  BAD=$(docker compose -f infrastructure/docker/docker-compose.dev.yml "${ARGS[@]}" ps --format json 2>/dev/null | grep -c '"Health":"unhealthy"' || true)
  [ "$BAD" -eq 0 ] && break
done
bash infrastructure/scripts/health.sh || true
