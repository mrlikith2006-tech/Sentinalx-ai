# Phase 2 Completion Report — SentinelAI X v0.2.0 (candidate)

**Deliverable owner:** Devin — Zero Trust & AI Agent Security Engineer
**Independent verification:** Codex — Core backend
**Branch:** `feature/agent-security`
**Reviewed commit:** `eb04853` — “Complete Phase 2 Zero Trust security framework (v0.2.0 candidate)”
**Review date:** 2026-11-30
**Scope reviewed:** `security/`, Phase 2 handoff/architecture docs, policy packs.
**Code changes made by this review:** none in `security/`. Defects are reported to the
owner; `AGENTS.md` assigns `security/` to Devin.

---

## 1. Executive summary

Phase 2 delivered a substantial security implementation: agent identity and
lifecycle, OIDC/JWT authentication, short-lived sessions, a deny-by-default
RBAC+ABAC policy engine, scoped permissions with inheritance, an MCP tool
gateway, single-use approval records, a hash-chained audit log, bounded trust
scoring, and versioned policy packs. The security test suite passes and the
frozen v1 contracts validate unchanged.

**Verdict: NOT COMPLETE. The Phase 2 exit criteria are not met.** The previous
draft of this report claimed “COMPLETE” with “None known defects.” Independent
review does not support that claim. Five acceptance criteria fail outright
(AC-1, AC-3, AC-4, AC-5, AC-6), AC-7 is blocked on Python 3.12, and AC-2,
AC-8, and AC-10 are only partial; only AC-9 passes, subject to the limited
secret-pattern scan described below. Several high-impact authorization and
approval defects were reproduced with synthetic identities:

- A human reviewer from organization B can approve an organization A approval
  request; organization A policy can likewise be approved and activated by an
  organization B human.
- Untrusted subject/resource/request attributes can overwrite verified values
  after the engine’s organization boundary check, changing the organization
  seen by policy conditions and injecting roles/permissions.
- A service principal can self-grant ordinary permissions with only the
  `permissions.request` scope; the same scope can revoke grants and
  manage restrictions/inheritance.
- An approved MCP invocation cannot be executed: `InvocationRequest` has no
  `approval_ref` field, the gateway never consumes an approval, and the
  authorizer has no approval-store path.
- Audit replay deduplication is not implemented: `AuditLogger.log()` generates
  a new `uuid4()` for every call and accepts no stable external event ID.
- The S6 composition layer is absent: no `DashboardAccessAdapter`, no
  composite `publish` fan-out/audit bridge, and no `security_app.py`.

Actual results: `173 passed` in `security/tests`, `280 passed, 1 skipped` for
the configured repository test paths, 93% statement / 91% branch coverage,
`ruff` clean, and contract validation passing. Those results are necessary but
not sufficient: the failing behaviors above are not exercised by the current
tests. See §12–§14 for measured evidence and §17 for the defect register.

**Do not merge to `main` and do not start Phase 3 as a completed Phase 2.**
The branch is suitable for human review and defect triage, not for acceptance.

---

## 2. Implemented security features

| Area | Delivered | Verification status |
|---|---|---|
| Zero Trust architecture | `security/docs/phase_02_architecture.md`: trust boundaries, Mermaid diagrams, roadmap S0–S8, contract-change proposals, AC-1…AC-10; ADR-007…010 | Architecture exists; S6 composition is not implemented and some ADR claims are ahead of the code |
| Agent identity | `security/identity/agent_registry.py`: REGISTERED/ACTIVE/SUSPENDED/REVOKED/EXPIRED, org isolation, capability guardrails, credential bind/rotate/revoke, history/events | Implemented; credential-revocation audit attribution gap |
| Authentication | `security/identity/authentication.py`: OIDC/JWT via PyJWT + cryptography, JWKS providers, service identity validation, `GatewayIdentityAdapter` | Implemented; `jti` replay, `sub`/`agent_ref` binding, and JWKS-outage mapping gaps |
| Sessions | `security/identity/session_manager.py`: opaque tokens, SHA-256 fingerprints, TTL 30s–15min, revocation, continuous-verification hook | Implemented; scopes are dropped on reconstruction and checker exceptions are not normalized |
| Policy engine | `security/zero_trust/policy.py` + `policy_engine.py`: schemas, RBAC/ABAC, deny precedence, priority, org isolation, versioning, human-approved lifecycle, explainability, gateway/REST adapters | Core evaluation implemented; attribute merge and lifecycle cross-tenant defects |
| Permissions | `access_control.py`, `permission_manager.py`, `continuous_verification.py`: scoped/expiring/session-bound grants, inheritance/restrictions, two-human privileged approval, version-keyed cache | Implemented; service-scope escalation and inherited-cache staleness defects |
| MCP gateway | `security/mcp_gateway/`: registry, jsonschema validation, `ToolAuthorizer`, fixed pipeline, rate/timeout/output limits, `MockToolExecutor`, review submission, health | Partial: approval cannot be consumed, review is not a `DomainService` receipt, schema safety is not enforced |
| Human approval | `security/human_approval/`: seven-state single-use bound approvals, human-only decisions, self-approval forbidden, optimistic concurrency, adapters | Implemented; cross-tenant lifecycle and requester-binding defects |
| Trust scoring | `security/identity/trust_score.py`: versioned baseline, classes, missing-signal handling, bounded adjustment records, history/events; evidence only | Implemented; weights are cosmetic and adjustment authorization is caller-delegated |
| Audit | `security/audit/`: minimized schema, per-org SHA-256/HMAC chain, `IntegrityVerifier`, `EventHistory`, retention | Chain works; replay dedup, `SecurityEvent` bridge, and outage behavior are missing |
| Policy packs | `security/policies/`: `default_policy.yaml` v1.1.0 (15 rules), `agent_permissions.yaml`, `privacy_policy.yaml`, loader/checks | Implemented; loader lets the YAML environment override an explicit production request |
| OPA decision | `security/docs/opa_evaluation.md` — deferred; deterministic engine sufficient; revisit triggers documented | Deferred as documented |

