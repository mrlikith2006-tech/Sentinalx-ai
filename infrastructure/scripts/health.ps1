# Health verification (Windows). Read-only.
Set-Location (Resolve-Path "$PSScriptRoot/../..")
if (-not (docker info 2>$null)) { Write-Host "docker not running"; exit 1 }

Write-Host "== container status =="
docker compose -f infrastructure/docker/docker-compose.dev.yml ps

Write-Host "== published-port probes (127.0.0.1 only) =="
foreach ($port in 8000,3000) {
  try {
    Invoke-RestMethod -Uri "http://127.0.0.1:$port/health" -TimeoutSec 3 | Out-Null
    Write-Host "  [OK]   :$port responding"
  } catch {
    try { Invoke-RestMethod -Uri "http://127.0.0.1:$port/api/v1/health/" -TimeoutSec 3 | Out-Null; Write-Host "  [OK]   :$port responding" }
    catch { Write-Host "  [--]   :$port no response" }
  }
}
