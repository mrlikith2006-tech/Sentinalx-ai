#!/usr/bin/env bash
# Safe temporary-resource cleanup. Dry-run by default; --yes to delete.
# ONLY touches known SentinelAI-X temp/cache locations — never user files,
# never project sources, never docker volumes.
set -uo pipefail
cd "$(dirname "$0")/../.."

APPLY=0; [ "${1:-}" = "--yes" ] && APPLY=1
CANDIDATES=(
  "digital_twin/.pytest_cache"
  "digital_twin/**/__pycache__"
  "ml_engine/.pytest_cache"
  "ml_engine/**/__pycache__"
  "knowledge_security/**/__pycache__"
  "security/**/__pycache__"
  "backend/**/__pycache__"
  ".pytest_cache"
  "diagnostics-*.txt"
  "backups/backup-*"          # only via explicit flag below — excluded by default
)

echo "== cleanup candidates (dry-run) =="
FOUND=0
for pat in "${CANDIDATES[@]}"; do
  [ "$pat" = "backups/backup-*" ] && continue   # backups NEVER auto-cleaned
  while IFS= read -r p; do
    [ -e "$p" ] || continue
    FOUND=1
    echo "  $p"
    if [ "$APPLY" -eq 1 ]; then rm -rf "$p" && echo "    deleted"; fi
  done < <(compgen -G "$pat" 2>/dev/null || true)
done
[ $FOUND -eq 0 ] && echo "  (nothing to clean)"

if [ "$APPLY" -eq 0 ]; then
  echo "dry-run only — re-run with --yes to delete the above."
else
  echo "cleanup complete. Backups and volumes untouched by design."
fi