---

## 3. Modified/created file list

`git show --name-status eb04853` confirms the Phase 2 commit added or modified:

**Created — `security/`**
- `identity/`: `agent_registry.py`, `authentication.py`, `session_manager.py`,
  `trust_score.py`, `__init__.py`, `README.md`
- `zero_trust/`: `policy.py`, `policy_engine.py`, `access_control.py`,
  `permission_manager.py`, `continuous_verification.py`, `__init__.py`,
  `PERMISSIONS.md`
- `mcp_gateway/`: `gateway.py`, `tool_registry.py`, `tool_validator.py`,
  `authorization.py`, `__init__.py`, `README.md`
- `human_approval/`: `approval_engine.py`, `approval_workflow.py`,
  `__init__.py`, `APPROVALS.md`
- `audit/`: `audit_logger.py`, `integrity_verifier.py`, `event_history.py`,
  `__init__.py`, `INTEGRITY.md`
- `policies/`: `default_policy.yaml`, `agent_permissions.yaml`,
  `privacy_policy.yaml`, `config.py`, `__init__.py`
- `docs/`: `phase_02_architecture.md`, `opa_evaluation.md`
- `tests/`: `conftest.py` and ten test modules
- `requirements.txt`; `Dockerfile` (**currently 0 bytes**)

**Modified**
- `docs/agent_handoffs/phase_02_devin.md` (interface/handoff specification)
- `docs/architecture/decisions.md` (ADR-007…010)
- `pytest.ini` (asyncio mode)

**No `backend/` production code or frozen contract file was modified by the
Phase 2 commit.** The many untracked root-level files from other phases were
not part of this review and were not committed.

---

## 4. Security architecture

```mermaid
flowchart LR
  Client -->|credential| GW[Gateway services\n(Codex)]
  GW -->|identify| ID[Identity: OIDC/JWT verify\n+ agent lifecycle]
  GW -->|authorize| PZ[Policy engine\nRBAC+ABAC, deny by default]
  GW -->|request_approval| HA[Human approval\nsingle-use, bound]
  GW -->|security/privacy/rag/risk| ML[ML/RAG services\n(DeepSeek/Qwen)]
  GW -->|mcp.submit| MCP[MCP gateway\nreview-only]
  GW -.->|publish not wired| EV[EventManager\n(Codex)]
  ID & PZ & HA & MCP -.->|event sinks; no audit bridge| AU[Audit: hash-chained\n+ integrity verify]
  PZ --> PM[Permissions: scoped grants\n+ continuous verify]
  AU -.-> ST[(Postgres — Codex-owned\nCR-1 pending)]
```

Solid lines are implemented internal calls or planned composition points;
the dashed `publish` leg is not implemented in `security/`. There is no
`SecurityEvent` → `AuditLogger` bridge and no composite publisher.

Trust boundaries: verified identity is intended to be the only input to
authorization; organization derives from verified identity, never request
data; risk/trust are evidence, never grants; every protected action is
independently authorized; audit is append-only and integrity-verifiable.
The attribute-merge defect in §17 violates the “verified identity only”
boundary in the policy-condition namespace.

---

## 5. Authorization model

The implemented pipeline is:

1. Deny by default.
2. Organization isolation as a hard boundary (`resource.organization_id`
   compared with `request.organization_id`).
3. Optional session gate (`PolicyEvaluator(require_session=True)`).
4. Rule match on action (`*`/`prefix.*`), resource type, resource-id glob, and
   `when` ABAC conditions over `subject.`, `resource.`, `request.`, `risk.`,
   and `env.`.
5. Explicit deny wins over allow/require-approval.
6. Highest priority among allow/require-approval; approval wins ties.
7. Explainable `PolicyDecision` with reason codes, matched rules, policy
   version/hash.

Risk-only allow rules are rejected at validation, so risk can escalate to
approval but cannot independently grant. Missing attributes never match, and
`UNAVAILABLE` fails closed.

**Important deviation:** `build_attribute_context()` merges
`request.subject_attributes` after setting verified base fields, then merges
`request.resource.attributes` and `request.request_attributes` after their
base fields. A resolver or adapter that returns `organization_id`, `roles`,
`permissions`, `session_valid`, `action`, or `resource.organization_id` can
therefore overwrite the verified namespace used by policy conditions. The
hard organization check occurs before this merge, so it does not protect
conditions that read the overwritten values. This is defect D-03.

---

## 6. Identity management design

`AgentRegistry` + `IdentityStore` implement registration → REGISTERED →
ACTIVE, suspend/reinstate/revoke/deregister, expiry sweep, optimistic
versioning, org-scoped records, capability declarations with a
privileged-namespace denylist, credential bindings with rotation overlap,
identity-event history, and sink publication.

Authentication uses OIDC/JWT with issuer, audience, expiry, `nbf`, `kid`,
signature via JWKS, and RS256/ES256 support. `VerifiedPrincipal` carries
subject, organization, agent reference, principal kind, scopes, credential
reference, token ID, and timestamps. `GatewayIdentityAdapter` adapts to the
frozen `identify` port. Sessions use opaque tokens with SHA-256 fingerprints
at rest, TTL clamping, expiry/revocation, and an optional continuous state
checker.

