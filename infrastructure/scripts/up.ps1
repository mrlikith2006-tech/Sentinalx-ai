# Start local SentinelAI-X dev infrastructure (Windows).
# Usage: up.ps1 [-Profiles monitoring,frontend]
param([string[]]$Profiles = @('phase2','phase3','phase4','frontend'))
$ErrorActionPreference = 'Stop'
Set-Location (Resolve-Path "$PSScriptRoot/../..")

try { docker info *> $null } catch { Write-Error "Docker daemon not reachable - start Docker Desktop first."; exit 1 }
docker compose version *> $null
if ($LASTEXITCODE -ne 0) { Write-Error "Docker Compose v2 required."; exit 1 }

$composeArgs = @('-f','infrastructure/docker/docker-compose.dev.yml')
foreach ($p in $Profiles) { $composeArgs += @('--profile', $p) }

Write-Host "Starting with profiles: $($Profiles -join ', ')"
docker compose @composeArgs up -d --build
if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }

Write-Host "Waiting for health (max ~90s)..."
Start-Sleep -Seconds 15
& "$PSScriptRoot/health.ps1"
