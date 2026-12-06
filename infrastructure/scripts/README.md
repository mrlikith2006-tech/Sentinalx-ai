# SentinelAI-X Infrastructure Automation (Phase 5)

Cross-platform helper scripts. Every operation has a `.sh` (Linux/macOS/
WSL2/Git-Bash) and `.ps1` (Windows PowerShell) twin with identical
behavior. All scripts are **read-only or reversible by default**.

## Script matrix

| Operation | Bash | PowerShell | Notes |
|---|---|---|---|
| Prereq checks | `check-prereqs.sh` | `check-prereqs.ps1` | python≥3.12, docker, compose v2, node (warn), CPU/RAM/GPU/disk, `.env` |
| Local startup | `up.sh [profiles]` | `up.ps1 [-Profiles]` | CPU-only default profiles; `--build`; waits then health-checks |
| Shutdown | `down.sh [--purge]` | `down.ps1 [-Purge]` | keeps volumes; purge requires typing `PURGE` |
| Health verify | `health.sh` | `health.ps1` | container status + 127.0.0.1 port probes |
| Diagnostics | `diag.sh` | `diag.ps1` | timestamped report; env values redacted |
| Safe cleanup | `cleanup.sh [--yes]` | `cleanup.ps1 [-Yes]` | dry-run default; caches/temp only |

## Student-friendly CPU-only startup (Windows)

```powershell
cd D:\SentinelAI-X
.\infrastructure\scripts\check-prereqs.ps1   # fix any [FAIL] first
.\infrastructure\scripts\up.ps1              # default: phase2-4 + frontend, no GPU
.\infrastructure\scripts\health.ps1          # verify
```

Linux/macOS/WSL2:

```bash
./infrastructure/scripts/check-prereqs.sh
./infrastructure/scripts/up.sh               # add e.g. monitoring for observability stack
./infrastructure/scripts/health.sh
```

GPU profile is opt-in only (`--profile gpu`) and requires NVIDIA + WSL2/
Linux — never required for development.

## Coordination note

Root `scripts/` (setup.sh, start.sh, stop.sh, run_*.sh) belongs to other
agents and was **not modified**. These scripts complement, not replace,
that entry surface; any consolidation requires owner sign-off.

## Safety guarantees

- No installs, no downloads, no admin elevation, no `sudo`.
- No unrestricted command execution — fixed script paths only.
- No credential exposure: `.env` values redacted in diagnostics; scripts
  read env, never print secrets.
- Destructive ops gated: volume purge needs typed `PURGE`; cleanup is
  dry-run unless `--yes`; backups are never auto-deleted.
- Docker binds services to `127.0.0.1` only (per compose config).

## Not included (by design)

- GitHub Actions / CI workflows → GitHub Copilot owns `.github/workflows/`.
- Final multi-service integration/startup verification → Claude Code.
- macOS: scripts are POSIX-compatible but only syntax-reviewed; Docker
  Desktop on macOS assumed. Untested on real macOS hardware.