Verified gaps:

- `jti` is parsed but neither required nor checked for replay; there is no
  token introspection/revocation list. A captured token is usable until
  expiry (D-12).
- For `typ=agent`, `sub` is not required to equal `agent_ref`. A token may
  present `sub=human-A` and `agent_ref=agent-B`; the registry validates
  agent-B while policy role bindings also match human-A’s subject reference
  (D-12).
- `GatewayIdentityAdapter` maps every `AuthenticationError` to
  `InvalidCredential` (401), including `jwks_unavailable`; a JWKS outage should
  surface as 503/fail-closed dependency unavailable (D-14).
- `SessionManager.validate()` reconstructs `VerifiedPrincipal` without
  scopes; `SessionRecord` has no scopes field (D-13).
- A state-checker exception is not caught or normalized; it propagates out of
  `validate()` (D-13).
- `AgentRegistry._retire_credential()` attributes even an explicit
  `revoke_credential()` action to the internal system actor rather than the
  acting human (D-20).

---

## 7. MCP gateway design

Implemented fixed pipeline per invocation:

1. Identity verification (fail closed).
2. Org-scoped tool lookup and ACTIVE-status gate.
3. Per-tool and per-agent rate limits.
4. jsonschema argument validation.
5. Dynamic `tools.invoke` permission scoped to the tool name.
6. Risk/approval policy.
7. Bounded execution (`min(tool.timeout, 30s)`, ≤256 KiB arguments, ≤8 MiB
   result).
8. Output validation.
9. Hashed-argument invocation audit/history.

`MockToolExecutor` is dev-only and allowlists harmless tools.

**Critical workflow gap:** `InvocationRequest` contains only `tool_ref`,
`arguments`, and `session_id`; it has no `approval_ref` field (`extra="forbid"`).
When the authorizer returns `REQUIRE_APPROVAL`, the gateway creates an approval
and returns it, but a subsequent invocation cannot present that approval. The
pipeline never calls `ApprovalEngine.consume()` or any approval-consume
adapter. Reproduced: two identical invocations both returned
`approval_required` with two different approval IDs. The approver’s decision
therefore cannot unlock execution through the MCP gateway (D-04).

**Review path:** `submit_review()` verifies identity and tool existence and
writes an invocation-style record, but returns a plain `dict`, not the frozen
`ServiceReceipt`; it does not implement `DomainService.submit`; and it does not
validate that `evidence_ref` exists or belongs to the tenant. It is therefore
only a review-submission stub, not the AC-6 contract implementation (D-07).

**Schema safety:** `ToolRegistry.register()` never calls `schema_is_safe()`.
A schema containing a remote `$ref` was accepted (`schema_is_safe=False`,
status `registered`). `ToolValidator` catches `ValidationError` and
`SchemaError` only; an unresolvable local `$ref` raised an uncaught
`jsonschema.exceptions._WrappedReferencingError` (`PointerToNowhere`). A
malicious/unresolvable schema can therefore produce a 500-style failure, and a
remote ref risks server-side fetch/SSRF when validation runs (D-09).

---

## 8. Human approval workflow

`ApprovalRequest` binds requester, action, resource type/id, `request_hash`,
policy version, context version, risk reference/category, reason, assigned
reviewer, TTL, and lifecycle state. States are pending → approved/rejected/
expired/cancelled and approved → consumed/revoked/expired. Decisions require a
human with `approvals.review`/`approvals.admin`; self-approval is forbidden;
optimistic versioning handles concurrent decisions. `consume()` re-validates
action, resource, request hash, context version, policy version, expiry, and
single use.

Verified gaps:

- `decide()`, `cancel()`, and `revoke()` load by the *target* organization but
  never compare `actor.organization_id` with it. A reviewer in organization B
  can decide/cancel/revoke an organization A approval if they possess the
  required scope. Reproduced: organization B reviewer approved an
  organization A request (D-01).
- `consume()` has no requester parameter and does not compare the consuming
  principal with `approval.requester_ref`; any internal caller that knows the
  approval ID and binding values can consume it (D-04).
- `expire_due()` updates status directly and emits no `ApprovalEvent` for
  expired pending/approved records (D-17).
- `expire_due()` reads the private in-memory `_items` dictionary, so it will
  not work against a durable adapter (D-17).
- The current cross-tenant test only calls `decide(other_org_actor,
  other_org, ...)` and therefore proves the store lookup is org-scoped; it
  does not test `decide(other_org_actor, target_org, ...)`, which is the
  failing path (D-01 test blind spot).

---

## 9. Audit integrity model

Implemented per-organization chain:

`entry_hash = SHA256(prev_hash || canonical_json(event))`, with optional
HMAC-SHA256. Sequences are gapless from 0; `prev_hash` links entries;
`IntegrityVerifier` reports `sequence_gap`, `broken_link`, or `hash_mismatch`
at the first bad sequence. `EventHistory` provides filtered queries, JSONL
export, and retention flagging. The schema is `extra="forbid"` with typed
fields; there are no credential/payload fields.

Verified gaps:

- **Replay dedup is not implemented.** `AuditLogger.log()` creates
  `event_id=uuid4()` on every call and has no `event_id`/idempotency-key
  parameter. The existing test appends the same `AuditEvent` object twice to
  the store, which tests the store’s append-only guard, not logger replay
  (D-05).
- There is no `SecurityEvent` → `AuditLogger` bridge and no composite
  `publish` fan-out. The architecture/ADR describe this as implemented; it is
  not (D-05/D-06).
