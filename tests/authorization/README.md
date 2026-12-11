# tests/authorization — authorization & approval-path checks

Cross-project authorization invariants that sit *between* owner suites:

- Deny-by-default when no verified grant exists.
- Cross-tenant resource access denied before dispatch.
- Approval-gated actions cannot execute without a consumed approval.
- Risk/trust signals are evidence, never grants.

Owner suites (`security/tests/`, `backend/tests/`) remain authoritative
for policy-engine internals — including the known Phase 2 defects tracked
in `docs/agent_handoffs/PHASE_2_COMPLETION_REPORT.md` §17. Tests here
assert contract-level behavior using `tests/mocks/mock_authorization.py`
and `tests/fixtures/`; they must not re-implement owner policy logic.

Marker: `authorization`. Run: `python -m pytest tests/authorization -m authorization`.
