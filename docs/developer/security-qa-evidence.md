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