- `detail` (256 chars) and `resource_id` (256 chars) are free text. The claim
  that the schema makes it “structurally impossible to smuggle
  credentials/payloads” is too strong; content minimization is procedural,
  not schema-enforced (D-17).
- `AuditLogger.log()` reads the full per-org chain on every append. The
  in-memory implementation is O(n²) over a growing chain and the per-org lock
  is process-local (D-17; CR-1).
- Deleting trailing entries is not detectable without an external anchor/WORM
  store; the documentation correctly calls the chain tamper-evident, not
  tamper-proof.

---

## 10. Security policy specifications

`default_policy.yaml` v1.1.0 contains 15 rules for lifecycle gates, bounded
inference, external-alias denial, MCP approval escalation/injection denial,
approval requests, audit/research reads, and approval-gated administration.
`agent_permissions.yaml` maps capabilities to permissions and lists prohibited
self-declarations. `privacy_policy.yaml` defines data classes, purposes,
minimization, and retention as an interface contract for Qwen. `config.py`
provides schema validation, consistency checks, version tracking, safe reload,
and development/production distinction.

**Verified defect:** `load_policy_configuration(..., environment=PRODUCTION)`
reads `environment:` from the YAML and lets it override the explicit argument.
Loading the shipped pack with `PolicyEnvironment.PRODUCTION` returned
`environment="development"`, so production-only consistency checks were not
run (`production_issues_checked=false`, `issue_count=0`). A production
deployment must not silently downgrade its policy checks (D-15).

---

## 11. API and service contracts

Phase 1 frozen contracts are consumed unmodified. The following mappings are
implemented:

| Frozen port | Security adapter | Status |
|---|---|---|
| `GatewayServices.identify` | `GatewayIdentityAdapter` | Implemented; JWKS outage mapped to 401 |
| `GatewayServices.authorize` | `GatewayAuthorizationAdapter` | Implemented; `require_session` argument ignored |
| `GatewayServices.request_approval` | `ApprovalRequestAdapter` | Implemented request path; no consume/execution path |
| `ApiAccess.authorize` | `RestAccessAdapter` | Implemented; no session binding in contract |
| `DashboardAccess` | none | **Not implemented** |
| `mcp.submit` / `DomainService.submit` | `McpGateway.submit_review` | **Contract mismatch**: returns `dict`, not `ServiceReceipt` |
| `publish` audit leg | none | **Not implemented**: no composite bridge |

`python -m backend.contracts.v1.validate --candidate` passed:
`24 synthetic exchanges and three wire exports validated`. No frozen contract
file was modified.

The full per-interface specification remains in
`docs/agent_handoffs/phase_02_devin.md`; this review found that several claims
in that document (jti verification, all-401 mapping, 139 tests, S6 wiring) are
stale or inaccurate and corrected the status there.

---

## 12. Test execution results (actual)

Environment: Windows 10 (`10.0.26300`), Python **3.11.9**, pytest 8.4.2.
No Python 3.12 interpreter is available locally. Commands were run from the
repository root on 2026-11-30.

| Command | Actual result |
|---|---|
| `python -m pytest security/tests -q` | **173 passed** (2.63 s plain; 3.00 s with coverage) |
| `python -m pytest -q` (configured `testpaths`) | **280 passed, 1 skipped in 5.37 s** |
| `python -m pytest security/tests -q --cov=security --cov-report=term` | **173 passed**, 93% statement coverage |
| `python -m pytest security/tests -q --cov=security --cov-branch --cov-report=term-missing` | **173 passed**, 91% branch-aware coverage |
| `python -m ruff check security` | **All checks passed** |
| `python -m compileall -q security` | **OK** |
| `python -m backend.contracts.v1.validate --candidate` | **24 synthetic exchanges + 3 wire exports validated** |
| `pyright` / `mypy` | **Not installed**; not run |

Per-file test counts:

| Module | Tests |
|---|---|
| `test_agent_registry.py` | 14 |
| `test_audit.py` | 16 |
| `test_authentication.py` | 18 |
| `test_human_approval.py` | 15 |
| `test_mcp_gateway.py` | 15 |
| `test_permissions.py` | 25 |
| `test_policy_config.py` | 10 |
| `test_policy_engine.py` | 36 |
| `test_session_manager.py` | 10 |
| `test_trust_score.py` | 14 |

The 1 skipped repository test is pre-existing and DB-binary dependent; it is
not a security test. The security suite has no skips.

---

## 13. Code coverage (actual)

Measured with `pytest-cov`, including test modules in the denominator:

| Scope | Coverage |
|---|---|
| `security/` statement coverage | **93%** (4,857 statements, 317 missed) |
| `security/` branch-aware coverage | **91%** (764 branches, 148 partial) |

Critical module coverage (branch-aware):

| Module | Coverage | Relevant risk |
|---|---|---|
| `mcp_gateway/tool_validator.py` | **41%** | Schema safety and `$ref` handling defects sit here |
| `zero_trust/permission_manager.py` | **76%** | Service-scope escalation and expiry paths undertested |
| `mcp_gateway/tool_registry.py` | **78%** | Registration/schema checks undertested |
| `identity/authentication.py` | **81%** | `jti`, `sub` binding, JWKS outage paths undertested |
| `mcp_gateway/gateway.py` | **84%** | Approval-consume and review paths absent |
| `identity/agent_registry.py` | **87%** | Credential revocation attribution path |
| `zero_trust/policy.py` | **88%** | Reserved-attribute handling |
| `human_approval/approval_engine.py` | **89%** | Cross-tenant decide/cancel/revoke and consume identity |
| `zero_trust/policy_engine.py` | **91%** | Attribute merge and lifecycle checks |
| `zero_trust/access_control.py` | **94%** | Inheritance cache invalidation |
| `zero_trust/continuous_verification.py` | **92%** | Missing-session bypass |
| `audit/audit_logger.py` | **97%** | Replay/dedup path is structurally absent |

