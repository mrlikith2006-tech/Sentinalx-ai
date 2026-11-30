# Devin — Zero Trust — contract 1.0.0

**Ownership:** security/. Implement identity verification, independent policy decisions, approval tracking, MCP review and audit integrity. Codex owns dispatch, transport and metadata persistence.

> **Verification status (2026-11-30): Phase 2 is NOT complete.** Independent
> review found high-severity cross-tenant lifecycle, attribute-overwrite,
> approval-execution, audit-dedup, MCP-review-contract, and S6-composition
> gaps. The interface descriptions below are the intended design; see
> `PHASE_2_COMPLETION_REPORT.md` for actual results, defect IDs, and exit
> conditions. Do not wire these adapters into production or treat them as a
> completed security baseline.

| Contract ID | Responsibility and acceptance check |
|---|---|
| identity | Verify issuer, audience, expiry, revocation and workload binding. Return Identity only for verified credentials. Reject a forged agent reference before assessments. |
| authorization | Bind Authorization to the current context, immutable request and risk evidence. A zero-score request with a denied policy must produce no provider call. |
| human-approval | Given a decision requiring review, persist an expiring request bound to subject/action/resource; return Approval.approval_ref. Pending or expired approval must never execute the action. |
| mcp | Review tool_ref and evidence_ref in the verified tenant. An accepted receipt represents review submission only. Do not execute a tool through this interface. |
| audit | Consume SecurityEvent from the gateway's publication bridge and retain minimized evidence. Deliver audit metadata through the documented event channel or an owner adapter. Replay the same stable identifier without creating duplicate audit evidence. |

## Dependencies, security and readiness

Gateway context, identity issuer, policy store and owner-controlled approval/audit sinks. ApiAccess.authenticate(credential) → Identity and authorize(Identity, action, resource_id?) → bool also secure REST. DashboardAccess(credential) → scoped expiring grant or None secures subscriptions. Test 401/403, cross-tenant denial, expired grants, 202 with no provider dispatch and audit outage. Phase 1 provides event delivery and audit references; integrity verification is owner work.

## Bound specifications

The [exchange catalog](../../backend/contracts/v1/examples.json) pairs each ID above with named input/output schemas and synthetic requests and responses. The assigned [protocol profiles](../../backend/contracts/v1/README.md) define transport, errors, deadlines and security behavior. The [dependency and readiness matrices](matrices_v1.md) identify missing implementations. For a missing domain adapter expect 501 only after successful access checks; an unavailable mandatory gateway adapter fails closed. Examples and stand-ins must be labeled synthetic. Breaking changes follow the v1 approval and parallel-version process in the contract index.

---

# Phase 2 implementation — service interface specification (Devin, S1–S7)

The interfaces below describe the intended Phase 2 design for the modules
implemented under `security/` on branch `feature/agent-security`. They consume
Phase 1 frozen contracts **without modification**; no breaking contract changes
were introduced. In-memory stores are dev/test adapters — durable Postgres
persistence is Codex-owned (contract-change request CR-1, still open). Python
3.12 target; verified on 3.11 locally. Items marked “Verified gap” are not
accepted behavior; see the status block above.

Shared conventions: UTC timestamps, UUID ids, `extra="forbid"` Pydantic v2
models, org-scoped everything, fail-closed on missing/unavailable inputs,
no plaintext credentials anywhere (fingerprints/hashes only).

## 1. Agent identity verification

- **Module**: `security.identity.authentication` — `OidcIdentityVerifier`,
  `GatewayIdentityAdapter`, `ServiceIdentityValidator`.
- **Responsibility**: verify OIDC/JWT credentials (issuer, audience, exp/nbf,
  signature via JWKS, kid) and map to `VerifiedPrincipal`; adapt to the
  frozen `identify` port returning `gateway.Identity`. **Verified gap:**
  `jti` is parsed but is not required and has no replay/revocation check; for
  `typ=agent`, `sub` is not required to equal `agent_ref` (see report D-12).
- **Request**: `credential: str` (bearer token). **Response**:
  `VerifiedPrincipal{subject_ref, organization_id, agent_ref,
  principal_kind, credential_ref}` or `Identity{organization_id, agent_ref}`.
