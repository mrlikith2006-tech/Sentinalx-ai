# Safe temporary-resource cleanup (Windows). Dry-run by default; -Yes to delete.
# Only known SentinelAI-X caches/temp - never user files, sources, or volumes.
param([switch]$Yes)
Set-Location (Resolve-Path "$PSScriptRoot/../..")
$ErrorActionPreference = 'SilentlyContinue'

$candidates = @(
  'digital_twin\.pytest_cache',
  'digital_twin\**\__pycache__',
  'ml_engine\.pytest_cache',
  'ml_engine\**\__pycache__',
  'knowledge_security\**\__pycache__',
  'security\**\__pycache__',
  'backend\**\__pycache__',
  '\.pytest_cache',
  'diagnostics-*.txt'
  # 'backups\backup-*' intentionally excluded - backups never auto-cleaned
)

Write-Host "== cleanup candidates (dry-run) =="
$found = $false
foreach ($pat in $candidates) {
  Get-ChildItem -Path $pat -Recurse -Force -ErrorAction SilentlyContinue | ForEach-Object {
    $found = $true
    Write-Host "  $($_.FullName)"
    if ($Yes) { Remove-Item $_.FullName -Recurse -Force; Write-Host "    deleted" }
  }
}
if (-not $found) { Write-Host "  (nothing to clean)" }
if (-not $Yes) { Write-Host "dry-run only - re-run with -Yes to delete." }
else { Write-Host "cleanup complete. Backups and volumes untouched." }
