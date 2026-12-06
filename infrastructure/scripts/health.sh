#!/usr/bin/env bash
# Health verification for dev compose stack. Read-only.
set -uo pipefail
cd "$(dirname "$0")/../.."

if ! docker info >/dev/null 2>&1; then echo "docker not running"; exit 1; fi

echo "== container status =="
docker compose -f infrastructure/docker/docker-compose.dev.yml ps --format 'table {{.Name}}\t{{.Status}}' 2>/dev/null || \
  docker compose -f infrastructure/docker/docker-compose.dev.yml ps

echo "== published-port probes (127.0.0.1 only) =="
for port in 8000 3000; do
  if curl -sf -m 3 "http://127.0.0.1:$port/health" >/dev/null 2>&1 || \
     curl -sf -m 3 "http://127.0.0.1:$port/api/v1/health/" >/dev/null 2>&1; then
    echo "  [OK]   :$port responding"
  else
    echo "  [--]   :$port no response (service may use different path/port)"
  fi
done

echo "== unhealthy containers =="
UNHEALTHY=$(docker compose -f infrastructure/docker/docker-compose.dev.yml ps --format json 2>/dev/null | grep -c unhealthy || true)
echo "  unhealthy count: $UNHEALTHY"