- **Authn**: the credential itself. **Authz**: n/a (authentication only).
- **Errors**: `AuthenticationError` taxonomy (`InvalidToken`, `ExpiredToken`,
  `UnknownKey`, `IssuerMismatch`, `AudienceMismatch`, `AgentNotActive`,
  `CrossTenantReference`, `ServiceIdentityRejected`); the adapter currently
  maps all of them to `InvalidCredential` → 401. **Verified gap:** a JWKS
  outage (`jwks_unavailable`) must map to 503, not 401 (report D-14).
- **Timeouts**: JWKS fetch bounded; verification is local CPU only.
- **Failure behavior**: any failure denies — never partially trusts claims.
- **Dependencies**: PyJWT + `cryptography`; `StaticJwksProvider`/
  `HttpJwksProvider`.
- **Synthetic example**: RS256 JWT, iss `https://idp.synthetic.test`,
  aud `sentinelai-x`, sub = agent UUID → `Identity`.
- **Version**: contract `identify` v1.0.0 unchanged.
- **Acceptance**: forged/expired/wrong-iss/wrong-aud/unknown-kid/suspended/
  revoked/cross-tenant all rejected; only ACTIVE agents authenticate.

## 2. Agent registration

- **Module**: `security.identity.agent_registry` — `AgentRegistry`,
  `IdentityStore` port.
- **Responsibility**: register/deregister agents, lifecycle transitions
  (REGISTERED→ACTIVE→SUSPENDED→REVOKED/EXPIRED), org isolation, ownership
  metadata, capability declarations, credential binding/rotation/revocation,
  identity history + events.
- **Request**: `AgentDraft{name, organization_id, owner_ref, capabilities,
  credential_ref}` + actor. **Response**: `AgentRecord`.
- **Authn**: actor principal. **Authz**: `agents.register`/`agents.lifecycle`
  scopes; agents cannot self-register or declare privileged capability
  namespaces (`identity.`, `policy.`, `approval.`, `audit.`, `admin.`,
  `agents.`, `session.`); human-only suspension.
- **Errors**: `AgentNotFound`, `StateConflict`, `ScopeDenied`,
  `CapabilityDenied`, `CredentialExpired/Revoked`.
- **Timeouts**: in-process; store I/O bounded by adapter.
- **Failure**: optimistic versioning conflicts → `StateConflict`; unknown
  org refs rejected.
- **Dependencies**: `IdentityStore` port (in-memory dev adapter).
- **Synthetic example**: human actor registers `agent-bot` with
  `["inference.generate"]` → REGISTERED; `activate` → ACTIVE.
- **Version**: internal API v0.1; no contract change.
- **Acceptance**: 48 identity tests cover every transition + isolation rule.

## 3. Session validation

- **Module**: `security.identity.session_manager` — `SessionManager`,
  `SessionStore` port; `SessionManagerVerifier` adapter for continuous checks.
- **Responsibility**: opaque short-lived sessions (SHA-256 fingerprint at
  rest), TTL clamp 30s–15min, expiry/revocation, per-agent/per-credential
  revocation, continuous-verification hook.
- **Request**: `VerifiedPrincipal` → `open()`; `session_id`+org → `get()`/
  `validate()`. **Response**: opaque token + `SessionRecord`.
- **Authn**: principal from interface 1. **Authz**: session bound to
  agent_ref+credential_ref+org.
- **Errors**: `SessionNotFound`, `SessionExpired`, `SessionRevoked`,
  `SessionStateConflict`.
- **Timeouts**: n/a (local). **Failure**: closed — unknown/expired/revoked
  sessions never validate.
- **Dependencies**: none beyond store port.
- **Synthetic example**: `open(principal)` → token; `validate` → ACTIVE;
  after `revoke` → `SessionRevoked`.
- **Version**: internal v0.1.
- **Acceptance**: fingerprint-only storage, TTL clamps, revocation paths tested.

## 4. Authorization evaluation (policy engine)

