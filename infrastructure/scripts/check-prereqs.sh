#!/usr/bin/env bash
# SentinelAI-X prerequisite checks (Linux/macOS/WSL2/Git-Bash).
# Read-only: no installs, no admin, no downloads. Exit 0 = all pass.
set -uo pipefail
FAIL=0
ok()   { printf '  [OK]   %s\n' "$1"; }
bad()  { printf '  [FAIL] %s\n' "$1"; FAIL=1; }
warn() { printf '  [WARN] %s\n' "$1"; }

echo "== SentinelAI-X prerequisite check =="

# Python >= 3.12
if command -v python3 >/dev/null 2>&1; then PY=python3; elif command -v python >/dev/null 2>&1; then PY=python; else PY=""; fi
if [ -n "$PY" ]; then
  V=$($PY -c 'import sys;print(f"{sys.version_info.major}.{sys.version_info.minor}")' 2>/dev/null || echo 0)
  [ "${V%%.*}" -ge 3 ] && [ "${V#*.}" -ge 12 ] 2>/dev/null && ok "python $V ($PY)" || bad "python $V < 3.12 required"
else bad "python not found"; fi

# Docker
if command -v docker >/dev/null 2>&1; then
  ok "docker $(docker --version 2>/dev/null | awk '{print $3}' | tr -d ',')"
  docker info >/dev/null 2>&1 && ok "docker daemon reachable" || warn "docker daemon not running (start Docker Desktop / service)"
else bad "docker not found — install Docker Desktop/Engine (manual step)"; fi

# Compose v2
if docker compose version >/dev/null 2>&1; then ok "docker compose v2"; else warn "docker compose v2 plugin missing"; fi

# Node (frontend only — warn, not fail)
if command -v node >/dev/null 2>&1; then ok "node $(node -v)"; else warn "node not found (needed only for frontend work)"; fi

# CPU / memory
echo "-- resources --"
NPROC=$(nproc 2>/dev/null || sysctl -n hw.ncpu 2>/dev/null || echo 0)
[ "$NPROC" -ge 2 ] && ok "cpus: $NPROC" || warn "cpus: $NPROC (2+ recommended)"
if command -v free >/dev/null 2>&1; then MEM_MB=$(free -m | awk '/^Mem:/{print $2}');
elif command -v vm_stat >/dev/null 2>&1; then MEM_MB=$(( $(sysctl -n hw.memsize) / 1048576 )); else MEM_MB=0; fi
[ "$MEM_MB" -ge 4096 ] && ok "memory: ${MEM_MB}MB" || warn "memory: ${MEM_MB}MB (<4GB may struggle)"

# GPU (optional — CPU-only is fine)
if command -v nvidia-smi >/dev/null 2>&1 && nvidia-smi >/dev/null 2>&1; then ok "GPU: $(nvidia-smi --query-gpu=name --format=csv,noheader | head -1)"; else warn "no NVIDIA GPU — CPU-only mode (expected for student setups)"; fi

# Disk
echo "-- storage --"
AVAIL=$(df -m . | awk 'NR==2{print $4}')
[ "$AVAIL" -ge 10240 ] && ok "disk free: ${AVAIL}MB" || warn "disk free: ${AVAIL}MB (<10GB recommended)"

# Env file
[ -f .env ] && ok ".env present" || warn ".env missing — copy .env.example if it exists"

echo "== result: $([ $FAIL -eq 0 ] && echo PASS || echo FAIL) =="
exit $FAIL
