# SentinelAI X — Containerization Specification (Phase 5)

Scope: containerization framework only. Final multi-service integration
belongs to Claude Code. Docker is **not installed** in this environment —
all Dockerfiles/compose files are authored but **not build-validated**.

## Service inventory & status

| Service | Dockerfile | Status | Owner | Notes |
|---|---|---|---|---|
| backend (FastAPI) | `backend/Dockerfile` | EXISTS — real | Codex | python:3.12-slim, hash-locked deps, non-root 65534, healthcheck on `/api/v1/health/ready`, graceful shutdown 10s |
| security (Zero Trust) | `security/Dockerfile` | **EMPTY STUB** | Devin | needs implementation: PyJWT/cryptography/httpx/pydantic; propose `python:3.12-slim`, uvicorn entry |
| ml_engine (inference) | `ml_engine/Dockerfile` | EXISTS — **training batch only** | DeepSeek | current image runs `ml_engine.training.preprocessing`, NOT an inference API; an inference-service Dockerfile is required separately |
| knowledge_security | `knowledge_security/Dockerfile` | **EMPTY STUB** | Qwen | needs implementation; deps TBD (pydantic, scipy, optional qdrant-client); Qdrant is external service |
| digital_twin | `digital_twin/Dockerfile` | **NEW (Phase 5)** | Cline | multi-stage, non-root 10001, uvicorn `digital_twin.api.app:app` :8010, healthcheck `/health`, graceful shutdown |
| frontend | `frontend/Dockerfile` | **EMPTY STUB** | OpenCode | needs implementation; likely node build → nginx serve |
| postgres | compose `image:` | spec only | infra | postgres:16-alpine, dev creds documented as dev-only |
| redis | compose `image:` | spec only | infra | redis:7-alpine, maxmemory+allkeys-lru, dev no-auth (prod requires `--requirepass`) |
| qdrant | compose `image:` | spec only | infra | qdrant/qdrant:v1.15.1, ports 6333/6334, named volume |
| prometheus | compose `image:` | spec only | infra | prom/prometheus:v2.55.1, config mount RO, `observability` profile |
| grafana | compose `image:` | spec only | infra | grafana/grafana:11.3.0, `observability` profile, dev admin password flagged |
| mlflow | compose `image:` | spec only | infra | ghcr.io/mlflow/mlflow:v2.20.0, sqlite backend + artifact volume, `observability` profile |

## Phase-5-owned deliverables (this task)

- `digital_twin/Dockerfile` — multi-stage (builder→runtime), pinned
  `requirements.txt`, non-root `twin` user (uid 10001), minimal runtime
  (no pip cache), `HEALTHCHECK` on `/health`, uvicorn
  `--timeout-graceful-shutdown 10`, `PYTHONDONTWRITEBYTECODE`.
- `digital_twin/requirements.txt` — pinned: fastapi 0.128.8, uvicorn 0.54.0,
  pydantic 2.12.5, scipy 1.16.3, numpy range.
- `infrastructure/docker/docker-compose.dev.yml` — all 12 services, dev
  profile-gated optional services (security/ml_engine/knowledge_security/
  frontend under profiles; observability trio under `observability`).
- `infrastructure/docker/docker-compose.prod.yml` — hardening template:
  `no-new-privileges`, `read_only` root fs + tmpfs, resource limits
  (cpus/memory), restart policies, **all secrets via `${VAR}` env — none
  embedded**, TLS termination left to orchestrator/reverse proxy.

## Container security practices applied

- Minimal base: `python:3.12-slim` everywhere; distroless/nginx for frontend TBD by owner.
- Pinned versions: backend uses `--require-hashes`; digital_twin pins exact versions; data services pin image tags.
- Non-root: backend 65534, digital_twin 10001, ml_engine 65534; data images run as their packaged users.
- Multi-stage: digital_twin separates build deps from runtime.
- Health checks: HTTP `/health`-style for apps; `pg_isready`/`redis-cli ping` for data.
- Resource limits: prod compose sets cpu/memory caps per service.
- Graceful shutdown: uvicorn `--timeout-graceful-shutdown 10`.
- Restricted FS: prod `read_only: true` + `/tmp` tmpfs.
- No secrets in images: prod uses `${VAR}` interpolation; dev passwords are
  documented dev-only placeholders (`sentinel`/`admin-dev`).