- **Module**: `security.zero_trust.policy_engine` + `policy.py` —
  `PolicyManager`/`PolicyEngine`, `PolicyEvaluator`, `PolicyStore` port;
  `GatewayAuthorizationAdapter` implements frozen `authorize(ctx, request,
  risk) -> Authorization`.
- **Responsibility**: deterministic RBAC+ABAC evaluation over verified
  context; deny-by-default; explicit deny precedence; priority ordering;
  org isolation as hard boundary; risk as evidence only (never grants);
  decisions `ALLOW/DENY/REQUIRE_APPROVAL/UNAVAILABLE`.
- **Request**: `AuthorizationRequest{organization_id, subject_ref, action,
  resource, subject_attributes, request_attributes, risk, session_valid}`.
  **Response**: `PolicyDecision{outcome, reason_codes, policy_version,
  policy_hash, matched_rules, missing_attributes}`; adapter maps to
  `Authorization{outcome: allow|deny|approval_required, policy_version}`.
- **Authn**: verified `Context` from gateway. **Authz**: this IS the
  authorization; caller-supplied role/tenant/capability fields are ignored —
  org derives from verified identity only.
- **Errors**: `PolicyUnavailable` (no active bundle → adapter raises →
  gateway 503), `PolicyError`, `PolicyConflict`, `PolicyPermissionDenied`.
- **Timeouts**: pure in-process evaluation; attribute resolver bounded 2s.
- **Failure**: `UNAVAILABLE` never maps to allow; evaluation exceptions →
  `UNAVAILABLE` decision → fail closed.
- **Dependencies**: `PolicyStore` port; optional `attribute_resolver`
  (S6 wires AgentRegistry).
- **Synthetic example**: bundle v1.0.0, rule allow `inference.generate`
  when `resource.id=local` + `risk.score<0.25` → `Authorization(allow,
  "1.0.0")`.
- **Version**: frozen `authorize` port v1.0.0 unchanged; internal decision
  enum is uppercase, wire mapping explicit.
- **Acceptance**: 36 policy tests — deny default, deny precedence,
  priorities, org isolation, risk-never-grants (validation-enforced),
  missing-info deny, session gating, lifecycle, YAML loading.

## 5. Permission management

- **Module**: `security.zero_trust.permission_manager` +
  `access_control` + `continuous_verification`.
- **Responsibility**: scoped grants (resource/action/session-bound/expiring),
  inheritance with restrictions, least privilege, two-human approval for
  privileged permissions, revocation, events+history, version-keyed
  decision cache with expiry-bounded entries, `ContinuousVerifier`.
- **Request**: `GrantDraft{subject_ref, permission, resource_type?,
  resource_id?, action?, expires_at?, session_bound?}` + actor.
  **Response**: `PermissionGrant` / `AccessDecision{permitted, reason,
  grant_ids, restriction_ids, inheritance_path}`.
- **Authn**: actor principal. **Authz**: `permissions.manage|request|
  approve` scopes; **agent principals can never manage permissions**;
  privileged grants (`permissions.manage`, `policies.manage`,
  `agents.manage`) need a *different* human approver.
- **Errors**: `PermissionDenied`, `InvalidGrant`, `GrantNotFound`.
- **Timeouts**: in-process; cache TTL 5s + grant-expiry bound.
- **Failure**: revoked/expired grants unreachable via stale cache (version
  bump); restrictions deny before grants; checker failures fail closed.
- **Dependencies**: `PermissionStore` port; optional session/state verifiers.
- **Synthetic example**: grant `tools.invoke` scoped `resource_id="echo"`
  → `check(...).permitted=True`; revoke → next check `False` (no stale hit).
- **Version**: internal v0.1.
- **Acceptance**: 25 tests — all 8 permission classes, scoping, expiry,
  session binding, inheritance/restriction, self-management denial,
  self-approval denial, cache invalidation, cross-tenant isolation.

## 6. Policy evaluation & administration

- **Module**: same `PolicyManager` (lifecycle) + `security.policies.config`
  (pack loading).
- **Responsibility**: `PolicyBundle` versioning (semver + sha256 content
  hash), validation (`validate_bundle`), human-approved updates
  (propose→approve→activate; approver≠proposer, human-only), rollback,
  change history; YAML pack loading + consistency checks + dev/prod
  environment marking.
