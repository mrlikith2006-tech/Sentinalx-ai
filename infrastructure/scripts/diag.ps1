# Diagnostic report (Windows). Read-only; secrets redacted.
$ErrorActionPreference = 'Continue'
Set-Location (Resolve-Path "$PSScriptRoot/../..")
$out = "diagnostics-$(Get-Date -Format 'yyyyMMddTHHmmssZ').txt"

$lines = @()
$lines += "SentinelAI-X diagnostic report - $(Get-Date -Format o)"
$lines += "host: $([System.Environment]::OSVersion.VersionString)"
$lines += ""
$lines += "== versions =="
foreach ($c in 'python','docker','node','git') {
  $cmd = Get-Command $c -ErrorAction SilentlyContinue
  if ($cmd) { $lines += "$c : $(& $c --version 2>&1 | Select-Object -First 1)" } else { $lines += "$c : MISSING" }
}
$lines += ""
$lines += "== docker =="
try { $info = docker info --format 'server={{.ServerVersion}} cpus={{.NCPU}}' 2>$null; $lines += $info } catch { $lines += "docker unavailable" }
$lines += ""
$lines += "== resources =="
$lines += "cpus: $([Environment]::ProcessorCount)"
$os = Get-CimInstance Win32_OperatingSystem
$lines += ("memory GB: " + [math]::Round($os.TotalVisibleMemorySize/1MB,1))
$d = Get-PSDrive (Get-Location).Path.Substring(0,1)
$lines += ("disk free GB: " + [math]::Round($d.Free/1GB,1))
$lines += ""
$lines += "== git =="
$lines += "commit: $(git rev-parse --short HEAD 2>$null)"
$lines += "dirty files: $((git status --porcelain 2>$null | Measure-Object -Line).Lines)"
$lines += ""
$lines += "== env (names only, values redacted) =="
if (Test-Path .env) { Get-Content .env | ForEach-Object { if ($_ -match '=') { ($_ -split '=',2)[0] + '=<redacted>' } else { $_ } } | ForEach-Object { $lines += $_ } } else { $lines += ".env absent" }

$lines | Tee-Object $out
Write-Host "report written: $out"
