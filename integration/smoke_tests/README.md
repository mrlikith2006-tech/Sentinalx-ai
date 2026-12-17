# Startup smoke tests (Phase 8, Prompt 22)

**Status:** only the **lightweight profile** was verified. **The full integrated platform was not started.** This host
has no Docker, PostgreSQL, Redis or Qdrant. A passing lightweight run does **not** show that SentinelAI X is integrated.

## Script

`lightweight_smoke.py` uses only the Python standard library. It starts each service on a loopback port with its
documented command, waits for readiness, probes it, stops it gracefully (CTRL_BREAK on Windows, SIGINT elsewhere),
restarts the backend once, and writes `results/<UTC-stamp>/summary.json` plus a log for each service, with credential-like
values redacted. It refuses to probe a port that is already in use.

```powershell
python integration/smoke_tests/lightweight_smoke.py --backend-python <venv-with-backend/requirements.lock>\Scripts\python.exe --with-frontend
```

## Host prerequisites (measured 2026-12-17)

| Prerequisite | Found | Full system | Lightweight |
|---|---|---|---|
| Python | 3.11.9 global. Backend run from an isolated venv built from `backend/requirements.lock` (fastapi 0.133.0, starlette 1.3.1). Target is 3.12 | ⚠ | ✔ (3.11) |
| Node.js | 24.16.0 | ✔ | ✔ |
| Docker / Compose | **not installed** (`wsl.exe` is present but has no Docker engine) | ✘ | n/a |
| PostgreSQL / Redis / Qdrant | not installed or running | ✘ | n/a (memory adapters) |
| CPU | 24 logical processors | ✔ | ✔ |
| Memory | 15.7 GB total, **3.2 GB free** at measurement | ⚠ Tight for the full compose stack with ML | ✔ |
| Storage | 305 GB free on D: | ✔ | ✔ |
| Model artifacts | Baseline experiment reports exist under `ml_engine/docs/reports/`. No inference service is started by any documented local command | ✘ Not verified | n/a |
| Environment configuration | `configs/*.yaml`, root `docker-compose.yml`, `scripts/start.sh`/`stop.sh` are **0-byte**. The only documented startup commands are per service (`backend/README.md`, `digital_twin/README.md`, `frontend/PHASE6_FRONTEND_GUIDE.md`) | ✘ | ✔ (per service) |

## Result of run `results/20261217T150550Z` (exit 0)

| Service | Startup to ready | Probes (actual HTTP status) | Graceful stop |
|---|---|---|---|
| Backend gateway (`SENTINEL_ENVIRONMENT=development`, no DB or Redis) | **3.62 s** | `/api/v1/health/live` 200 · `/api/v1/health/ready` 200 · `/openapi.json` 200 · unauthenticated `POST /v1/risk-assessments` **401** `unauthenticated` · WebSocket upgrade on `/api/v1/events/ws` without credentials **403** | 0.23 s. Lifespan "Application shutdown complete" logged |
| Backend restart | **3.61 s** | `/api/v1/health/ready` 200 | 0.23 s, clean |
| Digital twin (in-memory) | **3.08 s** | `/health` 200 (engine, job_manager, scenarios, benchmarks true) · `/metrics` 200 (Prometheus text) · `GET /v1/simulations` without credentials **401** `twin.unauthorized` | 0.16 s, clean |
| Frontend (`next dev`, both mock flags forced `false`) | **10.39 s** | `/login` 200 | 0.06 s. Process tree cleaned with `taskkill /T` |

Process exit codes on Windows are 3 (uvicorn) and 0xC000013A (node) because of CTRL_BREAK/CTRL_C. The logs confirm
orderly shutdown. After the run, the ports showed only `TIME_WAIT` sockets, with no listeners left behind.

Note: `frontend/.env.local` exists. It is git-ignored and was not read for values. Next.js does not override process
environment variables, so the explicit `false` mock flags took precedence.

### Interpretation

- The backend reports **ready** in the development profile even though every gateway service port is the fail-closed
  `mock_unavailable`. Development readiness means only that "the foundation is initialized". Per `backend/README.md`,
  production readiness needs PostgreSQL at the expected migration revision. Readiness in this profile is **not**
  readiness of the platform.
- Fail-closed behaviour holds at the edges probed: unauthenticated REST returns 401, unauthenticated WS returns 403, and
  unauthenticated twin calls return 401.

## Checklist (Prompt 22 items)

| # | Item | Result |
|---|---|---|
| 1–2 | Database initialization, migrations | **NOT_RUN**: no PostgreSQL |
| 3 | Redis | **NOT_RUN** |
| 4 | Qdrant | **NOT_RUN** |
| 5 | Security service readiness | **NOT_APPLICABLE / NOT_RUN**: `security/` is a library with no HTTP service entrypoint, and `security/Dockerfile` is 0 bytes |
| 6 | Backend readiness | **PASSED (lightweight, development profile only)** |
| 7 | ML inference readiness | **NOT_RUN**: `ml_engine/inference/inference_service.py:3177` has a `create_app(service, admin_token=...)` factory with `/healthz` and `/readyz`, but no module-level app or launch command. Running it needs a composed `InferenceService` with an approved model registry, which is Phase 8 wiring and is not done yet. Inference is not wired to the gateway |
| 8 | Knowledge security readiness | **NOT_RUN**: library only, Dockerfile 0 bytes |
| 9 | Digital twin readiness | **PASSED (lightweight)** |
| 10 | Frontend availability | **PASSED (dev server, mock flags off)**. The production `next start` image was not built (no Docker) |
| 11 | Reverse proxy routing | **NOT_RUN**: no NGINX. Known config mismatches: WS path and frontend port 80 vs 3000 |
| 12 | WebSocket connectivity | **PARTIAL**: the handshake reaches the backend and is correctly refused without credentials. An authorized subscription was not tested because no identity verifier is wired |
| 13 | Monitoring | **NOT_RUN** (Prometheus, Grafana, Alertmanager). The twin `/metrics` endpoint does respond |
| 14 | MLflow | **NOT_RUN** |
| 15 | Graceful shutdown | **PASSED** for the 3 started services |
| 16 | Restart behaviour | **PASSED** for the backend (memory state is discarded on restart, by design) |

## Blocker for the full-system profile

Running the full system needs a Docker host (Cline owns infrastructure), non-empty `security/` and
`knowledge_security/` Dockerfiles, a non-empty root compose file and `configs/`, and the Phase 8 gate to pass
(see `integration/release/phase8_readiness_audit.md`).