- **Request**: `PolicyBundle` + actor. **Response**: `PolicyDecision` /
  `PolicyChangeRecord` history.
- **Authn**: actor principal. **Authz**: `policy.propose|approve|activate|
  read` scopes; approve/activate human-only; cross-org proposals rejected.
- **Errors**: `PolicyPermissionDenied`, `PolicyConflict` (dup version),
  `PolicyError` (invalid bundle — e.g. risk-only allow rejected).
- **Timeouts**: in-process. **Failure**: invalid policies rejected at
  propose; only one active bundle per org; superseded on activate.
- **Dependencies**: `PolicyStore`; packs in `security/policies/`.
- **Synthetic example**: `default_policy.yaml` v1.1.0 → propose by ops,
  approve by different human, activate → evaluations use it.
- **Version**: internal v0.1; pack schema documented in YAML comments.
- **Acceptance**: lifecycle/history/rollback/risk-only-allow tests + 10
  config-pack tests.

## 7. Agent trust assessment

- **Module**: `security.identity.trust_score` — `TrustScorer`,
  `TrustConfig`, `TrustStore` port.
- **Responsibility**: deterministic baseline trust scoring → bounded
  `TrustAssessment{score, classification, factors, missing_signals,
  fresh_until}`; classifications VERIFIED/LIMITED/RESTRICTED/SUSPENDED/
  UNKNOWN; human adjustments (bounded, expiring, human-only); history+events.
- **Request**: `TrustSignals{identity_verified, session_valid,
  policy_compliance_rate, authorized_activity_count_30d, open_incident_refs,
  signal_age_seconds, service_available, ...}`. **Response**:
  `TrustAssessment`.
- **Authn**: n/a (evidence producer). **Authz**: none — output is evidence
  only; **cannot grant or deny access** (asserted by test).
- **Errors**: `ValueError` on non-human adjustment actor.
- **Timeouts**: in-process + store reads. **Failure**: missing signals
  contribute 0 and are listed — never silently positive.
- **Dependencies**: `TrustStore` port; callers supply observed signals.
- **Synthetic example**: active verified agent, all signals present →
  score ~1.0, VERIFIED; unverified → UNKNOWN.
- **Version**: `trust-config-0.1.0-exp` — **weights are experimental,
  uncalibrated**; requires empirical validation before production reliance.
- **Acceptance**: 14 tests — classifications, missing signals, freshness,
  bounded adjustments, determinism, behavioral-inputs-ignored.

## 8. MCP tool authorization

- **Module**: `security.mcp_gateway` — `McpGateway`, `ToolRegistry`,
  `ToolAuthorizer`, `ToolValidator`, ports (`IdentityPort`, `ApprovalPort`,
  `ToolExecutor`).
- **Responsibility**: defensive tool-invocation boundary — fixed pipeline
  identity→lookup/status→schema→permission→approval→execute→output→audit;
  org isolation; rate limits; timeouts; hashed-arg audit; review-submission
  path that never executes.
- **Request**: `invoke(credential, InvocationRequest{tool_ref, arguments,
  session_id})`. **Response**: `InvocationResult{outcome: completed|denied|
  approval_required|failed, result?, reason_codes, approval_ref, latency_ms}`.
- **Authn**: `IdentityPort` (interface 1). **Authz**: `tools.invoke` grant
  scoped to tool name + ACTIVE status + risk/approval policy.
- **Errors**: structured `reason_codes` — `unauthenticated`,
  `tool_not_found`, `tool_suspended|revoked`, `invalid_arguments:*`,
  `no_tool_permission`, `approval_required`, `tool_rate_limited`,
  `agent_rate_limited`, `execution_timeout`, `executor_unavailable`,
  `service_unavailable`.
- **Timeouts**: `min(tool.timeout_seconds, 30s)` via `asyncio.timeout`;
  arg cap 256KiB; result cap ≤8MiB.
- **Failure**: every unavailable port fails closed; executor exceptions
  contained; `MockToolExecutor` is dev-only (allowlisted harmless tools).
- **Dependencies**: `ToolStore`/`InvocationStore` ports; `ApprovalPort`
  (interface 9); `ToolExecutor` (integration-owned).
