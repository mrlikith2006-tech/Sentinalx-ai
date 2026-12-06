# Graceful shutdown (Windows). Keeps volumes; -Purge requires typing PURGE.
param([switch]$Purge)
$ErrorActionPreference = 'Continue'
Set-Location (Resolve-Path "$PSScriptRoot/../..")

try { docker info *> $null } catch { Write-Host "docker not running - nothing to stop."; exit 0 }

docker compose -f infrastructure/docker/docker-compose.dev.yml down --remove-orphans

if ($Purge) {
  Write-Host "PURGE removes ALL volumes (postgres, qdrant, mlflow, artifacts)." -ForegroundColor Red
  $ans = Read-Host "Type PURGE to confirm"
  if ($ans -eq 'PURGE') {
    docker compose -f infrastructure/docker/docker-compose.dev.yml down -v
    Write-Host "volumes deleted"
  } else { Write-Host "aborted - volumes kept" }
} else {
  Write-Host "stopped. Volumes preserved. Re-run with -Purge to delete data volumes."
}
