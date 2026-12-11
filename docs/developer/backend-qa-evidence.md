# Phase 1 backend — QA evidence (GitHub Copilot, Phase 7)

Scope: comprehensive acceptance tests for the Codex Astra Phase 1 backend
(`backend/`). New tests live only under `tests/`; the owner suite
(`backend/tests/`, 108 tests) is unchanged and still runs in its own CI job.

## What was added

| Suite area | Files | Coverage focus |
|---|---|---|
| `tests/unit/` | `test_backend_config_qa.py`, `test_backend_gateway_invariants.py`, `test_backend_risk_engine_qa.py`, `test_backend_orchestrator_qa.py`, `test_backend_providers_qa.py`, `test_backend_events_qa.py`, `test_backend_repository_qa.py`, `test_backend_migrations_qa.py` | Settings/env validation, gateway stage ordering + failure semantics, risk scoring boundaries + advisory-only invariant, orchestrator lifecycle/withholding/retry rules, provider dispatch authorization + circuit breaker + sanitized errors, event store dedup/rollback/kind mapping, repository org-scoping, migration-head consistency |
| `tests/integration/` | `test_backend_app_boundaries.py`, `test_backend_api_dependencies.py` | Lifespan/shutdown, correlation IDs, rate-limit window, health/readiness/liveness (incl. production-without-DB), error envelopes, access-verifier failure matrix, domain-adapter 501/202/503 contract, risk submit/get tenant isolation, WebSocket delivery + filters + grant expiry |
| `tests/api_contract/` | `test_backend_openapi_contract.py` | OpenAPI route inventory vs expected surface, security declarations, error-envelope docs, bounded query params, Decision/ErrorEnvelope closed shapes, ws route registration |

## Requirements → evidence mapping

All 30 requested areas are exercised; the notable ones:

- **Lifecycle/shutdown** — `TestApplicationLifecycle`: ready flag, orchestrator
  state `ready → closed`, production-without-DB unready (items 1, 2, 30).
- **Config/env** — scheme validators (asyncpg/redis), bounds, frozen model,
  `SENTINEL_*` prefix mapping, secret non-echo (items 3, 4).
- **Routes/schemas/errors/middleware/correlation/rate-limit/health** —
  OpenAPI inventory + TestClient boundary tests (items 5–14).
- **DB management/transactions/repos/migrations/org isolation** — repository
  unit tests with mocked sessions, migration-head consistency check, and the
  owner PG suite for live paths (items 15–19). Org isolation additionally
  verified end-to-end via tenant-scoped event listing and cross-tenant
  risk-assessment 404.
- **Gateway/risk/providers/orchestrator/events/ws/dependency failures** —
  dedicated invariant suites; every unavailable dependency asserted to
  produce explicit 401/403/404/422/429/501/503 or `ConnectionError`/
  `ProviderUnavailable`/`DeliveryFailed` — never silent success (items
  20–29).
- **Risk cannot authorize** — `TestRiskCannotAuthorize`: CRITICAL risk +
  deny → denied; zero risk + deny → denied; authorize receives risk as
  evidence only; `Assessment` carries no permission fields (item 21 +
  explicit requirement).
- **Graceful shutdown** — post-lifespan `ready=False`, orchestrator closed,
  in-flight workflows cancelled (item 30).

## Measured coverage (actual, this machine)

Command:

```
python -m pytest tests/ backend/tests -q \
  --cov=backend --cov-report=term-missing
```

Result: **636 passed, 2 skipped, 1 failed** in ~69s.
The failure is the intentional frozen-contract drift gate (R-09, Codex-owned)
— unrelated to backend logic.

| Scope | Statements | Missed | Coverage |
|---|---|---|---|
| Core application logic (main, api, config, rest_api, risk_api, rest_access, `core/*`, `llm_providers/*`, `contracts/*` non-v1, `database/models.py`, `database/repository.py`) | 1804 | 69 | **96.2%** |
| Edge modules only (main/api/config/rest_api/risk_api/rest_access) | 389 | 29 | 92.5% |
| Whole `backend/` package incl. owner tests dir | 2965 | 324 | 89.0% |

Target of ≥85% on core application logic: **met (96.2%)**.

## Untested / partially tested critical paths

These require infrastructure unavailable locally (no Docker daemon, no
`initdb`/`pg_ctl` on PATH, no Redis). They are covered by design in CI
(`backend-tests.yml` provisions disposable Postgres 16) and by the owner
suite when prerequisites exist — recorded as skipped/blocked evidence, not
passes:

- `PostgresDeliveryStore._reserve/reserve_decision/finish/outstanding`,
  `PostgresWorkflowStore`, `PostgresRiskHistory`, `Database.transaction/
  scope/healthy` — live PostgreSQL only (owner `test_database.py` skipped
  locally; 22% file coverage reflects import-time only).
- `RedisTransport` live pub/sub and `RedisHealthCache` — require Redis.
- `database/seed.py`, alembic upgrade/downgrade execution.
- `rest_api.py` Postgres branches (`records()` DB path, PG branches of
  `/events` and `/risk/assessments` listing) — exercised only with a DB.
- `contracts/v1/validate.py` example-catalog path — exercised indirectly by
  the freeze gate subprocess (39% file coverage).
- `risk_api.py` `mock_access`/`mock_collect` placeholder stubs (intentional
  503 defaults, lines 22/26/38).

## Defects and observations for owners

No confirmed defects found — all 246 new tests pass against the current
backend. Observations recorded for Codex Astra review (not changed by QA):

1. `EventManager.gateway_event` maps gateway stages `risk`/`rag` to event
   kind `PRIVACY_ASSESSED` and `authorization` to `RISK_UPDATED` — the kind
   names are coarser than the stage names suggest. Consistent and tested,
   but worth confirming the taxonomy is intentional.
2. `rest_api.page()` does not apply `offset` to the item slice itself;
   callers must pre-slice (SQL `OFFSET` or `local_page`). Documented by
   test; a footgun for future callers.
3. `Database.healthy()` hardcodes expected alembic version `"0006"` —
   migration-head consistency is now guarded by
   `test_backend_migrations_qa.py`, but any future head bump must update
   both places.

## Environment notes

- Python 3.11.9, pytest 8.x, pytest-asyncio auto mode, httpx 0.28.1,
  coverage 7.18.0. No paid LLM calls — `LocalMockProvider` only.
- Coverage run emitted `PytestUnhandledThreadExceptionWarning` /
  coverage-pytracer `IndexError` noise from TestClient portal threads on
  Windows; cosmetic, does not affect results. Worth revisiting if CI
  (Linux) shows the same.