Coverage is not correctness evidence: every high-severity defect below is in
code that is either covered at statement level or untested on the failing
branch.

---

## 14. Performance (measured, in-process synthetic)

Environment: Python 3.11.9, single process, synthetic 15-rule
`default_policy.yaml` bundle, in-memory stores, Windows workstation. These are
not production benchmarks and were not run under Python 3.12.

| Operation | Method | Measured median |
|---|---|---|
| Pure policy evaluation | `PolicyEvaluator.evaluate`, 20,000 iterations × 3 runs | **≈11,444 decisions/s** |
| Policy manager evaluation | `PolicyManager.evaluate`, 5,000 iterations × 3 runs | **≈11,307 decisions/s** |
| Audit append + hash chain | `AuditLogger.log`, 2,000 events | **≈6,555 events/s** |
| Permission check, cached | `AccessController.check`, 20,000 iterations | **≈511,234 checks/s** |
| Permission check, uncached | `AccessController.check(use_cache=False)`, 5,000 iterations | **≈153,475 checks/s** |

The prior draft claimed ≈36,750 decisions/s and ≈19,611 audit events/s. Those
numbers were not reproducible on this machine/commit with the documented
15-rule bundle; the figures above are the actual measurements and should be
used as the baseline. Audit append cost grows with chain length because each
append reads the full chain (O(n²) total in the in-memory adapter).

---

## 15. Known security limitations

- All `*Store` ports are **in-memory dev/test adapters**: no durability, no
  cross-process consistency, no real append-only/WORM guarantee.
- Audit is **tamper-evident, not tamper-proof**; trailing-entry deletion and
  full-chain rewrite are not detectable without an external anchor/WORM store
  or the HMAC key.
- The audit HMAC key is optional; key management and external anchoring are
  future work.
- Trust weights are **experimental and uncalibrated**
  (`trust-config-0.1.0-exp`), and currently do not scale contributions (D-16).
- The rate limiter is per-process in-memory, not distributed.
- `MockToolExecutor` must never ship to production.
- `GatewayIdentityAdapter` discards token scopes and session context when
  mapping to the frozen `Identity`; policy therefore relies on role bindings.
- `RestAccessAdapter` has no session input by contract; session gating is not
  enforceable on that path.
- `ContinuousVerifier` only checks session validity when a `session_id` is
  supplied; absence of a session skips the check (D-19).
- Audit and approval expiry sweeps depend on in-memory internals (D-17).
- The security layer has no production composition root; integration is
  Claude Code’s responsibility (S6).
- Python 3.12, pyright, and mypy have not been verified locally (AC-7/AC-8).

---

## 16. Remaining mock implementations

| Mock / stub | Location | Intended use | Production status |
|---|---|---|---|
| `InMemoryIdentityStore` | `identity/agent_registry.py` | dev/test | not production |
| `InMemorySessionStore` | `identity/session_manager.py` | dev/test | not production |
| `InMemoryPolicyStore` | `zero_trust/policy_engine.py` | dev/test | not production |
| `InMemoryPermissionStore` | `zero_trust/access_control.py` | dev/test | not production |
| `InMemoryApprovalStore` | `human_approval/approval_engine.py` | dev/test | not production |
| `InMemoryAuditStore` | `audit/audit_logger.py` | dev/test | not production |
| `InMemoryToolStore` | `mcp_gateway/tool_registry.py` | dev/test | not production |
| `InMemoryInvocationStore` | `mcp_gateway/gateway.py` | dev/test | not production |
| `InMemoryTrustStore` | `identity/trust_score.py` | dev/test | not production |
| `Null*EventSink` / `NullApprovalNotifier` | multiple | no-op composition | not production |
| `MockToolExecutor` | `mcp_gateway/gateway.py` | dev-only allowlisted tools | must not ship |
| `StaticJwksProvider` | `identity/authentication.py` | test/synthetic | test only |
| `_AgentRequester` in `ApprovalRequestAdapter` | `human_approval/approval_workflow.py` | synthesized requester when no actor factory | composition must replace |
| `_SystemActor` / `_SystemApprovalActor` | registry/approval internal | system-initiated transitions | audit attribution must be reviewed |

The mocks are clearly named and documented, but the readiness claims in
`phase_02_devin.md` and ADR-009/010 are ahead of the actual code.

---

## 17. Unresolved defects

Severity reflects security impact in the intended gateway composition. All
probes used synthetic identities, organizations, keys, and payloads; no real
credentials or personal data were used.

### High severity