- **Synthetic example**: `echo` tool + `tools.invoke` grant →
  `{completed, result:{"echo":"hi"}}`; HIGH risk → `approval_required` +
  `approval_ref`.
- **Version**: MCP spec `2025-06-18` interop declared; Phase 1 `mcp.submit`
  contract unchanged (review-only path implemented).
- **Acceptance**: 15 tests — pipeline order, isolation, schema denial,
  permission denial, approval flow, suspension/revocation, rate limits,
  timeout/unavailable, review≠execution, health.

## 9. Human approval management

- **Module**: `security.human_approval` — `ApprovalEngine`,
  `ApprovalWorkflow`, `ApprovalRequestAdapter` (implements MCP
  `ApprovalPort`), `approval_view`.
- **Responsibility**: single-use expiring approvals bound to
  identity+action+resource+request_hash+policy/context versions; states
  pending/approved/rejected/expired/cancelled/revoked/consumed; human-only
  decisions; self-approval forbidden; optimistic concurrency; events+history.
- **Request**: `create(actor, action, resource_type, resource_id,
  request_hash, reason, context_summary, risk_ref, ttl)`; `decide(actor,
  org, id, approve, reason)`; `consume(org, id, **binding)`.
  **Response**: `ApprovalRequest` / `approval_view` dict.
- **Authn**: actor principal. **Authz**: `approvals.request` (create),
  `approvals.review|admin` human-only (decide), `approvals.admin` (revoke);
  assigned-reviewer enforcement; requester≠decider.
- **Errors**: `ApprovalDenied` (self-approval, non-human, unassigned,
  binding/context/policy-version mismatch), `InvalidTransition`,
  `ApprovalConflict` (concurrent decide), `ApprovalNotFound`.
- **Timeouts**: in-process; TTL default 4h max 7d; `expire_due()` sweep.
- **Failure**: pending approval blocks the action; consume re-validates
  everything — stale context → `ApprovalDenied`, approval remains usable
  only if nothing changed.
- **Dependencies**: `ApprovalStore` port; `ApprovalNotifier` protocol
  (best-effort, audit authoritative).
- **Synthetic example**: agent requests `mcp.invoke` approval → reviewer
  approves → executor `consume`s with matching binding → CONSUMED; second
  consume fails.
- **Version**: internal v0.1; `APPROVALS.md` documents REST mapping for
  backend/frontend.
- **Acceptance**: 15 tests — lifecycle, binding, single-use, self/agent
  denial, assignment, concurrency conflict, expiry, cross-tenant, events,
  MCP adapter, safe projection.

## 10. Audit event recording

- **Module**: `security.audit.audit_logger` — `AuditLogger`,
  `AuditEvent`, `AuditStore` port.
- **Responsibility**: append-only, per-org hash-chained audit records for
  all security-relevant events (identity, authn, authz, permissions,
  policy, MCP, approvals, trust, integrity); minimized schema.
- **Request**: `log(organization_id, category, action, actor_kind,
  actor_ref, resource_*, request_id, correlation_id, decision,
  approval_ref, subject_ref, detail)`. **Response**: `AuditEvent` with
  `sequence`, `prev_hash`, `entry_hash`.
- **Authn**: callers pass verified refs only. **Authz**: n/a (producer-side).
- **Errors**: append-only violation → `ValueError`; schema `extra="forbid"`
  makes credential/payload smuggling impossible.
- **Timeouts**: in-process + store. **Failure**: store failure propagates —
  callers decide fail-open vs closed per event criticality.
- **Dependencies**: `AuditStore` port; optional `hmac_key` for keyed chains.
- **Synthetic example**: authz deny → event seq N with decision
  `{outcome:"deny", policy_version:"1.0.0"}`.
- **Version**: internal v0.1; complements (not replaces) EventManager.
- **Acceptance**: chaining/sequencing/org-isolation/minimization tests.

## 11. Audit integrity verification

- **Module**: `security.audit.integrity_verifier` + `event_history`.
- **Responsibility**: recompute chains → `IntegrityReport{status:
  valid|tampered|gap|empty, first_bad_sequence, reason}`; `EventHistory`
  queries, JSONL export, retention flagging.
