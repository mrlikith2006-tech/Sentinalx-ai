# tests/end_to_end — full-system tests (Phase 8)

**Status: awaiting Phase 8 integration (Claude Code).**

These tests exercise the *assembled* system — real backend + security +
ML + knowledge security + twin wired together via `integration/` adapters.
They are out of scope for Phase 7: Copilot owns the harness, Claude Code
owns the assembled suite.

## Rules when this directory is populated

- Every test carries `requires_integrated_system`.
- They run only when `SENTINEL_E2E_URL` points at an authorized
  environment (loopback compose stack or staging). The autouse guard in
  `tests/conftest.py` refuses non-loopback targets without the marker.
- Never point them at production. `SENTINEL_ENVIRONMENT=production`
  aborts the whole suite.
- Synthetic tenants/agents/documents only — reuse `tests/fixtures/`.

## Current content

`test_full_system_smoke.py` is a deliberate placeholder: it skips by
default and fails loudly if someone sets `SENTINEL_E2E_URL` before the
real suite exists, so a green run can never be faked.

`test_browser_full_system.py` drives the Playwright harness in
`frontend/tests/e2e/` in `--mode=live` (no route mocks) against
`SENTINEL_E2E_URL`. Phase 7 mock-mode browser coverage is executed by
Copilot via `npm run test:e2e` in `frontend/`; see
`docs/developer/browser-e2e-qa-evidence.md`.

## Acceptance suite (18 workflows)

`acceptance_registry.py` defines ACC-01..ACC-18 — full-system acceptance
workflows with objective, required services/fixtures, initial state,
expected behavior/authorization/audit/UI outcomes, cleanup and pass/fail
criteria. `test_acceptance_workflows.py` gates each on
`requires_integrated_system` + `SENTINEL_E2E_URL`; bodies are `_pending()`
loud-fail stubs until Claude Code implements them in Phase 8.
`test_acceptance_registry.py` validates contract completeness without a
system. Execution runbook: `docs/developer/acceptance-test-instructions.md`.
