# Installation guide: SentinelAI X v1.0.0-rc.1 (proposed, **not approved**)

This guide lists only steps that were **actually executed** on 2026-12-17. The status column says which ones.
The platform is **NOT_READY_FOR_RELEASE** and **not production-ready**. See `KNOWN_LIMITATIONS.md`.

`scripts/setup.sh`, `setup.ps1`, `start.sh`, `stop.sh`, `run_tests.sh`, `run_benchmarks.sh` and
`reproduce_experiments.sh` are **0-byte placeholders**. So are `configs/*.yaml` and the root `docker-compose.yml`.
Claude Code did not write them: the scripts belong to Copilot and Cline, and the environment composition to Cline.
This guide therefore uses the per-service commands documented by each owner.

## 1. Hardware and software

| Item | Minimum observed to work (lightweight profile) | Full profile |
|---|---|---|
| CPU | 24 logical (test host). Lightweight needs far less | Not measured |
| RAM | Lightweight profile ran with 3.2 GB free | Not measured. The ML and transformer images will need more |
| Disk | — | Not measured |
| GPU | Not required (CPU torch 2.15) | Optional `ml_engine_gpu` compose profile, unverified |
| Python | 3.11.9 worked locally. **3.12 is the target** and is used by every Dockerfile | 3.12 |
| Node.js | 24.16.0 | 24.16.0 (frontend image) |
| Docker / Compose v2 | — | **Required. Not verified anywhere yet** |

## 2. Windows PowerShell (lightweight profile): VERIFIED

Run from the repository root.

```powershell
python -m venv .venv-backend
```
```powershell
.\.venv-backend\Scripts\python.exe -m pip install --require-hashes -r backend\requirements.lock
```
```powershell
.\.venv-backend\Scripts\python.exe -m pip install -r backend\requirements-test.txt
```
```powershell
python -m pip install -r digital_twin\requirements.txt
```
```powershell
cd frontend; npm ci; cd ..
```

Start, probe and stop all three services (writes logs and summary to `integration/smoke_tests/results/`):

```powershell
python integration\smoke_tests\lightweight_smoke.py --backend-python .\.venv-backend\Scripts\python.exe --with-frontend
```

To start each service by hand, use the owner-documented commands:

```powershell
$env:SENTINEL_ENVIRONMENT="development"; .\.venv-backend\Scripts\python.exe -m uvicorn backend.main:app --host 127.0.0.1 --no-access-log --timeout-graceful-shutdown 10
```
```powershell
python -m uvicorn digital_twin.api.app:app --host 127.0.0.1 --port 8010
```
```powershell
cd frontend; npm run dev
```

The frontend reads `frontend/.env.local`, which is git-ignored. Keep `NEXT_PUBLIC_ENABLE_MOCK_AUTH` and
`NEXT_PUBLIC_ENABLE_API_MOCKS` set to `false` except for labelled development previews.

Health checks: backend `GET /api/v1/health/ready`, twin `GET /health`, frontend `GET /login`.
**A ready backend in development mode does not mean downstream services are connected.** Every gateway port is still
fail-closed `unavailable`.

Verified results: backend ready in 3.6 s, twin in 3.1 s, frontend in 10.4 s. Clean shutdown.

## 3. Linux Bash / WSL2: NOT VERIFIED

There is no Linux host or Docker-enabled WSL2 distribution here. The same per-service commands should apply with POSIX
paths, but they have not been run.

## 4. Docker-based local deployment: NOT VERIFIED (blocked)

`infrastructure/docker/docker-compose.{dev,test,prod}.yml` exist. These problems are known before any first build:
`security/Dockerfile` and `knowledge_security/Dockerfile` are 0 bytes, the frontend port (image 3000 vs compose and
nginx 80) does not match, and the nginx WebSocket path does not match. See `phase8_prompts_11_20_precondition_report.md`.

## 5. Database initialization: NOT VERIFIED

Alembic migrations `backend/database/migrations/versions/0001–0003` exist (`backend/alembic.ini`), and
`backend/contracts/persistence.md` describes the procedure. They have not been run: no PostgreSQL is available.

## 6. Tests and benchmarks: VERIFIED commands

```powershell
python -m pytest tests\<suite> -q
```
```powershell
python -m pytest backend\tests security\tests ml_engine\tests knowledge_security\tests digital_twin\tests -q
```
```powershell
cd frontend; npm test; npm run typecheck; npm run lint
```
```powershell
python tests\performance\run.py list
```

Results are in `final_quality_gate_report.md`.

## 7. Research reproduction

See `integrated_research_report.md` §4. Only component-level reproduction exists.

## 8. Troubleshooting (observed)

| Symptom | Cause | Fix |
|---|---|---|
| `pip install` fails with "Unexpected condition testing for writable directory" | Global site-packages is not writable | Use a virtual environment |
| `release_gates evaluate` modifies `docs/developer/quality-gate-report.md` | The tool always writes its report | Run `git checkout -- docs/developer/quality-gate-report.md` if the run was meant only to check |
| Contract test `test_release_contract_manifest` fails | R-09: handoff docs are not in Codex's reviewed hash list | Codex owns the fix |

## 9. Backup and recovery

See `ROLLBACK_GUIDE.md` for git-level rollback. Data backup scripts exist under `infrastructure/backup/` (Cline) and
are **unverified**: there is no database to back up.
