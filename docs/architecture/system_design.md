# SentinelAI X system design (Phase 1 baseline)

## Status and scope

This document captures the architecture proposed at initial scaffold inspection. The [candidate completion report](../agent_handoffs/PHASE_1_COMPLETION_REPORT.md) identifies implemented components, verified behavior and outstanding deployment gates. Security, ML, RAG, digital twin, frontend, integration and research implementations remain assigned to their owners in `AGENTS.md`.

## Goals

- Provide one policy-enforcing AI security gateway for authenticated, tenant-scoped requests to model/tool capabilities.
- Make each trust decision explainable and auditable, with explicit deny/allow/approval outcomes.
- Keep security controls independent of model provider and downstream service technology.
- Support synchronous REST responses and asynchronous events without requiring a distributed transaction.
- Allow unavailable services to be replaced by typed, clearly labeled deterministic mocks.
- Support controlled defensive research with reproducible event and policy versions.

## Service boundaries

| Boundary | Responsibility and authority | Phase 1 interface |
|---|---|---|
| Backend / AI security gateway | Public API, request identity context, request validation, workflow coordination, policy decision composition, provider dispatch, response normalization, audit/event emission. Sole entry point for protected inference. | FastAPI REST + WebSocket; typed internal ports; OpenAPI. |
| Zero Trust security | Agent/workload identity, authentication, session and continuous verification, policy evaluation, permissions, approval and tamper-evident audit. Authoritative for identity and policy decision input. | `IdentityPort`, `AuthorizationPort`, `AuditPort`; HTTP/gRPC adapter to be selected by owner; initial backend uses mock ports only. |
| ML risk engine | Input/threat/risk signals, behavior/anomaly score, explanation and model metadata. Advisory signal, not authorization authority. | `RiskScoringPort`; synchronous bounded call or event-backed enrichment; mock in Phase 1. |
| RAG / knowledge security | Source/retrieval validation, trust/integrity/citations, privacy and redaction. Authoritative for retrieval clearance and source provenance. | `RagSecurityPort`; backend supplies retrieval request, receives validated context and evidence references; mock in Phase 1. |
| Digital twin | Isolated simulation and synthetic scenarios for policy evaluation/research; never in production authorization path. | `SimulationPort`, invoked out-of-band by authorized operator/research workflows only. |
| LLM provider adapter | Provider-neutral generation request/response. No independent access decision; only called after gateway permits. | `ModelProviderPort`; local provider adapter is a separately configured deployment capability. |
| Frontend | User/operator presentation and command surface. It is untrusted and cannot make or assert policy decisions. | Calls documented REST endpoints and subscribes to scoped WebSocket events. |
| Integration | Service discovery/configuration, adapters, compatibility checks and contract conformance. | Versioned service registry and adapters; must not bypass gateway. |

## Trust boundaries

1. **External caller → gateway:** authenticate credentials and derive tenant/principal from verified identity; validate size, content type, schema and quotas. Treat all prompts, tool arguments, retrieved text, model outputs, and forwarded headers as untrusted.
2. **Gateway → internal service:** service identity and mTLS in deployed environments; scoped authorization context, correlation IDs, explicit timeouts, schema validation, and minimal data disclosure. A service's response is untrusted data until validated.
3. **Gateway → model/provider:** send only policy-approved and privacy-filtered content; isolate provider credentials; constrain tool execution; never allow the model response to grant permissions.
4. **Service → data store/event broker:** least-privilege service credentials, tenant scoping, encrypted transport/storage, retention controls and auditable access.
5. **Production → research/twin:** one-way sanitized export or synthetic data. The digital twin must not have production credentials or network reachability to protected systems.
6. **Frontend/browser → gateway:** frontend is an untrusted client; enforce every check server-side and scope real-time subscriptions by identity and tenant.

## Gateway request flow

The gateway follows `authenticate → normalize/validate → privacy handling → authorize → assess risk → validate retrieval/tool intent → dispatch → validate response → audit/event`. Authorization is always checked before provider dispatch. Risk or RAG errors follow an explicit policy: mandatory checks fail closed; optional enrichments may be skipped only if the versioned policy explicitly allows it. Approval-required operations return a pending decision and do not execute until approval is independently verified. Every response records a decision ID and policy/model versions where available.

## Resilience and deployment

Deploy the backend as a stateless FastAPI service behind TLS termination and a reverse proxy. PostgreSQL is the system of record for durable identities/references, policies, decisions, approvals and audit metadata (with append-only integrity controls); Redis is for expiring sessions, rate-limit counters, short-lived idempotency and ephemeral coordination. Do not use Redis as the durable audit source. A broker/outbox provides at-least-once event delivery; consumers deduplicate by event ID. Do not claim exactly-once delivery. Use health/readiness endpoints, bounded concurrency, timeouts, circuit breakers for optional downstream calls, and graceful shutdown. Start as a modular service with independently deployable boundaries; split deployments when scaling/isolation justifies it.

## Interface and implementation sequence

See `service_interfaces.md` for port and API contracts, `data_flow.md` for sequences, `database_design.md` for logical persistence, `dependency_analysis.md` for the empty-manifest audit, and `implementation_roadmap.md` for gated work. No downstream feature is implemented by this architecture document.