- **Request**: `verify_org(org)` / `verify_all(orgs)`; `query(AuditHistory
  Query)`; `export_jsonl(q)`; `expired(org)`. **Response**: reports/events.
- **Authn**: operator/service principal (composition concern).
  **Authz**: `audit.read` scope suggested for history reads.
- **Errors**: none raised — failures reported via `AuditIntegritySink`.
- **Timeouts**: O(chain length); bounded by retention/export caps (10k).
- **Failure**: tamper-evident NOT tamper-proof (documented); unkeyed chain
  detects partial tampering; HMAC key + durable/WORM storage recommended.
- **Dependencies**: `AuditStore`; `AuditIntegritySink` for alerting.
- **Synthetic example**: modify stored `action` → verify → `tampered`,
  `first_bad_sequence=1`, `hash_mismatch`.
- **Version**: internal v0.1.
- **Acceptance**: 16 tests — valid chain, tamper/link/gap detection, HMAC
  both directions, failure reporting, query/export/retention/isolation.

---

# Handoffs to other agents

## DeepSeek V4 Flash (ML) — behavioral & risk signals

- **Consumes**: `TrustSignals.behavioral` (`BehavioralSignals{anomaly_score,
  drift_detected, producer}`) — typed placeholder, baseline ignores it.
  `RiskContext{score, band, category, assessment_id}` feeds policy
  `risk.*` conditions; `TrustAssessment` is evidence for your detectors'
  context, never an input to authorization.
- **Produces**: risk assessments via gateway `risk` port (frozen contract);
  future behavioral signal producers should emit typed signals, not mutate
  trust/policy stores.
- **Boundaries**: you do not grant permissions, change policy weights,
  execute tools, or release models. Trust weights remain experimental until
  you supply empirical validation data.
- **Ask**: define the behavioral-signal producer interface version and the
  risk-assessment evidence schema your service will emit.

## Qwen (knowledge security) — privacy & RAG interfaces

- **Consumes**: `security/policies/privacy_policy.yaml` via
  `security.policies.config.load_privacy_policy()` — declarative
  data-classification/purpose/minimization/retention rules.
- **Contract**: your privacy engine treats the file as constraints, never
  grants; unknown classes resolve to `restricted_pii` handling;
  `credentials_secrets → never_store_never_log` is consistency-checked.
- **Boundaries**: identity/policy/approval/audit remain Devin's; you own
  `knowledge_security/` enforcement and RAG validation.
- **Ask**: confirm the privacy port signature you need (suggest
  `evaluate(context, data_class, purpose) -> decision`) and whether the YAML
  schema needs extension — coordinate before changing the file.

## Cline (twin/infrastructure) — isolated security simulation

- **Needs**: ability to run the full security stack in isolation:
  `AgentRegistry`, `SessionManager`, `PolicyManager`+loaded
  `default_policy.yaml`, `PermissionManager`, `ApprovalEngine`,
  `AuditLogger`+`IntegrityVerifier`, `McpGateway` with `MockToolExecutor`.
- **Environment**: `PolicyEnvironment.DEVELOPMENT` packs are marked
  non-production; synthetic issuers/keys only; no real IdP/network.
- **Ask**: specify sandbox resource limits and whether you need a
  `docker-compose` profile for the security services (Postgres/Redis are
  Codex-owned dependencies).

## OpenCode (frontend) — security dashboard data contracts

- **Available read models**: `approval_view()` (safe projection),
  `PolicyDecision{outcome, reason_codes, matched_rules, policy_version}`,
  `TrustAssessment{score, classification, factors, fresh_until}`,
  `AccessDecision{permitted, reason, grant_ids...}`, `InvocationResult`,
  `IntegrityReport`, `EventHistory.query/export_jsonl`.
- **Rules**: dashboard shows evidence + pending approvals; it must never
  display raw credentials/payloads (schemas prevent it); approval decisions
  go through `POST /approvals/{id}/decision` with human reviewer auth.
- **Ask**: confirm required dashboard fields per view; all listed models
  are JSON-serializable Pydantic — suggest OpenAPI schemas be generated
  from them during integration (Claude Code).

