#!/usr/bin/env bash
# Diagnostic report — writes timestamped file, prints summary. Read-only,
# never includes env values/secrets (names only).
set -uo pipefail
cd "$(dirname "$0")/../.."
OUT="diagnostics-$(date -u +%Y%m%dT%H%M%SZ).txt"
{
echo "SentinelAI-X diagnostic report — $(date -u +%FT%TZ)"
echo "host: $(uname -srm 2>/dev/null)"
echo
echo "== versions =="
for c in python3 python docker node git; do
  command -v $c >/dev/null 2>&1 && echo "$c: $($c --version 2>&1 | head -1)" || echo "$c: MISSING"
done
docker compose version 2>/dev/null | head -1 || true
echo
echo "== docker =="
docker info --format 'server={{.ServerVersion}} driver={{.Driver}} cpus={{.NCPU}} mem={{.MemTotal}}' 2>/dev/null || echo "docker unavailable"
docker compose -f infrastructure/docker/docker-compose.dev.yml ps 2>/dev/null || true
echo
echo "== resources =="
nproc 2>/dev/null && free -m 2>/dev/null | head -2 || true
df -h . | tail -1
echo
echo "== git =="
git rev-parse --short HEAD 2>/dev/null; git status --porcelain 2>/dev/null | wc -l | xargs echo "dirty files:"
echo
echo "== env (names only, values redacted) =="
[ -f .env ] && sed 's/=.*/=<redacted>/' .env || echo ".env absent"
echo
echo "== python packages (key) =="
python3 -c 'import importlib.metadata as m
for p in ("fastapi","uvicorn","pydantic","mlflow","torch","psutil"):
    try: print(p, m.version(p))
    except Exception: print(p, "not-installed")' 2>/dev/null || true
} | tee "$OUT"
echo "report written: $OUT"
