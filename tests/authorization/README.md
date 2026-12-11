# tests/authorization — Zero Trust & authorization QA

Defensive authorization tests against Devin's Phase 2 `security/`
implementation (identity, sessions, zero-trust policy engine, dynamic
permissions, human approvals, MCP tool gateway, audit integrity).

Two layers live here:

1. **Contract-shape checks** (`test_deny_by_default.py`) — mock-boundary
   invariants using `tests/mocks/`; deliberately implementation-agnostic.
2. **Component QA** (all other files) — direct tests of the real
   `security/` modules with synthetic identities only. These complement,
   not duplicate, the owner suite in `security/tests/` (173 tests).

## Coverage map

| File | Areas |
|---|---|
| `test_identity_lifecycle.py` | agent registration, OIDC JWT verification, lifecycle transitions, credential bind/rotate/revoke, service identities |
| `test_session_lifecycle.py` | session issuance/validation, TTL bounds, expiry, revocation sweeps, continuous-verification checker |
| `test_policy_engine.py` | RBAC/ABAC conditions, deny-by-default, deny precedence, org isolation, propose→approve→activate, risk-as-evidence, contract adapters |
| `test_permission_manager.py` | grant lifecycle, privileged two-human approval, restrictions, inheritance, expiry, cache invalidation |
| `test_approvals.py` | approval create/decide/cancel/revoke/consume, binding re-validation, single-use, expiry |
| `test_trust_and_policy_config.py` | trust scoring bounds/overrides/adjustments, policy pack loading & consistency |
| `test_mcp_tool_authorization.py` | tool authorizer, full invoke pipeline, fail-closed dependencies, audit records |
| `test_audit_integrity.py` | hash-chained audit log, tamper/gap detection, append-only store, JSONL export, retention |

The ten mandatory authorization invariants are enforced in
`tests/security_regression/test_authorization_invariants.py` — every one
must pass before release readiness is approved.

Markers: `authorization` + `unit`. Run:
`python -m pytest tests/authorization -m authorization`
