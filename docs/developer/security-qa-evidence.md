# Security QA evidence — Phase 2 Zero Trust / authorization

Owner: GitHub Copilot (Phase 7). Scope: `security/` (Devin, Phase 2).
Suite: `tests/authorization/` + `tests/security_regression/`.
Date: local run, Python 3.11.9.

## Commands run

```
python -m pytest tests/authorization tests/security_regression -q
python -m pytest tests/authorization tests/security_regression -q \
    --cov=security.zero_trust --cov=security.identity \
    --cov=security.human_approval --cov=security.mcp_gateway \
    --cov=security.audit --cov=security.policies --cov-report=term
python -m pytest tests/ -q
```

## Results

- `tests/authorization` + `tests/security_regression`: **345 passed,
  2 xfailed** (strict xfails pin confirmed defects D-MCP-1/D-MCP-2 —
  see `docs/developer/mcp-approval-qa-traceability.md`).
- Full `pytest tests/`: **868 passed, 1 skipped, 2 xfailed, 1 failed**
  (only failure: intentional R-09 frozen-contract drift, Codex-owned).
- Coverage of `security/` (all Phase 2 modules): **96%** overall
  (combined owner + QA suites);
  critical authorization logic ≥ 90% target met for every authz module:

| Module | Coverage |
|---|---|
| zero_trust/access_control.py | 97% |
| zero_trust/permission_manager.py | 95% |
| zero_trust/continuous_verification.py | 97% |
| zero_trust/policy_engine.py | 95% |
| zero_trust/policy.py | 94% |
| human_approval/approval_engine.py | 98% |
| human_approval/approval_workflow.py | 94% |
| identity/session_manager.py | 99% |
| identity/agent_registry.py | 92% |
| identity/trust_score.py | 95% |
| identity/authentication.py | 80% |
| mcp_gateway/authorization.py | 100% |
| mcp_gateway/gateway.py | 90% |
| mcp_gateway/tool_registry.py | 86% |
| mcp_gateway/tool_validator.py | 87% |
| audit/* | 90–100% |
| policies/config.py | 91% |

Untested/low paths (honest gaps):
- `authentication.py` 80% — `HttpJwksProvider` remote-fetch paths
  (lines ~180–204) untested: requires a live JWKS endpoint; covered by
  design review only. `GatewayIdentityAdapter` mapping paths partially.
- `tool_validator.py` — remaining ~13% is `schema_is_safe()` depth-walk
  internals; NOTE the function is currently dead code (never called by
  `ToolRegistry.register`) — defect D-MCP-1.
- `policy_engine.py` remaining ~5% — YAML edge branches, `supersede`,
  minor error paths.

## Mandatory invariants — all verified

| # | Invariant | Evidence |
|---|---|---|
| 1 | Unknown identities denied | `TestUnknownIdentityDenied` — unregistered agent JWT rejected (`AgentStateRejected`); unknown subject → `no_grants` |
| 2 | Expired sessions denied | `TestExpiredSessionDenied` — `SessionExpired` + continuous verifier `session_invalid` despite live grant |
| 3 | No self-privilege | agent cannot register agents, manage permissions, declare privileged capabilities, or decide approvals |
| 4 | Revoked permissions rejected | warm-cache revocation test + credential/agent revocation auth failures |
| 5 | Pending approvals don't authorize | `PENDING_APPROVAL` grant → deny; `PENDING` approval → `InvalidTransition` on consume |
| 6 | No self-approval | approval engine, permission manager, policy manager all reject requester==decider |
| 7 | Risk/trust can't override | `risk_only_allow` rejected at validation; CRITICAL risk + deny → DENY; VERIFIED trust + no grant → deny |
| 8 | Org isolation | cross-org policy → `PolicyUnavailable`; cross-org grants/resources/sessions invisible |
| 9 | Unavailable authz fails safe | no active policy → `UNAVAILABLE`/raise; missing authorizer → deny; verifier outage → fail closed |
| 10 | (service failure) | executor/approval/identity outages all produce DENIED, never ALLOW |

## Non-blocking observations for Devin (security/ owner)

1. **`CAPABILITY_PATTERN` has no length bound** — a 200-char single-segment
   capability is accepted. Capabilities are evidence only (grant nothing),
   so severity is low; suggest adding `max_length`.
2. **Inheritance depth constant vs. traversal bound mismatch** —
   `MAX_INHERITANCE_DEPTH = 8` is exported, but `_inheritance_chain` caps
   at `MAX_INHERITANCE_DEPTH * 4` = 32 ancestors. Behavior is still bounded
   and cycle-safe; the exported constant is misleading.
3. **`SessionManager` state_checker exceptions propagate** — a raising
   checker surfaces the raw exception rather than failing closed with
   `SessionRevoked` (unlike `ContinuousVerifier`, which catches). Composition
   should be aware; arguably acceptable since it still denies access.
4. **`policy_engine._orgs`-style store introspection** — `PermissionManager.
   _orgs()` and `ApprovalEngine.expire_due()` reach into `store._events`/
   `store._items` private attributes; works for the in-memory stores but
   breaks the `PermissionStore`/`ApprovalStore` Protocol abstraction for
   durable implementations (CR-1). Flag for the persistence contract.

## Defects

No authorization bypass or fail-open path was found. All ten mandatory
invariants pass. Known owner-suite issues (Phase 2 report §17, 5 ACs) are
tracked separately and unchanged by this suite.

MCP/approval regression pass (`test_mcp_approval_regression.py`,
traceability: `docs/developer/mcp-approval-qa-traceability.md`) found two
non-blocking defects, pinned as strict xfails:

1. **D-MCP-1 — `schema_is_safe()` is dead code.** Remote-`$ref` tool
   schemas register successfully; `invoke()` then raises an unhandled
   `ReferencingError` instead of failing closed. Fix belongs to Devin:
   call `schema_is_safe()` in `ToolRegistry.register` or catch
   `ReferencingError` in `ToolValidator`.
2. **D-MCP-2 — authorizer exceptions escape `invoke()`.** Every other
   dependency port (identity, approval, executor) fails closed; the
   authorizer port propagates raw exceptions. Fix belongs to Devin:
   wrap `authorizer.authorize()` in try/except → `authorization_unavailable`.

## Centralized security regression framework (SR-01..SR-28)

`tests/security_regression/requirements_registry.py` defines 28 security
requirements covering authentication, independent authorization,
default-deny, least privilege, org isolation, session expiry, revocation,
human approval, MCP authorization, privacy, document integrity, retrieval
restrictions, safe processing, schema validation (in/out), masking, safe
logging, audit integrity, model artifact integrity, model promotion,
simulation isolation, resource limits, failure handling, frontend sessions,
mock isolation, config defaults, dependency integrity and env separation.
Each entry records: module, expected behavior, severity-if-failed,
remediation owner, and concrete pytest targets (harmless fixtures only —
no exploit payloads, scanning or offensive automation).

`build_matrix.py` executes every mapped target in an isolated pytest
process (per-file isolation is required because several suites import
bare `conftest` and a combined run binds the name to the wrong module —
a pre-existing repo constraint), parses junit XML, and renders
`docs/developer/security-requirements-matrix.md` with per-requirement
status, actual per-file results, severity and owner. Exit code is
non-zero when any mandatory requirement fails — this is the release gate.

Latest executed run: **27 PASS, 1 DELEGATED (SR-24 frontend sessions —
verified via the frontend npm suite, see frontend-qa-evidence.md), 0 FAIL**
across 56 target files. `test_security_requirements.py` contract-tests the
registry itself (exactly SR-01..28, complete fields, existing targets,
documented external evidence).

Honest scope: regression evidence demonstrates engineering invariants; it
does not constitute a security certification or proof of absolute
security. Known pinned defects (D-MCP-1/2, D-TWIN-*, D-CONTRACT-*) remain
tracked as strict xfails owned by their agents.