## GitHub Copilot (verification/CI) — security testing requirements

- **Test suite**: `pytest security/tests` — **173 tests**, all synthetic
  (generated RSA keys, `idp.synthetic.test`, UUID fixtures). Full repo:
  280 passed, 1 skipped (DB-binary dependent). Measured 2026-11-30 on
  Python 3.11.9; Python 3.12 is not yet verified.
- **Commands**: `python -m pytest security/tests -q`,
  `ruff check security`, `python -m backend.contracts.v1.validate
  --candidate` (24 synthetic exchanges and three wire exports validated;
  contract files unchanged).
- **Gates to add**: run security tests in CI; assert `ruff check security`
  clean; verify no `backend/contracts` diffs on this branch; add regression
  tests for report defects D-01…D-15.
- **Ask**: confirm CI matrix Python version (target 3.12; local verified
  3.11) and whether security tests should join the main pytest run.

## Claude Code (integration) — dependencies & compatibility

- **Compose**: `GatewayServices.identify ← GatewayIdentityAdapter`;
  `authorize ← GatewayAuthorizationAdapter(manager, attribute_resolver=
  registry-backed)`; `request_approval ← ApprovalRequestAdapter`;
  `ApiAccess.authorize ← RestAccessAdapter`; `mcp.submit ←
  McpGateway.submit_review`; audit via `AuditLogger` fan-out (CR-3).
  **Verified gap:** `submit_review` returns a plain dict, not
  `ServiceReceipt`; the audit fan-out and `security_app.py` do not exist; and
  the MCP approval path cannot consume an approval (report D-04/D-06/D-07).
  Do not compose production yet.
- **Blocking dependency**: durable `SecurityStore`/`PolicyStore`/
  `PermissionStore`/`ApprovalStore`/`AuditStore`/`ToolStore`/
  `InvocationStore`/`TrustStore` Postgres adapters — Codex-owned tables
  (CR-1). Until then in-memory adapters are dev-only and must not ship.
- **Compatibility**: all Phase 1 contracts consumed unmodified; wire
  outcomes map explicitly (`REQUIRE_APPROVAL`→`approval_required`;
  `UNAVAILABLE`→raise→503). No breaking changes proposed.
- **Ask**: integration order (identity→policy→permissions→approvals→
  MCP→audit), env config for JWKS issuer/audience, and approval for any
  contract deltas discovered during wiring.

## Known verification gaps (2026-11-30)

The interface descriptions above are the intended design. Independent review
reproduced the following blocking behaviors; see
`PHASE_2_COMPLETION_REPORT.md` §17 for evidence and exit conditions:

- **D-01/D-02:** approval `decide/cancel/revoke` and policy
  `approve/activate/rollback` do not check the actor’s organization against
  the target organization.
- **D-03:** `build_attribute_context()` lets subject/resource/request
  attributes overwrite verified organization, roles, permissions, session,
  action, and resource-org values.
- **D-04:** MCP `InvocationRequest` has no `approval_ref`; the gateway never
  consumes an approval, so an approved invocation cannot execute.
- **D-05/D-06:** audit replay dedup and the `SecurityEvent` bridge are absent;
  no `DashboardAccessAdapter`, composite publisher, or `security_app.py`.
- **D-07:** `submit_review()` does not return `ServiceReceipt` and does not
  validate `evidence_ref`.
- **D-08:** a service with only `permissions.request` can self-grant ordinary
  permissions and manage/revoke grants.
- **D-09:** `ToolRegistry.register()` does not call `schema_is_safe()`;
  unresolvable `$ref` schemas raise an uncaught exception.
- **D-10…D-15:** `require_session` is ignored by the gateway adapter,
  inherited permission cache invalidation is incomplete, JWT `jti`/`sub`
  binding is weak, session scopes are dropped, JWKS outages map to 401, and
  the policy loader lets the YAML environment override production.
- **D-18:** `security/Dockerfile` is empty and `security/requirements.txt`
  omits runtime/test dependencies.

The previous “139 tests” and “28 frozen files verified” claims in this
handoff were stale; the actual measurements are recorded above.
