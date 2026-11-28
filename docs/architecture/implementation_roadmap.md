# Phase 1 implementation roadmap

## Current baseline

Architecture and contracts are now documented as proposed. Source, manifests, configuration and prior contract files were empty at inspection. No backend implementation has been performed in this task. The requested branch is unavailable because the workspace has no `.git` metadata.

## Ordered gates

| Stage | Work | Deliverable / acceptance gate |
|---|---|---|
| 0. Repository readiness | Restore/provide the intended Git checkout and `feature/core-backend`; agree dependency lock strategy and environment profile. | Branch verified; clean baseline; no credentials in tree. |
| 1. Contract freeze | Review `service_interfaces.md`, settle API limits, identity claims, errors, event schema, required/fail-closed checks and mock behavior. | Non-empty `backend/contracts/openapi.yaml`, `interfaces.py`, `events.json`; ownership review from adjacent agents. |
| 2. Backend foundation | Add package structure/exports, settings, structured error handling, FastAPI lifespan, health/readiness, logging/correlation middleware and typed dependency injection. | App starts in local mode; settings validate; unavailable integrations explicitly mocked. |
| 3. Gateway orchestration | Implement ordered pipeline: auth context, validation, authorization, configured risk/RAG calls, final decision, provider dispatch only after allow, output validation, audit and event outbox. | Decision rules are deterministic; failure modes and timeouts explicit; mocks cannot silently allow production traffic. |
| 4. Persistence | Add SQLAlchemy models/repositories and migrations for decision/audit metadata, approvals, idempotency and outbox. | Tenant-scoped repositories; atomic decision/outbox commit; Redis remains ephemeral. |
| 5. Provider seam | Implement provider-neutral interface and explicit local/mock adapter; configuration and output validation. | Provider cannot bypass authorization; provider credentials supplied only at runtime. |
| 6. Packaging and deployment | Fill backend Dockerfile and compose deployment profiles, with non-root container, health checks, network and secret boundaries. | Reproducible image/build and documented configuration; no secrets embedded. |
| 7. Handoff and integration | Publish service contract version and compatibility expectations to security, ML, RAG, integration and frontend owners. | Adapters can be added without changing gateway domain semantics; mocks clearly marked. |

Implementation and test work begins only after the documents are reviewable and the requested branch checkout is available. Do not implement downstream services under Phase 1.

## Phase 1 exit criteria

- Backend has a versioned FastAPI/OpenAPI surface and typed ports for each external capability.
- Protected generation cannot reach a provider before current authorization; approval state cannot auto-execute.
- Decision/event metadata is tenant-scoped, durable, traceable and avoids raw sensitive payloads by default.
- Configuration, dependency lock, migrations, container and local run guidance exist.
- Mocks are labeled and bounded; no ML/RAG/Zero Trust/digital twin feature is represented as complete unless supplied by its owner and integrated.
- Verification reports identify executed checks and any outstanding external-service or branch constraints.
