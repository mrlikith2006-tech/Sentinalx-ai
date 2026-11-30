# Phase 2 — Zero Trust and AI Agent Security architecture (Devin)

Status: proposed for owner review. Branch: `feature/agent-security`.
Contract baseline: shared contracts **1.0.0** (`backend/contracts/v1/`), backend Phase 1 candidate `0005bba`.

This document defines the security architecture, trust boundaries, module design,
implementation roadmap and measurable acceptance criteria for Phase 2. It does not
change frozen v1 contracts; any required contract change is listed under
"Contract change requests" and follows the approval process in
`backend/contracts/v1/README.md`.

## 1. Verified Phase 1 state and gaps relevant to this phase

Verified by inspection on 2026-11-29:

- `backend/` implements the gateway pipeline in
  `backend/core/security_gateway.py`: identity → security → privacy → rag →
  risk → authorize → (approval | dispatch) → validate_output → publish.
- All gateway dependencies are injected through `GatewayServices`
  (`backend/contracts/gateway.py`) and currently default to
  `mock_unavailable` (`backend/core/gateway_mocks.py`). `main.py` wires only
  `process` (provider registry) and `risk` (RiskEngine) plus `publish`
  (EventManager). **No `identify`, `authorize`, `request_approval`, `security`,
  `privacy`, or `rag` adapter exists** — these are the Phase 2 (and other
  owners') seams.
- REST access ports exist and fail closed: `ApiAccess.authenticate/authorize`
  (`backend/contracts/rest.py`) is consumed by `backend/rest_access.py`; when
  `app.state.api_access is None` every protected route returns 503.
  `DashboardAccess` (`backend/core/dashboard.py`) returns a scoped expiring
  `DashboardGrant` or denies the WebSocket with close 1008.
- The MCP review route already exists: `POST /api/v1/mcp` with
  `ToolReviewRequest{evidence_ref, tool_ref}` dispatches to a registered
  `DomainService` under action `mcp.submit`, returning 202 `ServiceReceipt`
  or 501 when no adapter is registered (`backend/rest_api.py`).
- Persistence holds only *references* (`approval_refs`, `audit_refs`,
  `policy_refs`, `agent_sessions`, `security_events`) owned by Codex
  migrations. There are no payload/state tables for approvals, policy
  decisions, sessions or audit chains.
- The event channel is `EventManager`: `publish(SecurityEvent)` →
  `gateway_event()` converts the record into versioned `Event` envelopes and
  fans out with dedup by stable `event_id` (`uuid5(decision_id, kind)`).

### Missing dependencies Phase 2 depends on (reported, not assumed)

| # | Gap | Owner | Phase 2 handling |
|---|-----|-------|------------------|
| D1 | No production `identify`/`authorize`/`request_approval` adapters wired into `GatewayServices` | Devin supplies adapters; Codex wires at composition | Provide adapters + a `security_app.py` composition module Claude Code can mount; keep gateway untouched |
| D2 | No durable approval/policy/session/audit state tables | Codex owns migrations | Define a `SecurityStore` port; ship deterministic in-memory and file-backed dev adapters; propose tables via contract change (see §8) |
| D3 | `publish` is a single callable; audit must not replace event fanout | Codex composition | Provide a composite publisher adapter (fan-out to EventManager + audit sink) as an owner-side utility |
| D4 | No identity issuer configured (`SENTINEL_*` has no issuer/JWKS settings) | Cline/ops for deployment; Devin for verification code | OIDC verifier takes issuer/JWKS URI via settings; dev profile uses a labeled synthetic issuer |
| D5 | Approval resolution path: gateway returns 202 with `approval_ref` but no route revalidates and executes | Codex owns dispatch semantics | Devin implements approval record/expiry/resolve checks and documents required reauthorization flow; flag contract question in §8 |
| D6 | `security`/`privacy`/`rag` gateway assessments belong to ML/Qwen | Other owners | Out of scope; policy engine consumes their `Check` results only as inputs to authorization |
| D7 | Python 3.12 required; local interpreter is 3.11.9 | Environment | Code targets 3.12; tests must run under 3.12 in CI (Copilot) |

## 2. Design principles

1. **Deny by default.** Missing, expired, malformed, unverifiable or
   unavailable identity/policy/approval evidence produces deny or
   `approval_required`, never allow. Every failure path is explicit.
2. **Independence.** The policy decision is computed by the security service
   from verified inputs only. Caller-supplied roles, trust scores, tenant
   claims, model output and retrieved content are untrusted data, never
   authority.
3. **Binding.** Authorization binds to the immutable `(Context,
   InferenceRequest, Risk)` triple for the current `decision_id`. Evidence
   from another request, tenant or decision is rejected.
4. **No silent execution.** Approval-required state persists an expiring,
   single-decision-bound record. Pending, denied, expired or foreign-tenant
   approvals can never authorize execution.
5. **Minimized audit.** Audit records carry references, hashes, stage names,
   outcomes and timestamps — never prompts, credentials, tokens or payloads.
6. **Fail closed for authorization, fail safe for optional enrichment.**
   Identity/policy/approval/audit-mandatory failures stop processing;
   optional signals degrade to reduced coverage per the risk contract.
7. **Explicit mocks.** Every mock/stub adapter is named `Mock*`/`Synthetic*`,
   deterministic, labeled, and cannot produce an allow in production
   profiles.

## 3. Trust boundaries

```mermaid
flowchart LR
    subgraph Clients["Untrusted clients & agents"]
        C[User / Agent client]
        T[Tool / MCP client]
    end

    subgraph Edge["Backend edge (Codex)"]
        GW[SecurityGateway<br/>orchestration only]
        REST[REST / WS access checks]
        EV[EventManager<br/>versioned fanout]
    end

    subgraph ZT["Zero Trust security service (Devin)"]
        ID[identity/<br/>OIDC & workload verification]
        PEP[zero_trust/<br/>policy decision point]
        APR[human_approval/<br/>approval lifecycle]
        MCP[mcp_gateway/<br/>tool review]
        AUD[audit/<br/>hash-chained evidence]
    end

    subgraph Owners["Other owner domains"]
        ML[ml_engine signals]
        KS[knowledge_security checks]
        DP[(PostgreSQL<br/>reference metadata)]
    end

    C -- bearer credential --> GW
    C -- bearer credential --> REST
    T -- review submission --> REST
    GW -- identify(credential) --> ID
    GW -- authorize(ctx, req, risk) --> PEP
    GW -- request_approval(...) --> APR
    REST -- ApiAccess/DashboardAccess --> ID
    REST -- mcp.submit --> MCP
    GW -- publish(SecurityEvent) --> AUD
    GW -- publish(SecurityEvent) --> EV
    PEP -. consumes .-> ML
    PEP -. consumes .-> KS
    ID & PEP & APR & AUD -. store port .-> DP
```

Boundary rules:

- The gateway never trusts `Identity` fields produced anywhere except the
  verified `identify` callable; it already enforces `agent_ref` match
  (`security_gateway.py:77`).
- The security service never executes tools or inference; it returns
  decisions, receipts and audit records only.
- Downstream services (ML, RAG, twin) are evidence producers. Their outputs
  cannot grant permission; only the policy engine maps evidence + policy to
  `allow|deny|approval_required`.
- PostgreSQL schema changes remain Codex-owned; the security service talks to
  persistence through its own `SecurityStore` port so it stays deployable
  independently.

## 4. Module design

### 4.1 `security/identity/` — authentication & workload identity

Ports (typed, async):

```python
class IdentityVerifier(Protocol):
    async def verify(self, credential: str) -> VerifiedPrincipal: ...

class WorkloadVerifier(Protocol):
    async def verify(self, credential: str) -> VerifiedPrincipal: ...
```

`VerifiedPrincipal` carries `organization_id`, `agent_ref` (or subject ref),
scopes, `authn_method`, expiry — mapped to contract `Identity` at the edge.
It is an internal richer type; only the frozen `Identity` crosses the
boundary.

Implementations:

- `OidcIdentityVerifier` — validates JWT bearer tokens against a
  Keycloak-compatible issuer: signature via JWKS (cached, bounded refresh),
  `iss`, `aud`, `exp`/`nbf`, `azp`/client binding, tenant claim →
  `organization_id`, agent/workload claim → `agent_ref`. Revocation checked
  via introspection or a bounded negative-cache when configured; default is
  fail-closed on unverifiable revocation state for high-risk actions.
  Clock skew bounded (≤30 s). All crypto via `PyJWT[crypto]`/`authlib`
  (dependency decision recorded in §8).
- `StaticTokenVerifier` — development/testing only, constant-time token
  comparison (`secrets.compare_digest`), explicit `SENTINEL_SECURITY_ENV`
  gate; refuses to run when environment is `production`.
- `MockIdentityVerifier` — deterministic synthetic identities for tests;
  always labeled.

Session management (`session_manager.py`): short-lived session records bound
to `(principal, agent_ref, authn_method)` with expiry and revocation list;
used for continuous verification between calls, not as a bearer-token
substitute.

Trust score (`trust_score.py`): computed *signal* (never authority) combining
credential strength, session age, recent denials and policy hits; exposed as
evidence to the policy engine, clamped [0,1], with explicit
`available|unavailable` status.

Agent registry (`agent_registry.py`): org-scoped registry of known agent
references, credential bindings and lifecycle state (`active|suspended|
revoked`). A `agent_ref` not registered/active for the tenant is rejected
before assessment — this is the "forged agent reference" control from the
handoff.

### 4.2 `security/zero_trust/` — policy decision point

`PolicyEngine.authorize(ctx, request, risk) -> Authorization` implements the
frozen `authorize` port:

- Inputs are only verified objects: `Context` (org, agent, request/decision
  ids), validated `InferenceRequest`, contract `Risk`, trust signal, session
  state, agent registry state.
- Decision pipeline (all steps mandatory, any failure ⇒ deny):
  1. **Identity freshness** — session/credential still valid at decision time.
  2. **Agent state** — registered, active, not suspended/revoked.
  3. **Action policy** — `inference.generate` allowlist, model alias
     allowlist, tenant policy version lookup.
  4. **Risk thresholds** — policy-defined bands on `Risk.score`; missing or
     `UNKNOWN`-equivalent evidence follows the configured fail mode
     (default deny for protected actions).
  5. **Approval rules** — actions/resources flagged `approval_required`
     (e.g., elevated models, bulk retrieval, new tool refs) produce
     `approval_required`, never allow.
- `Authorization.policy_version` is a content hash of the evaluated policy
  bundle (`sec-policy/<version>`), stable and auditable.

Policy representation (`security/policies/`): versioned YAML rule packs
(`default_policy.yaml`, `agent_permissions.yaml`, `privacy_policy.yaml`
scaffolds exist) compiled to an internal decision table. **OPA is not
adopted in the first implementation**: the rule set is small, deterministic
and needs no external service in the trusted path; an `OpaPolicyEngine`
adapter behind the same port is a documented option if rule complexity
grows (decision recorded in §8). YAML is untrusted input — parsed with
schema validation, no arbitrary code, bounded size.

`AccessControl` / `PermissionManager` implement the REST-side
`ApiAccess.authorize(identity, action, resource_id)` and scope checks:
action strings (`mcp.submit`, `events.read`, `risk.read`, …) mapped to
permissions per org/agent; resource-scoped checks verify tenant ownership.

`ContinuousVerification` re-checks session revocation, agent state and
credential expiry at each protected call and on a bounded interval for
long-lived sessions; revocation takes effect on the next decision.

### 4.3 `security/human_approval/`

`ApprovalEngine.request_approval(ctx, request, authorization) -> Approval`
implements the frozen `request_approval` port:

- Creates an approval record bound to `(organization_id, agent_ref,
  decision_id, request_id, action, resource_hash, policy_version,
  requested_at, expires_at)`. The resource binding uses a SHA-256 hash of
  the canonical request — the record never stores prompt content.
- TTL bounded (default 15 min, configurable, max 24 h); single-use;
  organization-scoped.
- `resolve(approval_ref, approver_identity, decision)` validates: exists,
  same tenant, not expired, not already resolved, approver ≠ requester
  (separation of duties — enforced by comparing verified identities), and
  the presented request still matches the bound hash.
- `check(approval_ref, ctx, request)` is the revalidation hook for any
  execution path: returns usable only for `approved`, unexpired,
  same-tenant, same-request-hash approvals. **Pending or expired approvals
  can never execute** — there is no code path that treats absence of a
  denial as permission.

`ApprovalWorkflow` persists via `SecurityStore` and emits
`approval.requested`/resolved audit records. Storage port (owner adapter):

```python
class SecurityStore(Protocol):
    async def put_approval(self, record: ApprovalRecord) -> None: ...
    async def get_approval(self, org: UUID, ref: UUID) -> ApprovalRecord | None: ...
    async def resolve_approval(self, org: UUID, ref: UUID, ...) -> bool: ...
    async def append_audit(self, record: AuditRecord) -> AuditLink: ...
    async def audit_chain_head(self, org: UUID) -> AuditLink | None: ...
```

Dev/test adapters: `InMemorySecurityStore` (deterministic),
`FileSecurityStore` (JSONL, dev only). Production Postgres adapter is a
**contract change request** (§8) since tables are Codex-owned.

### 4.4 `security/mcp_gateway/`

- `ToolRegistry` — org-scoped registry of tool references with capability
  metadata, risk class and approval requirements. Unknown `tool_ref` in the
  verified tenant ⇒ review rejected.
- `ToolValidator` — schema/size/deadline validation of review submissions;
  rejects malformed refs before any state change.
- `McpReviewService` implements `DomainService.submit` for operation
  `mcp.submit`: authenticates via `ApiAccess`, validates
  `ToolReviewRequest`, records a **review submission receipt**
  (`ServiceReceipt{operation_id, status:"accepted"}`) — explicitly *not* a
  tool execution and *not* an authorization grant. Review outcomes are
  recorded through the audit chain.
- `authorization.py` maps MCP tool risk classes to policy actions so a later
  execution request can be independently authorized; this service never
  executes tools.

### 4.5 `security/audit/`

- `AuditLogger` consumes `gateway.SecurityEvent` records through the
  `publish` port (owner adapter — see D3). Each record is minimized: keeps
  `request_id`, `decision_id`, `identity` refs, `occurred_at`, `stages`,
  `result`, `policy_version`; hashes the canonical record; drops any field
  outside the allowlist.
- **Append-only hash chain** per organization: each `AuditRecord` stores
  `seq`, `prev_hash`, `record_hash`, `org`, `kind`, timestamps. Chain head
  is retained; tampering with any link breaks verification from that point.
- `IntegrityVerifier` recomputes the chain, verifies linkage, sequence
  monotonicity and digest correctness; reports first divergent `seq`.
  Periodic checkpoint signing is a deployment concern (key management is
  Cline/ops); the verifier accepts an external checkpoint anchor.
- **Idempotent replay**: `event_id`/`decision_id` dedup — replaying the same
  stable identifier returns the existing record without creating duplicate
  evidence (handoff requirement).
- `EventHistory` provides org-scoped read of audit references for the
  existing `GET /api/v1/audit` metadata route (adapter over `SecurityStore`).

### 4.6 `security/policies/`

Versioned YAML policy packs (see §4.2). Files already scaffolded:
`default_policy.yaml`, `agent_permissions.yaml`, `privacy_policy.yaml`.
Loaded through a validating loader; `policy_version` reported in every
`Authorization` is derived from content so any policy change is visible in
decision receipts.

## 5. Contract bindings

| Frozen contract element | Security implementation |
|---|---|
| `GatewayServices.identify` | `OidcIdentityVerifier`/`StaticTokenVerifier` adapter → `Identity` |
| `GatewayServices.authorize` | `PolicyEngine.authorize` → `Authorization` |
| `GatewayServices.request_approval` | `ApprovalEngine.request_approval` → `Approval` |
| `GatewayServices.publish` | Composite: `EventManager.gateway_event` + `AuditLogger.record` |
| `ApiAccess` (REST) | `RestAccessAdapter` over identity+policy services |
| `DashboardAccess` (WS) | `DashboardAccessAdapter` issuing ≤5 min org-scoped grants |
| `DomainService` `mcp.submit` | `McpReviewService` → `ServiceReceipt` |
| `SecurityEvent` consumption | `AuditLogger` (minimized, hash-chained, dedup) |

Error mapping follows the `gateway` profile: invalid credential →
`InvalidCredential` (401), policy deny → `ApiError(403,
"authorization_denied")`, unavailable verifier → exception → 503
`dependency_unavailable`, deadline → `TimeoutError` → 503 `timeout`.
All adapter calls are bounded by the gateway's own 3 s per-call timeout;
the security service additionally enforces internal deadlines ≤2 s for
policy evaluation and ≤1 s for store reads where possible.

## 6. Sequence: protected inference decision

```mermaid
sequenceDiagram
    participant C as Client
    participant GW as SecurityGateway (Codex)
    participant ID as identity (Devin)
    participant PEP as policy engine (Devin)
    participant APR as approvals (Devin)
    participant AUD as audit (Devin)
    participant EV as EventManager (Codex)
    participant ML as ML/RAG owners

    C->>GW: POST /v1/inference (bearer)
    GW->>ID: identify(credential)
    ID-->>GW: Identity (verified org+agent)
    GW->>GW: agent_ref match check
    GW->>ML: security/privacy/rag assessments
    ML-->>GW: Check results
    GW->>ML: risk(ctx, request)
    ML-->>GW: Risk (evidence only)
    GW->>PEP: authorize(ctx, request, risk)
    alt deny
        PEP-->>GW: Authorization deny + policy_version
        GW->>AUD: publish(SecurityEvent result=authorization_denied)
        GW-->>C: 403 authorization_denied
    else approval_required
        PEP-->>GW: Authorization approval_required
        GW->>APR: request_approval(...)
        APR-->>GW: Approval(approval_ref) [202, no execution]
        GW->>AUD: publish(SecurityEvent result=approval_required)
        GW-->>C: 202 + approval_ref
    else allow
        PEP-->>GW: Authorization allow + policy_version
        GW->>GW: dispatch provider (single-use scope)
        GW->>AUD: publish(SecurityEvent result=allow)
        GW-->>C: 200 Decision
    end
    AUD->>EV: composite fanout (events + audit chain)
```

Approval resolution is a separate authorized flow (§4.3); the gateway
contract intentionally contains no auto-execute path.

## 7. Implementation roadmap

Work proceeds in reviewable increments on `feature/agent-security`. Each
step lands with `security/tests/` coverage. Order respects dependencies:
ports/types → identity → policy → approvals → MCP → audit → adapters.

| Step | Deliverable | Acceptance check (measurable) |
|---|---|---|
| S0 | `security/` package skeleton: `__init__.py`, `config.py` (pydantic-settings style, `SENTINEL_SECURITY_*`), shared types | Import clean on Python 3.12; no secrets in config; ruff/pyright clean for new files |
| S1 | `identity/`: `IdentityVerifier`/`WorkloadVerifier` ports, `OidcIdentityVerifier` (JWKS cache, iss/aud/exp/nbf checks, revocation hook), `StaticTokenVerifier` (dev-gated), `MockIdentityVerifier`, `agent_registry`, `session_manager`, `trust_score` | Forged/expired/wrong-aud/wrong-iss/wrong-tenant tokens rejected; agent_ref mismatch rejected before assessment; revocation effective next call; 100% of negative cases covered by tests |
| S2 | `zero_trust/`: `PolicyEngine` (5-step pipeline), YAML policy loader + validator, `AccessControl`/`PermissionManager` for `ApiAccess`, `ContinuousVerification` | Deterministic decisions for fixture matrix; zero-score + denied policy ⇒ no dispatch path reachable; policy_version stable per bundle; unknown action/model/agent ⇒ deny |
| S3 | `human_approval/`: `ApprovalEngine`, `ApprovalWorkflow`, `SecurityStore` port + `InMemory`/`File` adapters | Expired/pending/foreign-tenant/already-resolved/self-approved approvals never usable; approval bound to request hash; separation of duties enforced; TTL bounds enforced |
| S4 | `mcp_gateway/`: `ToolRegistry`, `ToolValidator`, `McpReviewService` (`mcp.submit`) | Valid review ⇒ 202 `ServiceReceipt`; unknown tool_ref/evidence_ref ⇒ rejection; receipt is review-submission only (documented + tested); no execution path exists |
| S5 | `audit/`: `AuditLogger` (SecurityEvent consumer), hash-chained `SecurityStore` records, `IntegrityVerifier`, dedup replay | Replay same `event_id` ⇒ no duplicate; tamper one record ⇒ verifier pinpoints divergence; records contain no prompt/credential fields (schema-enforced); outage behavior explicit |
| S6 | Adapters & composition: `RestAccessAdapter` (`ApiAccess`), `DashboardAccessAdapter`, composite publish fan-out, `security_app.py` wiring module for Claude Code | 401/403/503 mapping matches REST contract; WS grant ≤5 min scoped; composite publisher preserves EventManager behavior; wiring module mounts without touching `backend/` files |
| S7 | `security/tests/` full suite + `security/Dockerfile` + `security/requirements.txt` pinned | `pytest security/tests` green on 3.12; Dockerfile builds non-root (or documented pending Cline topology); no test uses real credentials |
| S8 | Contract-change proposals (§8) filed; handoff notes updated | Codex + affected owners can review proposals; no frozen file modified |

## 8. Contract change requests (proposals only — no frozen file modified)

1. **CR-1 (Codex): durable security state.** Propose Alembic tables for
   approval lifecycle, policy-decision receipts, agent sessions and the
   audit hash chain (org-scoped, RLS like existing tables). Until then the
   `SecurityStore` port ships with dev adapters and production wiring is
   explicitly unavailable (fail closed).
2. **CR-2 (Codex): approval execution semantics.** The gateway returns 202
   on `approval_required` but defines no re-submission path carrying
   `approval_ref`. Propose either (a) `InferenceRequest` extension with an
   optional `approval_ref` field that `authorize`/`request_approval`
   revalidates, or (b) a documented client re-submit flow where a fresh
   `authorize` call must return `allow` only when a valid approval exists.
   Option (b) requires no schema change and is implementable today: the
   policy engine checks the approval store during `authorize`. **Preferred:
   (b)** — zero contract churn; recorded for Codex review.
3. **CR-3 (Codex): composite publish.** Confirm the composition root may
   wrap `services.publish` with an owner fan-out (EventManager + audit)
   without changing `GatewayServices`.
4. **CR-4 (Codex/Cline): identity configuration.** Add
   `SENTINEL_SECURITY_ISSUER`, `SENTINEL_SECURITY_JWKS_URI`,
   `SENTINEL_SECURITY_AUDIENCE` to `.env.example`/settings when the issuer
   is provisioned. Not required for dev-profile synthetic issuer.

## 9. Measurable acceptance criteria (Phase 2 exit)

Functional:

- AC-1: Every `GatewayServices` port assigned to Devin (`identify`,
  `authorize`, `request_approval`, `publish` audit leg, `ApiAccess`,
  `DashboardAccess`, `mcp.submit`) has a working implementation and a named
  mock; mocks cannot allow in production profile.
- AC-2: Forged agent reference, expired/invalid credential, cross-tenant
  access, revoked session/agent, and policy denial each produce the
  contract-mapped error (401/403/503) — verified by automated tests.
- AC-3: `approval_required` ⇒ HTTP 202, `approval_ref` returned, **zero**
  provider dispatch (assert via dispatch-scope spy).
- AC-4: Pending, expired, denied, self-approved or foreign-tenant approvals
  never produce an allow; approved+unexpired+matching-hash approval is the
  only usable state.
- AC-5: Audit chain verifies end-to-end; single-record tamper detected at
  exact `seq`; replay dedup confirmed; audit outage surfaces as
  `audit_unavailable`/503 per gateway profile — never silent success.
- AC-6: MCP review returns 202 receipt for valid submissions and rejects
  unknown refs; no code path executes a tool.

Quality:

- AC-7: `pytest security/tests` passes on Python 3.12 with no skips for
  implemented features; coverage report produced for `security/`.
- AC-8: Pyright/ruff clean on new files; no frozen contract file modified
  (verified by `python -m backend.contracts.v1.validate` still passing).
- AC-9: No secrets, real credentials, prompts or personal data in code,
  fixtures, logs or docs; `.env.example`-style placeholders only.
- AC-10: All deterministic behaviors documented; every mock labeled
  `Mock*`/`Synthetic*`; readiness states reported honestly (implemented /
  mock_only / unavailable).

## 10. Explicit non-goals

- No changes to `backend/` production code, frozen contracts, other owners'
  domains (ML detectors, RAG/privacy checks, twin, frontend, CI).
- No final system integration — Claude Code owns composition; this phase
  delivers owner-side adapters and a wiring module only.
- No offensive security testing; all verification uses synthetic
  identities/data in isolated environments.
- No production deployment claims; PostgreSQL/Redis/Keycloak integrations
  are adapter-ready but deployment evidence belongs to Cline/Copilot.
