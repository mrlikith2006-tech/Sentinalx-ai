# Acceptance Test Execution Instructions — Phase 8 (Claude Code)

Audience: Claude Code, exclusive owner of `integration/` and final system
integration. This runbook executes the 18 full-system acceptance workflows
(`ACC-01`–`ACC-18`) defined in `tests/end_to_end/acceptance_registry.py`.

## Hard rules

- **No mocks for acceptance.** Every workflow runs against the assembled
  system — real backend, security, ML, knowledge security, twin, frontend.
  Mock-mode evidence from Phase 7 does not count.
- **Synthetic data only.** Use `tests/fixtures/` and acceptance seeds;
  never real credentials, prompts, customer data, or production targets.
- **Never production.** `SENTINEL_ENVIRONMENT=production` aborts the suite
  (autouse guard in `tests/conftest.py`). Non-loopback `SENTINEL_E2E_URL`
  requires the `requires_integrated_system` marker — already applied.
- **Honest results.** A workflow passes only when every criterion in its
  `pass_fail_criteria` is demonstrated against the live system. BLOCKED is
  an acceptable outcome; a fabricated pass is not.

## Environment

```bash
# Assembled system (compose stack or equivalent), e.g.:
SENTINEL_E2E_URL=http://localhost:8080
SENTINEL_E2E_TOKEN=<token for the synthetic acceptance principal>
# Optional, for service-specific checks:
SENTINEL_DATABASE_URL=postgresql://...   # ACC-16 audit store verification
SENTINEL_MLFLOW_URL=http://localhost:5000 # ACC-14 if MLflow deployed
```

The frontend must be served at `SENTINEL_E2E_URL` (or the runner's
`--base-url`); backend health at `/api/v1/health/ready` must report ready
before starting.

## Files

| File | Role |
|---|---|
| `tests/end_to_end/acceptance_registry.py` | 18 workflow contracts (objective, services, fixtures, initial state, expected behavior/authz/audit/UI, cleanup, pass/fail criteria) |
| `tests/end_to_end/test_acceptance_workflows.py` | One gated pytest per workflow; currently `_pending()` → loud FAIL until implemented |
| `tests/end_to_end/test_acceptance_registry.py` | Structural guard (runs without a system) |
| `tests/end_to_end/test_browser_full_system.py` | Playwright live-mode smoke + workflows (browser-level companion) |

## Execution order

1. `pytest tests/end_to_end/test_acceptance_registry.py -v` — registry sanity (no system needed).
2. Bring up the assembled system; verify `/api/v1/health/ready` → 200.
3. Run API-level acceptance:
   `pytest tests/end_to_end/test_acceptance_workflows.py -v`
4. Run browser-level companion:
   `pytest tests/end_to_end/test_browser_full_system.py -v`
   (requires `frontend/node_modules` and Playwright browsers).
5. Record evidence per workflow: test id, environment, timestamp, pass/fail
   per criterion, artifact references (audit IDs, report hashes, run IDs).

## Implementing a pending workflow

Replace the `_pending("ACC-XX")` body in `test_acceptance_workflows.py`
with real assertions against `SENTINEL_E2E_URL`. Suggested helpers:
`httpx` for REST, `websockets`/`httpx-ws` for ACC-15, Playwright runner
(`frontend/tests/e2e/run.mjs --mode=live`) for UI criteria, direct store
access (`SENTINEL_DATABASE_URL`) for audit/integrity verification.
Each test must clean up its synthetic data (see `cleanup` field) even on
failure — use fixtures/try-finally.

## Known Phase-8 dependencies to verify first

- ACC-07: `ml_engine/behavioral_analysis/` was unimplemented at Phase 7 —
  if still stubbed, mark ACC-07 BLOCKED, do not fake it.
- ACC-13: D-TWIN-1/2 pause/cancel-mid-run defects — if unresolved, ACC-13
  fails honestly on the cancel criterion.
- D-CONTRACT-1/4/5/7 contract incompatibilities (see
  `docs/developer/api-contract-qa-evidence.md`) may block ACC-03/05/13 —
  resolve via owners or record as BLOCKED with the contract ID.
- INT-P8-01..05 (`tests/integration/test_phase8_boundaries.py`) should pass
  before or alongside acceptance; they cover the same wiring at component
  level.

## Evidence to attach

Per workflow: pytest output, request/response samples (redacted), audit
record IDs, screenshot/trace for UI criteria, cleanup confirmation.
Consolidate in `docs/developer/acceptance-evidence.md`.