| ID | Defect | Evidence / observed behavior | Required owner action |
|---|---|---|---|
| **D-01** | Cross-tenant approval lifecycle | `ApprovalEngine.decide()` allowed a human in ORG_B with `approvals.review` to approve an ORG_A request: `{"requester_org":"…a1","reviewer_org":"…b2","status":"approved"}`. `cancel()`/`revoke()` have the same missing check. | In `decide/cancel/revoke`, require `actor.organization_id == org` before loading/transitioning. Add tests using actor B + target org A. |
| **D-02** | Cross-tenant policy lifecycle | `PolicyManager.approve()` and `activate()` allowed an ORG_B human with `policy.approve`/`policy.activate` to approve and activate an ORG_A bundle: `approved_status=approved`, `active_status=active`. `propose()` has the org check; approve/activate/rollback do not. | Add `actor.organization_id == organization_id` checks to approve/activate/rollback. Test actor B + org A. |
| **D-03** | Verified attribute overwrite | A request for ORG_A with `subject_attributes={"organization_id": ORG_B, "roles":["admin"], "permissions":["agents.manage"]}` produced `subject_org_after_merge=ORG_B`, `roles=["admin"]`, `permissions=["agents.manage"]`, and a policy rule matching the spoofed org returned `allow`. `resource.attributes` and `request.request_attributes` are merged the same way. | Reject/ignore reserved keys after merge. Build the context from typed verified fields only; allow-list extension attributes. Add regression tests for org/roles/permissions/session/action/resource keys. |
| **D-04** | Approved MCP invocation cannot execute | `InvocationRequest` has no `approval_ref` (`extra="forbid"`); `McpGateway.invoke()` never reads one and never calls `ApprovalEngine.consume()`/`ApprovalConsumeAdapter`. Two identical invocations both returned `approval_required` with different approval IDs. `ApprovalEngine.consume()` also lacks a requester parameter. | Add an approval-reference field to the approved execution path (contract change or documented re-submit flow), call consume/authorize-with-approval before execution, and bind consume to the verified requester. Record the contract change proposal with Codex. |
| **D-05** | Audit replay dedup and SecurityEvent bridge absent | `inspect.signature(AuditLogger.log)` has no `event_id`/`external_id`/`idempotency_key`; `log()` creates `uuid4()` at line 189. No `SecurityEvent` consumer/composite exists. | Add stable external event ID + dedup semantics, implement `SecurityEvent` → audit ingestion, and test replay of the same ID (not the same object). |
| **D-06** | S6 adapters/composition missing | No `security_app.py`; no `DashboardAccessAdapter`; no composite `publish` fan-out or `SecurityEvent` bridge. `DashboardAccess` appears only in docs. | Deliver the S6 composition module and adapters, or explicitly descope S6 in the Phase 2 exit criteria with Codex/Claude approval. |
| **D-07** | MCP review is not the contract adapter | `submit_review()` returned `dict` (`{"operation_id":…, "status":"accepted"}`), not `ServiceReceipt`; it does not implement `DomainService.submit`; `evidence_ref` is never validated against an evidence store. | Implement the `ServiceReceipt`-returning adapter and validate evidence existence/tenant; add unknown-evidence tests. |
| **D-08** | Service permission escalation | A service actor with only `permissions.request` self-granted `resources.write`; the grant was `active` and the check returned `permitted=True`. The same scope can revoke grants and manage restrictions/inheritance. | Require a management scope (`permissions.manage`/`permissions.approve`) or a privileged service role for grant/revoke/restriction/inheritance operations; do not treat `permissions.request` as management. |
| **D-09** | Tool schema safety not enforced | `ToolRegistry.register()` accepted a schema with a remote `$ref` even though `schema_is_safe(schema)` returned `False`. `ToolValidator` raised an uncaught `_WrappedReferencingError` for an unresolvable local `$ref`. | Call `schema_is_safe()` at registration; reject remote refs and unsafe depth; catch all reference-resolution exceptions and map to `ToolValidationFailed`. |

### Medium severity

| ID | Defect | Evidence / observed behavior | Required owner action |
|---|---|---|---|
| **D-10** | `require_session` ignored by gateway adapter | `GatewayAuthorizationAdapter(manager, require_session=True).authorize(...)` returned `allow` with `request.session_valid=None`; the constructor never stores the flag. | Store the flag and pass a verified session state into evaluation, or remove the parameter and document that session gating is composition-owned. |
| **D-11** | Inherited permission cache stale | Parent grant revocation left the child decision cached: `after_permitted=true`, `after_cached=true`, while uncached evaluation was `false`; parent version 2, child version 1. | Include all inheritance-chain member versions (or an org-wide permission version) in the cache key, or invalidate descendants on ancestor changes. |
| **D-12** | JWT `jti` replay and `sub`/`agent_ref` binding | A token with no `jti` was accepted; a token with `sub≠agent_ref` was accepted and returned `verified_subject` different from `bound_agent`. | Require `jti` and implement replay/revocation semantics; require `sub == agent_ref` for `typ=agent` (or define an explicit, verified delegation model). |
| **D-13** | Session scope loss and checker exceptions | `SessionRecord` has no `scopes` field; `validate()` reconstructs a `VerifiedPrincipal` without scopes. `validate()` has no `except` around the state checker. | Persist scopes or reload them from the registry; catch checker failures and fail closed with a stable `SessionError`/503 mapping. |
| **D-14** | JWKS outage maps to 401 | A verifier raising `AuthenticationError("jwks_unavailable")` was mapped by `GatewayIdentityAdapter` to `InvalidCredential` (401), not a dependency-unavailable outcome (503). | Distinguish credential-invalid from dependency-unavailable errors; map the latter to 503 and test it. |
| **D-15** | Production environment override | `load_policy_configuration(..., environment=PRODUCTION)` on the shipped pack returned `loaded="development"`; production checks ran `false`. | Do not let the YAML environment override an explicitly stricter caller argument; fail if the pack is marked development when production is requested. |
| **D-16** | Trust weights cosmetic; adjustments stack | With an identity-positive/low-signal input, `TrustConfig(weight_identity=0.0)` and `weight_identity=1.0` both produced score `0.0`; the `identity_verified` factor recorded `weight=0.0` but `contribution=0.15` in both. Each adjustment is clamped to `max_adjustment`, but multiple adjustments sum, so total can exceed the documented bound. `adjust()` accepts any `actor_kind="human"` without verifying the actor/scope. | Apply weights to contributions (or remove them as configurable), clamp the aggregate adjustment, and enforce human authorization at a verified boundary. |
| **D-17** | Audit minimization / expiry coverage | `detail` and `resource_id` are free text; no content filter. `ApprovalEngine.expire_due()` emits no `ApprovalEvent`; both approval and permission sweeps read private in-memory structures (`_items`, `_events`/`_grants`). | Add structured, non-sensitive fields or a content policy; emit expiration events; move sweeps behind store ports. |
| **D-18** | Packaging incomplete | `security/Dockerfile` is **0 bytes**; `security/requirements.txt` lists only PyJWT, cryptography, httpx, pydantic and omits runtime/test dependencies (`jsonschema`, `PyYAML`, `pytest`, `pytest-asyncio`, `pytest-cov`). | Provide a non-root Dockerfile and a complete pinned requirements set, or document S7 as blocked. |
| **D-19** | Continuous verification session bypass | `ContinuousVerifier.verify()` checks the session only when `session_id is not None`; omitting it leaves `session_ok=True`. The verifier is not wired into the gateway adapter. | Require a session for protected paths when a session verifier is configured; wire the verifier into S6. |

