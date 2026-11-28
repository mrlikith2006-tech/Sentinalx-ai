# Database architecture (logical proposal)

## Stores and responsibilities

| Store | Purpose | Source of truth? | Retention / consistency |
|---|---|---|---|
| PostgreSQL | Tenants/principal references, policy versions or references, request/decision metadata, approval state, audit metadata, outbox, idempotency records requiring durability. | Yes for backend-owned durable records. | ACID per service transaction; tenant-scoped rows; retention by data class; backups and migrations required. |
| Redis | Short-lived sessions/cache, rate-limit counters, ephemeral locks and low-risk idempotency acceleration. | No | TTL required; loss must not erase audit or authorization truth. Never treat cached allow as durable authority. |
| Vector store | Embeddings and indexed knowledge sources, if selected by RAG owner. | Owned by knowledge-security service | Outside backend ownership. Isolation and authorization filters are required per tenant/source. |
| Event broker | Fan-out of committed events. | No; PostgreSQL outbox is delivery source | At-least-once; deduplication and replay policy required. Broker technology is undecided. |

## Logical entities

- `tenant`: tenant identifier, status, configuration reference, created/updated timestamps.
- `principal_ref`: opaque external identity subject and issuer; no password or raw credential storage in this table.
- `policy_ref`: policy ID, immutable version, owner, content hash, activation interval and status. Policy source/authority belongs to the security owner.
- `security_decision`: decision ID, request ID, tenant/principal references, requested action/resource, outcome, reason codes, policy version, risk/model version references, timestamps and correlation IDs.
- `approval`: approval ID, decision ID, status, requested scopes, requester, approver references, expiry and resolution metadata. Enforce separation of requester/approver where policy requires it.
- `audit_record`: append-only event metadata, integrity-chain or signature reference, schema version, classification, previous-record hash, event hash and timestamp. Audit owner defines cryptographic mechanics.
- `outbox_event`: event ID/type/version, tenant, payload reference or minimized JSON payload, created/delivered timestamps, attempt count and status.
- `idempotency_record`: tenant + principal + key uniqueness, request fingerprint, decision/response reference and expiry.

All records with tenant data carry `tenant_id`; queries use repository methods requiring tenant context. Enforce database constraints and, when practical, PostgreSQL row-level security as defense in depth. Database roles are separate for migrations, backend runtime, read-only support and outbox relay. Runtime roles have no DDL privileges.

## Transaction and migration rules

Persist a decision/audit metadata row and outbox event atomically. A relay publishes outbox events and marks delivery; consumers deduplicate by stable event ID. Never make network calls while holding a database transaction open. Use additive expand/migrate/contract schema changes and versioned Alembic migrations (SQLAlchemy is selected; Alembic dependency is proposed). Backups, restore drills, encryption configuration, retention jobs, and deletion/legal-hold semantics require operator policy and are not implemented in this scaffold.

## Open data decisions

Confirm whether policy content is stored here or only referenced; expected request/event volume and retention; audit integrity design; PostgreSQL RLS strategy; broker and schema registry; and whether idempotency response replay may include any user payload. Avoid storing raw prompts/completions by default.