- No privileged containers, no host networking, no unnecessary mounts (RO config only).
- Build cache: `--no-cache-dir`, layer ordering (deps before source COPY).

## Required changes for other owners (documented, NOT modified)

1. **security/** (Devin): implement Dockerfile — `python:3.12-slim`,
   `pip install -r requirements.txt` (PyJWT/cryptography/httpx/pydantic),
   non-root, uvicorn entrypoint, health endpoint.
2. **ml_engine/** (DeepSeek): existing image is training-batch only; add a
   separate inference-service Dockerfile (model artifact mount, no training
   entrypoint) if an inference API is needed.
3. **knowledge_security/** (Qwen): implement Dockerfile; keep qdrant-client
   optional (grpc may be blocked — document fallback to LocalVectorStore).
4. **frontend/** (OpenCode): implement Dockerfile (multi-stage node build →
   nginx or static serve).
5. **backend/** (Codex): already compliant; verify `requirements.lock` hash
   file exists in build context (`backend/requirements.lock` — confirm
   present before build).

## Compose environments (updated — networks + profiles)

All three compose files validated as YAML; **not** validated by
`docker compose config` (no Docker daemon). Networks: `edge` (host-facing)
and `internal` (`internal: true` — no host publishing for data/observability).
App ports bind `127.0.0.1` only. Profiles: `phase2/3/4`, `frontend`,
`monitoring`, `research-benchmark`, `cpu-ml`, `gpu`. Health-based startup:
`depends_on: {condition: service_healthy}` for postgres/redis.
Restart policies: `unless-stopped` everywhere. Resource limits in dev+prod.
Test env: tmpfs-only ephemeral storage, internal network, `vector-tests`
profile for optional qdrant.

Root `docker-compose.yml` left EMPTY — owned by Codex/backend; coordinate
before populating (documented, not modified).

## Outstanding infrastructure files (Phase 5 scope, authored)

- `infrastructure/docker/docker-compose.test.yml` — still empty; populate
  with ephemeral test services (postgres+redis only) when needed.
- `infrastructure/docker/prometheus/prometheus.yml` — referenced by compose;
  create minimal scrape config for app `/metrics` endpoints when services
  expose them.
- Root `docker-compose.yml` — empty; dev/prod live under
  `infrastructure/docker/` per existing structure.

## Build status — HONEST

- **Docker CLI/daemon: NOT available** in this environment (`docker: command
  not found`). No image was built; no size/startup measurements exist.
- Syntax review only: Dockerfiles follow dockerfile best practices; compose
  files are structurally valid YAML but unverified by `docker compose config`.
- Image sizes, startup behavior, and runtime compatibility are **unmeasured**
  and must be validated on a Docker-capable host before any deployment claim.
- Dependency vulnerability assessment: backend uses hash-locked deps;
  digital_twin pins known versions; `pip-audit` findings from Phase 4
  verification still apply environment-wide (Pillow CVEs etc.) — image-level
  rescanning required post-build.

## Compatibility limitations

- `digital_twin` image assumes `digital_twin.api.app:app` importable with
  repo-root layout (`COPY digital_twin /srv/digital_twin` + WORKDIR /srv) —
  consistent with backend's pattern.
- scipy/numpy in twin image enlarge it (~200MB); acceptable for research
  twin, revisit if slimming needed.
- Qdrant grpc native libs may be blocked on some hosts (documented Phase 4
  finding) — knowledge_security image must tolerate LocalVectorStore fallback.
- Prod compose is a template: secrets, TLS, registry auth, and orchestration
  (Swarm/K8s) are out of scope pending human review.
