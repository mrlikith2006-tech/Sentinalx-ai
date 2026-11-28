# Repository and dependency analysis

## Inspection snapshot

This section records the initial scaffold inspection. At candidate review the checkout is on `feature/core-backend`, and the [runtime dependency lock](../../backend/requirements.lock) supplies hashes for the Python dependencies. See the [final evidence](../agent_handoffs/PHASE_1_COMPLETION_REPORT.md) for installation and validation results.

At the time of inspection (2026-11-28), the workspace has the expected top-level areas: `backend/`, `security/`, `ml_engine/`, `knowledge_security/`, `digital_twin/`, `integration/`, `frontend/`, `infrastructure/`, `configs/`, `scripts/`, `tests/`, and `docs/`. All inspected files are zero bytes, including source files, `AGENTS.md` before this update, all requirements/pyproject/package manifests, Docker/Compose files, configuration, contracts and existing architecture documents. The repository has no `.git` directory; `git status` reports “not a git repository,” so the requested branch `feature/core-backend` cannot be confirmed or checked out from this workspace. No files were deleted; scaffold paths were retained and documentation was populated.

## Dependency findings

There are no declared or lock-pinned dependencies to resolve, and no dependency installation state was inferred. The stack supplied by the project owner is treated as target input, not as existing configuration. The following list is a proposed minimal baseline and must be pinned/locked in the implementation stage:

| Package / technology | Role | Recommendation |
|---|---|---|
| Python 3.12 | Runtime | Pin supported minor/runtime in CI and containers. |
| FastAPI + Uvicorn | HTTP/WebSocket API | Use FastAPI and an ASGI server; manage lifespan and readiness explicitly. |
| Pydantic v2 + pydantic-settings | Contract validation and settings | Use strict boundary models and environment-backed settings; no secrets in checked-in configs. |
| SQLAlchemy 2.x async + asyncpg | PostgreSQL persistence | Use async sessions for async endpoints; repositories own tenant-scoped queries. |
| Alembic | Schema migration | Add versioned migrations; runtime app cannot run DDL automatically in production. |
| Redis client (`redis` asyncio) | Ephemeral state | TTL and bounded operations only; isolate cache failures by policy. |
| HTTPX | Async downstream clients | Shared timeout, connection limits, trace propagation and bounded retry policy. |
| OpenTelemetry API/SDK/exporter (optional baseline) | Tracing/metrics | Add when deployment observability target is chosen; avoid payload capture. |
| pytest, pytest-asyncio, httpx test client | Test tooling | Define in dev extra; tests are currently empty. |
| Ruff, mypy or Pyright | Lint/type checks | Select one type checker and enforce at CI. |
| LangGraph | Stateful multi-agent workflow orchestration | Not justified for initial gateway request path. Reconsider only if workflows require durable branching, resumability, human-in-the-loop state or graph visualization beyond explicit application orchestration. |
| Qdrant client | RAG vector storage | Already represented by a filename only; ownership and dependency belong to knowledge-security agent, not core backend. |

Use one canonical Python dependency definition (prefer `pyproject.toml` with optional service/dev groups) plus generated, reproducible lock/constraints. Avoid conflicting root and per-service requirement lists. If independent service images need separate installs, generate per-service lock/requirements from shared constraints and document ownership. No version numbers are assigned here because no package index/lock policy exists and version drift must be checked when dependencies are actually introduced.

## Existing architectural inconsistencies and decisions

- Duplicate root, service-specific and absent package metadata would create version drift; consolidate and lock dependencies during implementation.
- The directory tree implies multiple services, while Dockerfiles/compose are empty and no registry or API contracts define whether they are separate processes. Adopt logical service boundaries first and split deployment after operational evidence.
- PostgreSQL/Redis are in the requested stack, but no schema, session model, migrations, broker, or retention controls exist. Use PostgreSQL as durable source; Redis only ephemeral; choose event broker after requirements.
- `knowledge_security/vector_store/qdrant_client.py` implies Qdrant while no vector-store dependency or service contract is declared. Keep the choice owned by RAG agent and hide it behind an interface.
- `backend/contracts/openapi.yaml`, `interfaces.py`, and `events.json` exist only as empty paths. Publish OpenAPI and typed ports before consumer implementations.
- `backend/llm_providers/local_provider.py` implies a local provider, but no provider configuration or safety boundary exists. Require explicit enablement, no secrets in code, and gateway authorization before dispatch.
- `integration/` already has adapters and compatibility placeholders, creating a risk of duplicated service logic. Adapters may translate contracts only; service owners retain policy and domain authority.
- There is no `.git`; branch-specific work is blocked by absent repository metadata. Do not initialize Git or fabricate a branch as part of architecture documentation.

## Phase 1 dependency gate

Before backend code: settle Python packaging and lock strategy; decide sync/async database use (proposal: async); choose migration tooling; set auth mechanism/issuer interface; select internal HTTP/mTLS vs other transport; decide event broker/outbox relay; define logging/tracing baseline; and approve maximum payload/timeouts/retention defaults. External-service implementations can remain typed mocks until their owners publish compatible contracts.
