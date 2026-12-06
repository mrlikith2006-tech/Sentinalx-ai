# SentinelAI-X prerequisite checks (Windows PowerShell).
# Read-only. Exit 0 = pass. Run: powershell -File check-prereqs.ps1
$ErrorActionPreference = 'Continue'
$fail = $false
function Ok($m)   { Write-Host "  [OK]   $m" }
function Bad($m)  { Write-Host "  [FAIL] $m" -ForegroundColor Red; $script:fail = $true }
function Warn($m) { Write-Host "  [WARN] $m" -ForegroundColor Yellow }

Write-Host "== SentinelAI-X prerequisite check =="

# Python >= 3.12
try {
  $py = (Get-Command python -ErrorAction Stop).Source
  $v = & python -c "import sys;print(f'{sys.version_info.major}.{sys.version_info.minor}')"
  $maj,$min = $v.Split('.')
  if ([int]$maj -gt 3 -or ([int]$maj -eq 3 -and [int]$min -ge 12)) { Ok "python $v" } else { Bad "python $v < 3.12 required" }
} catch { Bad "python not found - install Python 3.12+ (python.org, manual step)" }

# Docker
try {
  $d = (Get-Command docker -ErrorAction Stop).Source
  $dv = (docker --version) -replace '.*version ',''
  Ok "docker $dv"
  docker info *> $null
  if ($LASTEXITCODE -eq 0) { Ok "docker daemon reachable" } else { Warn "docker daemon not running - start Docker Desktop" }
} catch { Bad "docker not found - install Docker Desktop (manual step)" }

# Compose v2
try { docker compose version *> $null; if ($LASTEXITCODE -eq 0) { Ok "docker compose v2" } else { Warn "compose v2 plugin missing" } } catch { Warn "compose check failed" }

# Node (frontend only)
try { $n = (node -v); Ok "node $n" } catch { Warn "node not found (frontend work only)" }

# CPU / memory
Write-Host "-- resources --"
$cpu = [Environment]::ProcessorCount
if ($cpu -ge 2) { Ok "cpus: $cpu" } else { Warn "cpus: $cpu (2+ recommended)" }
$memGB = [math]::Round((Get-CimInstance Win32_ComputerSystem).TotalPhysicalMemory/1GB)
if ($memGB -ge 4) { Ok "memory: ${memGB}GB" } else { Warn "memory: ${memGB}GB (<4GB may struggle)" }

# GPU (optional)
try {
  $gpu = (nvidia-smi --query-gpu=name --format=csv,noheader 2>$null | Select-Object -First 1)
  if ($gpu) { Ok "GPU: $gpu" } else { Warn "no NVIDIA GPU - CPU-only mode (expected)" }
} catch { Warn "no NVIDIA GPU - CPU-only mode (expected)" }

# Disk
Write-Host "-- storage --"
$drive = (Get-Location).Path.Substring(0,1)
$freeGB = [math]::Round((Get-PSDrive $drive).Free/1GB)
if ($freeGB -ge 10) { Ok "disk free: ${freeGB}GB" } else { Warn "disk free: ${freeGB}GB (<10GB recommended)" }

if (Test-Path .env) { Ok ".env present" } else { Warn ".env missing - copy .env.example if it exists" }

Write-Host ("== result: " + $(if ($fail) { 'FAIL' } else { 'PASS' }) + " ==")
if ($fail) { exit 1 } else { exit 0 }
