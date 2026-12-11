# tests/ — Centralized acceptance suite (Phase 7, GitHub Copilot)

Cross-project verification harness: shared fixtures, deterministic mocks,
contract-shape checks, environment guards, and run reporting. Owner unit
suites stay in each service's own `tests/` directory and run in dedicated
CI jobs — this suite does **not** duplicate them.

## Layout

| Path | Contents | Marker(s) |
|---|---|---|
| `unit/` | Framework helpers, fixture builders, repo hygiene invariants, fixture-consistency + mock-contract matrix tests, backend config/gateway/risk/orchestrator/provider/event/repository/migration QA | `unit` |
| `integration/` | Mock-based cross-boundary tests (`tests/mocks/`) + backend app/access/adapter/WebSocket boundary tests | `integration` |
| `api_contract/` | Frozen v1 contract + event-envelope shape checks + backend OpenAPI surface contract | `contract` |
| `security_regression/` | Env guard + the 10 mandatory Zero Trust authorization invariants (release gate) | `security`, `authorization` |
| `authorization/` | Phase 2 `security/` QA: identity, sessions, policy engine, permissions, approvals, MCP authz, audit integrity | `authorization`, `unit` |
| `privacy/` | Metadata-only / tenant-isolation contract checks | `privacy` |
| `performance/` | Advisory timing budgets (README-scoped) | `performance`, `slow` |
| `accessibility/` | Pointers to frontend-owned a11y evidence | `accessibility` |
| `end_to_end/` | Full-system smoke — Phase 8, skips by default | `requires_integrated_system` |
| `fixtures/` | 22 deterministic synthetic builders (`synthetic.py`, `assessments.py`, `research.py`) — see `fixtures/README.md` | — |
| `mocks/` | 15 deterministic mock services + outcome model + `contract_check.py` — see `mocks/README.md` | — |
| `reports/` | Generated run summaries (gitignored) | — |
| `conftest.py` | Shared config: markers, guards, seeds, fixtures, reporting | — |
| `pytest.ini` | Self-contained pytest config for anything under `tests/` | — |

## Execute by category

```bash
# Everything (default CI path)
python -m pytest tests/ -q

# By marker
python -m pytest tests/ -m unit
python -m pytest tests/ -m "integration or contract"
python -m pytest tests/ -m "not slow and not optional"

# By directory
python -m pytest tests/unit -q
python -m pytest tests/api_contract -q
python -m pytest tests/integration -q

# Parallel (requires pytest-xdist; safe for unit/contract, review first for integration)
python -m pytest tests/unit tests/api_contract -n auto

# Coverage of the framework itself
python -m pytest tests/ -q --cov=tests/fixtures --cov=tests/mocks --cov-report=term-missing

# Timeout diagnostics (faulthandler dumps stacks after 5 min — set in tests/pytest.ini)
python -m pytest tests/ -o faulthandler_timeout=60

# Deterministic seed
SENTINEL_TEST_SEED=123 python -m pytest tests/ -q
```

Prerequisites: Python 3.12 target (3.11 works locally), `pytest`,
`pytest-asyncio`, `pyyaml`, and `backend/requirements.txt` +
`backend/requirements-test.txt` for the contract gates. Without backend
deps the contract tests skip with an explicit reason.

## Environment variables

| Variable | Purpose | Default |
|---|---|---|
| `SENTINEL_ENVIRONMENT` | Must not be `production`/`prod`; `testing` is backend-valid | `testing` (set by conftest) |
| `SENTINEL_TEST_SEED` | Deterministic seed for all fixtures | `42` |
| `SENTINEL_BASE_URL` / `SENTINEL_API_URL` | Loopback-only unless `requires_integrated_system` | unset |
| `SENTINEL_E2E_URL` | Enables `end_to_end/` tests (Phase 8) | unset → skip |
| `SENTINEL_ALLOW_PROD_TESTS` | `=1` required to override the prod guard | unset |
| `DATABASE_URL_TEST` | Disposable Postgres for DB-backed checks (Phase 8) | unset → skip |

## Markers

`unit` `integration` `contract` `security` `authorization` `privacy`
`performance` `accessibility` `research` `slow` `optional`
`requires_gpu` `requires_docker` `requires_integrated_system`

Registered in `tests/conftest.py::pytest_configure` — see `--markers`.

## Test doubles vs real services

- `tests/fixtures/` — 22 deterministic builders across `synthetic.py`,
  `assessments.py`, `research.py`; all records `synthetic: True`.
- `tests/mocks/*` — 15 services over a shared outcome model
  (`mocks/outcomes.py`): success, validation_failure, authorization_denied,
  missing_data, unavailable_dependency, timeout, expired_session,
  revoked_permission, uncertain. See `mocks/README.md`.
- Owner mocks (e.g. `backend/core/gateway_mocks.py`, security in-memory
  stores) remain inside owner suites; do not import them here.
- `end_to_end/` is the only place real assembled services appear — Phase 8.

## Reporting

Every run writes `tests/reports/latest-run.json` (gitignored): revision,
Python/platform, environment, seed, outcome counts, duration.