### Low / documentation severity

| ID | Defect | Evidence | Required owner action |
|---|---|---|---|
| **D-20** | Credential revocation attributed to system | `AgentRegistry._retire_credential()` always uses `_SystemActor`, even when called from `revoke_credential()` by a human. | Pass the acting actor through to the event. |
| **D-21** | Result cap after materialization | `ToolValidator.validate_result()` serializes/size-checks the full result before enforcing the cap. | Bound or stream result materialization before JSON serialization. |
| **D-22** | Session-bound grants not cryptographically tied to session owner | `AccessController` compares only the supplied `session_id` UUID to `bound_session_id`; it does not verify session ownership/validity. | Resolve the session through `SessionManager` and bind it to the subject before checking. |
| **D-23** | Documentation ahead of code | ADR-009/010 claim approval-store consultation and audit dedup/composite; `phase_02_devin.md` claimed 139 tests and full jti verification. | Correct the ADRs/handoff claims (this report and the handoff edit address the latter). |

---

## 18. Outstanding dependencies

- **CR-1 (blocking for production):** Codex-owned Postgres tables and durable
  adapters for identity, session, policy, permission, approval, audit, tool,
  invocation, and trust stores. In-memory adapters are dev/test only.
- **CR-2 (blocking for approval execution):** approval re-submission/consume
  semantics. ADR-009 prefers a fresh `authorize` call that consults the
  approval store; the current gateway has no path. Requires Codex contract
  sign-off.
- **CR-3 (blocking for audit fan-out):** composite `publish` adapter
  (EventManager + AuditLogger). No frozen contract change is required, but
  composition ownership must be confirmed.
- **CR-4:** issuer/JWKS/audience configuration in `.env.example`/settings.
- **ToolExecutor production adapter:** integration-owned; `MockToolExecutor`
  must not ship.
- **ApprovalNotifier real channel:** composition concern; audit remains
  authoritative.
- **Python 3.12 + pyright/mypy:** not available in the local environment;
  package installs are blocked by the host Application Control policy, so
  AC-7/AC-8 remain unproven.
- **Claude Code integration:** owns final composition and must not treat the
  current adapters as production-ready.

---

## 19. Instructions for subsequent agents

### DeepSeek V4 Flash (ML)

- Consume `TrustSignals.behavioral` (`BehavioralSignals`) and `RiskContext`;
  emit typed signals only. Never mutate trust, policy, permission, approval,
  or audit stores.
- Treat risk as **evidence**, never as a grant. The policy engine rejects
  allow rules whose conditions are exclusively `risk.*`.
- Do not rely on trust weights for calibration; they are currently cosmetic
  and experimental (D-16). Provide empirical data and coordinate with Devin
  before changing `trust-config`.
- Do not wire ML detectors into the MCP/gateway execution path until D-04 and
  D-06 are resolved; use synthetic signals and an isolated adapter.
- Do not change `security/`; file interface needs and synthetic reproducers
  with Devin.

### Qwen (knowledge security)

- Load `privacy_policy.yaml` through `load_privacy_policy()` and treat it as a
  constraint set, not an enforcement mechanism.
- Propose the RAG/privacy port signature (for example
  `evaluate(context, data_class, purpose) -> decision`) before changing the
  YAML schema; coordinate with Devin.
- Do not assume the audit schema prevents sensitive content; `detail` and
  `resource_id` are free text (D-17).

### Cline (twin/infrastructure)

- Run the security stack only with `PolicyEnvironment.DEVELOPMENT` packs,
  synthetic issuers/keys, and `MockToolExecutor`.
- Do not describe the in-memory stores or the empty `security/Dockerfile` as
  production infrastructure (D-18).
- Await CR-1 durable adapters before persistence or restart tests.

### OpenCode (frontend)

- Dashboard read models are the Pydantic types listed in
  `phase_02_devin.md`, but there is no `DashboardAccessAdapter` yet (D-06).
- Never display raw credentials or payloads; approval decisions must go
  through a human reviewer endpoint with verified identity.
- Do not infer approval execution from the presence of `approval_ref`; the
  MCP gateway cannot consume it yet (D-04).

### GitHub Copilot (verification/CI)

