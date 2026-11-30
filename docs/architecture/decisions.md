# Architecture decisions and open questions

## Accepted baseline decisions

### ADR-001: Gateway is the only protected inference entry point

**Decision:** All client inference and tool-intent requests pass through the backend gateway. The provider has no independent policy authority. **Reason:** One auditable enforcement path limits bypass and policy drift. **Consequence:** Provider calls occur only after a current allow; each tool intent is separately authorized.

### ADR-002: Logical services first; deployable boundaries stay explicit

**Decision:** Define Zero Trust, ML risk, RAG security and digital twin as separate ownership and trust boundaries, but begin with typed ports and mocks where implementations are unavailable. **Reason:** The scaffold does not establish working service processes or transports. **Consequence:** Do not claim independent services or use in-process imports across ownership areas as production integration.

### ADR-003: PostgreSQL durable, Redis ephemeral

**Decision:** PostgreSQL owns durable backend records; Redis is limited to TTL-backed ephemeral state. **Reason:** Audit/decision state must survive cache eviction. **Consequence:** Durable authorization/approval truth is read from PostgreSQL or its authoritative service, not cache alone.

### ADR-004: Transactional outbox and at-least-once events

**Decision:** Persist durable state and event intent atomically; publish asynchronously; consumers deduplicate. **Reason:** Avoid dual-write loss without a distributed transaction. **Consequence:** Event processing is idempotent and ordering is not assumed. Broker remains TBD.

### ADR-005: LangGraph is deferred

**Decision:** Use explicit application orchestration for the gateway's linear policy pipeline. Add LangGraph only for workflows that demonstrate durable branching, resumable state, or human approval orchestration needs that exceed ordinary service/application code. **Reason:** A graph framework adds runtime and state complexity without evidence of need in the empty scaffold.

### ADR-006: Do not implement other agents' domains in Phase 1

**Decision:** Phase 1 owns backend gateway, contracts and architecture only. Cross-service functionality is represented as typed ports and named mocks pending owners' implementations. **Reason:** Preserve explicit ownership and avoid duplicate security policy, ML, retrieval, twin and frontend implementations.

## Decisions needed before implementation

1. Confirm repository Git metadata and `feature/core-backend` checkout.
2. Choose dependency packaging/lock tool and async SQLAlchemy approach (async proposed).
3. Choose identity issuer/claims and internal service authentication mechanism.
4. Choose internal transport (HTTPS/mTLS REST proposed) and event broker/schema governance.
5. Specify tenant model, retention, raw prompt policy, audit integrity and approval separation rules.
6. Define inference/tool payload limits, quotas, deadlines and allowed model alias lifecycle.
7. Decide production behavior when risk, retrieval, audit, database or event publishing is unavailable.

## Candidate implementation decisions

- PostgreSQL is authoritative for scoped metadata. Migration 0006 adds a row-secured decision receipt. The terminal publication port reserves its receipt and every related notification in one transaction before fan-out. Redis distributes notifications across workers. Consumers deduplicate using stable event IDs.
- The provider registry accepts only a request-bound dispatch from the gateway after independent authorization. A timeout after dispatch leaves generation uncertain. A duplicate HTTP submission can invoke the provider again.
- The lightweight typed workflow runner bounds dependency execution and cancellation without adding LangGraph. It delegates permission decisions to the independent authorization port.
- The runtime dependency lock includes hashes. The backend development Compose configuration publishes a loopback port. Cline owns full-stack topology and deployment.

## Phase 2 candidate decisions (Devin — pending owner review)

- ADR-007: Security service owns identity verification, policy decisions, approvals, MCP review and audit integrity behind the frozen `GatewayServices`, `ApiAccess`, `DashboardAccess` and `DomainService` ports. Persistence uses a `SecurityStore` port; durable tables require a Codex-owned migration proposal.
- ADR-008: Built-in deterministic YAML policy engine is the first policy implementation. OPA remains an optional adapter behind the same port if rule complexity grows; no external policy service sits in the trusted path initially.
- ADR-009: Approval revalidation uses a fresh `authorize` evaluation that consults the approval store (no `InferenceRequest` schema change). Pending, expired, denied, self-approved or cross-tenant approvals never authorize execution.
- ADR-010: Audit consumes `gateway.SecurityEvent` through a composite publish fan-out and stores minimized, hash-chained, deduplicated records per organization. Full design: `security/docs/phase_02_architecture.md`.
