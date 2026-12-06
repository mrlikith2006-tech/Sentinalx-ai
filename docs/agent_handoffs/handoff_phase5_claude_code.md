# Phase 5 → Claude Code handoff: integration specifications

Final cross-service integration owner (Phase 8). This file is the contract
surface you wire; do NOT implement missing product features — report gaps
to owners.

## Service dependency matrix

| Service | Depends on | Provides to |
|---|---|---|
| digital_twin | none hard; optional mlflow (tracking), prometheus (scrape) | sim/benchmark/dataset/policy-sim APIs; `/metrics`; `/health` |
| backend | postgres, redis; security svc; ml_engine; knowledge_security | gateway API, WS, authN/authZ decisions |
| security | postgres (audit), redis (cache) | AccessController decisions to backend+twin |
| knowledge_security | qdrant/local store | privacy/RAG checks |
| ml_engine | torch (CPU), optional mlflow | inference + experiment tracking |
| frontend | backend API (+ twin API for dashboards) | UI |
| data tier | — | postgres, redis, qdrant volumes |
| observability | — | prometheus, grafana, alertmanager (local receivers only) |

## Docker Compose configuration

- Primary dev path: `infrastructure/docker/docker-compose.dev.yml`
  (13 services, `edge`+`internal` networks, profiles:
  phase2/3/4/frontend/monitoring/research-benchmark/gpu/mlflow).
- Only frontend/backend/twin publish ports, bound `127.0.0.1`.
- Test: `docker-compose.test.yml` (ephemeral, tmpfs, internal net).
- Prod reference: `docker-compose.prod.yml` — hardening anchor, `${VAR}`
  secrets, cpu/mem limits; NOT deployable without secrets+TLS decisions.
- MLflow research override: `infrastructure/mlflow/docker-compose.mlflow.yml`
  (profile `mlflow`, postgres backend + minio artifacts).
- Root `docker-compose.yml` is Codex-owned — coordinate before touching.

## Container startup requirements

- `digital_twin/Dockerfile`: build context `digital_twin/`, uvicorn
  `api.app:app` (create_app factory → `app = create_app()` at module
  bottom; uvicorn target `digital_twin.api.app:app`), port 8000,
  HEALTHCHECK `/health`, non-root uid 10001.
- Other services: security/knowledge_security/frontend Dockerfiles are
  OWNER STUBS — must be implemented by Devin/Qwen/OpenCode before
  compose-up of full stack; ml_engine image is training-batch only.

## Environment variable specifications

Twin service: `VECTOR_STORE_MODE=local` (grpc Qdrant blocked on host),
`MLFLOW_TRACKING_URI` (optional, default local fallback),
`SENTINEL_BACKUP_ROOT` (backup tooling). Compose-level: see `.env.example`
pattern — all secrets via `${VAR}`; dev compose documents dev-only creds.
Monitoring: `GRAFANA_ADMIN_PASSWORD` (prod), prometheus needs no secrets.

## Internal service networking

- `internal` network is `internal: true` — no outbound internet for data
  tier; egress only via `edge` network services.
- nginx routes: `/`→frontend, `/api/`→backend, `/api/v1/ws`→backend WS,
  `/api/v1/health/`→backend, `/twin/`→digital_twin (strip prefix),
  `/healthz`→nginx local. NO routes to DB/cache/monitoring/mlflow —
  add only via approved authenticated interface.
- Prometheus scrapes `digital_twin:8000/metrics` etc. on `internal` net.

## Database dependencies

- postgres: backend + security audit + (optional) mlflow backend store.
- Dev compose uses dev-only credentials — documented, not for prod.
- Migrations are backend-owner scope; twin is DB-free (in-memory state —
  persistence swap is integration work, see twin_api_integration.md).

## Model deployment requirements

- ml_engine Dockerfile = training batch; inference service packaging is
  DeepSeek's scope if needed.
- No model promotion to approved stages — MLflow `research` stage only;
  deployment approval is human.
- GPU profile opt-in (`gpu`/`cpu-ml` profiles); CPU-only is the default
  and fully supported.

## Service health contracts

- Twin: `GET /health` → `HealthView{status,version,uptime_seconds,checks}`;
  compose HEALTHCHECK uses it.
- Backend: `/api/v1/health/` per phase-01 contract.
- Data services: healthchecks in compose (pg_isready, redis PING,
  qdrant `/healthz`, mlflow `/health`).
- nginx `/healthz` local liveness only.

## Monitoring integration requirements

- Twin `/metrics` is live (Prometheus text); other services need owner-side
  `/metrics` — contract documented in `MONITORING.md`.
- Scrape jobs exist for all 9 targets; exporter sidecars (postgres/redis/
  cAdvisor) not yet deployed — add when owners confirm.
- Alertmanager: local webhook receivers ONLY; real paging needs approval.
- Grafana: 4 provisioned dashboards; GPU panels omitted (CPU-only env).

## Service startup order

1. Data tier first: `postgres`, `redis`, `qdrant` (compose healthchecks gate dependents).
2. `security` (needs postgres+redis), `knowledge_security` (needs qdrant), `ml_engine` (CPU batch/inference).
3. `backend` (needs security + data tier healthy).
4. `digital_twin` (independent; optional mlflow/prometheus).
5. `frontend` + `nginx` edge last.
Observability (`prometheus`, `grafana`, `alertmanager`) can start anytime after services expose `/metrics`.

## Container compatibility matrix

| Image | Base | Arch | Notes |
|---|---|---|---|
| digital_twin | python:3.12-slim | amd64/arm64 | non-root uid 10001, HEALTHCHECK `/health` |
| backend | python:3.12-slim | amd64/arm64 | Codex-owned |
| security / knowledge_security / frontend | — | — | OWNER STUBS — not yet buildable |
| ml_engine | python:3.12-slim + torch CPU | amd64 | training-batch image; GPU profile opt-in |
| data tier | postgres/redis/qdrant official | amd64/arm64 | pinned tags in compose |

## Integration blockers (report to owners, do not patch)

- security/knowledge_security/frontend Dockerfiles are stubs → full-stack compose-up blocked until owners implement.
- Backend still pins fastapi 0.128.8/starlette 0.52.1 (10 known CVEs) — Codex-owned; twin already on fixed versions.
- mypy errors in `ml_engine/`, `security/`, `knowledge_security/`, `backend/` modules imported by twin tests — owners' typing debt.
- Twin auth is dev-stub until Phase 2 token wiring; state is in-memory until persistence decision.
- Owner `/metrics` endpoints missing for non-twin services (contract in MONITORING.md).
- Exporter sidecars (postgres/redis/cAdvisor) not deployed.

## Final integration acceptance criteria

1. `docker compose -f infrastructure/docker/docker-compose.dev.yml
   --profile phase2 --profile phase3 --profile phase4 --profile frontend up`
   reaches healthy on all services with healthchecks green.
2. nginx routes verified end-to-end; `/twin/v1/scenarios` returns 200
   through proxy; WS upgrade works on `/api/v1/ws`.
3. Twin auth wired to Phase 2 (replace `dev-` stub); org isolation retested.
4. Prometheus scrapes all live targets; Grafana dashboards render real data.
5. Backup/restore dry-run on synthetic dev DB completes with integrity pass.
6. `phase_05_cline.md` contract checks (digital-twin receipt, benchmark
   metadata, infra-readiness probe) verified against running stack.
7. No secrets in images/manifests; `docker compose config` clean.
8. Report per-service gaps to owners — do NOT patch their internals.