- Add gates for `pytest security/tests`, `ruff check security`, and
  `python -m backend.contracts.v1.validate --candidate`.
- Add regression tests for D-01…D-15 before accepting a re-review; the current
  suite’s cross-tenant tests do not exercise the failing actor/org combination.
- Run a Python 3.12 matrix and a static-type gate when tooling is available;
  AC-7/AC-8 are currently unproven.
- Do not weaken checks to make the branch pass.

### Claude Code (integration)

- Do not compose `GatewayServices` yet. The blocking gaps are D-01…D-09 and the
  missing S6 composition layer.
- Suggested order after fixes: identity → policy → permissions → approvals →
  MCP → audit. Keep `backend/` untouched.
- Treat `security_app.py` as absent until Devin delivers it; current handoff
  references are aspirational.
- Report integration failures to the owning agent with synthetic reproducers.

---

## 20. Phase 3 readiness assessment

**Not ready as a completed security baseline.** Phase 3 (DeepSeek ML) can
begin only interface-level prototyping against the typed contracts, using
synthetic signals and isolated adapters. It should not be described as
“Phase 2 complete” or used to authorize production behavior.

What is usable now:

- `RiskContext` input shape and policy `risk.*` condition namespace.
- `BehavioralSignals` placeholder in `TrustSignals`.
- Evidence-only trust boundary and deny-by-default policy semantics.
- Synthetic fixtures for identity, policy, permissions, approvals, MCP, audit,
  and trust.

What blocks a Phase 3 handoff as a security baseline:

- Cross-tenant approval/policy lifecycle defects (D-01/D-02).
- Attribute overwrite (D-03).
- No approval execution path (D-04).
- Missing audit dedup/bridge and S6 composition (D-05/D-06).
- Service permission escalation (D-08).
- Unverified Python 3.12/static typing (AC-7/AC-8).
- Durable persistence (CR-1) and integration (Claude Code) remain external.

**Recommendation:** keep Phase 2 open. Devin fixes D-01…D-09 first; Copilot
adds regression tests and re-runs AC-1…AC-10; Claude Code performs a smoke
composition only after S6 exists. Phase 3 work can proceed in parallel only on
synthetic interfaces and must not depend on the current security layer for
real authorization.

---

## Acceptance criteria status

| Criterion | Status | Reason |
|---|---|---|
| AC-1: every assigned gateway port has a working implementation and named mock; mocks cannot allow in production | **FAIL** | `DashboardAccess`, composite `publish`/audit bridge, and a `DomainService`-compatible `mcp.submit` are absent. |
| AC-2: forged/expired/cross-tenant/revoked/policy-denied map to 401/403/503 | **PARTIAL** | Core cases are covered, but JWKS outage maps to 401; `sub`/`agent_ref` mismatch is accepted; cross-tenant lifecycle is not tested. |
| AC-3: `approval_required` ⇒ 202 + `approval_ref`, zero provider dispatch | **FAIL / UNPROVEN** | No HTTP 202/contract-level approval-ref implementation; MCP approval cannot be consumed; zero-dispatch spy is not part of the security suite. |
| AC-4: pending/expired/denied/self-approved/foreign-tenant approvals never allow; bound approved approval is the only usable state | **FAIL** | Foreign-tenant decide/cancel/revoke succeed; consume has no requester binding; MCP execution path absent. |
| AC-5: audit chain verifies; tamper detected; replay dedup; outage behavior | **FAIL** | Chain/tamper tests pass, but replay dedup and `SecurityEvent`/outage behavior are not implemented. |
| AC-6: MCP review returns 202 receipt; unknown refs rejected; no execution | **FAIL** | Review returns a dict, not `ServiceReceipt`; `evidence_ref` is not validated; no execution path is true. |
| AC-7: security tests pass on Python 3.12 with no skips; coverage produced | **BLOCKED** | 173 pass on Python 3.11.9; no 3.12 interpreter available. |
| AC-8: pyright/ruff clean; no frozen contract modified | **PARTIAL** | Ruff clean and contract validation passes; pyright/mypy not installed. |
| AC-9: no secrets/credentials/prompts/PII in code, fixtures, logs, docs | **PASS (limited scan)** | Pattern scan of 49 files found no secret matches; this is not a full entropy/PII audit. |
| AC-10: deterministic behavior documented; mocks labeled; readiness honest | **PARTIAL** | Mocks are labeled, but ADR-009/010 and the prior handoff/report overstate implemented behavior. |

**Overall: Phase 2 is NOT COMPLETE. The branch is ready for human review and
defect triage only.** Merge to `main` requires explicit human approval after a
successful re-review; Phase 3 has not been started by this review.

---

## Exit conditions for a future re-review

1. D-01/D-02 fixed and regression-tested with actor B + target org A.
2. D-03 fixed with reserved-attribute allow-listing and tests for subject,
   resource, and request namespaces.
3. D-04 fixed: a documented, tested approval→authorize→execute path with
   requester binding and single use.
4. D-05/D-06 fixed: replay dedup, `SecurityEvent` bridge, composite publish,
   `DashboardAccessAdapter`, and `security_app.py`.
5. D-07 fixed: `ServiceReceipt` review adapter with evidence validation.
6. D-08/D-09 fixed: service management scopes and schema safety/ref handling.
7. D-10…D-15 fixed with tests.
8. D-16…D-19 fixed or explicitly accepted as documented limitations.
9. `pytest security/tests` and the repository suite pass on Python 3.12;
   coverage and ruff results recorded.
10. Contract validation still passes; no frozen file is modified.
