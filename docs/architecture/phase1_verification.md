# Phase 1 backend verification — 2026-11-28

This is the earlier verification run against migration 0005. For the review candidate at revision 0006, use the [completion report](../agent_handoffs/PHASE_1_COMPLETION_REPORT.md).

Verified the working tree on `feature/core-backend` using Windows x64, CPython 3.12.10, synthetic requests and a disposable, password-protected PostgreSQL 16.2 cluster bound to loopback. This is a backend verification run. The Git HEAD for the frozen contracts alone does not contain the entire tested working tree.

## Results

| Check | Measured result |
|---|---|
| Syntax and static types | Python compiled all 51 backend Python files. Pyright 1.1.414 analyzed all 51, including migrations, tests and benchmarks, with zero errors and warnings under its default checking mode. Windows application control blocked mypy's native DLL. |
| Ruff 0.17.6 | E4/E7/E9/F checks passed. The full lint run still reports four I001 import-order findings and one UP017 UTC-alias finding in frozen contract sources. Correcting those would alter the v1 release hashes. |
| Tests | 108 passed, zero failed, zero skipped in 15.31 s. One Starlette TestClient deprecation warning concerns AnyIO's BlockingPortal alias. |
| Test groups | 23 REST contract, 15 gateway, 31 risk, 7 event, 8 orchestrator, 8 provider, 4 foundation, 11 added regressions, and 1 database integration scenario containing multiple independent checks. |
| Database | Upgraded to 0005, downgraded to base, upgraded again and checked ORM drift. Exercised restricted-role reads, organization isolation, cross-tenant foreign-key rejection, transaction rollback, seed idempotency, retention, event recovery, risk/workflow history and metadata routes. The test shut down its cluster. |
| Frozen contracts | Verified 24 synthetic exchanges, three generated wire schemas and the release checksums. |
| Dependencies | All 10 direct runtime/test requirement pins matched installed distributions. `pip check` found no broken installed requirements. |
| Secret scan | detect-secrets scanned the backend working files with 27 offline detectors and credential verification disabled. All 28 findings were SHA-256 strings in the validated v1 freeze manifest. No credential findings remained after triage. This scan did not inspect Git history. |

## Defects fixed and review findings

- The legacy risk route could consult a different verifier from the canonical route. Both now prefer the configured independent API authority. The fallback risk verifier has a bounded deadline. Access and submission adapters can no longer propagate arbitrary public error statuses or sensitive exception text.
- An invalid dashboard grant could raise an internal exception. The subscription now checks the grant type, organization and expiry before accepting the connection. Slow-subscriber cleanup now checks the listener set's identity before removing it, preserving a replacement subscription.
- Cancellation during workflow submission could leave work running after the caller lost its handle. Submission now cancels and joins that child. The runner continues to bound workflow count, agent concurrency and retries.
- Database pool acquisition and connection establishment were bounded, but query execution could wait indefinitely. Runtime connections now have a ten-second command and server statement timeout. The ORM base explicitly models organization-scoped records, and event reservation validates its persisted state before delivery.
- Invalid database and Redis transport schemes now fail settings validation. Settings validation messages hide input values. Risk classifications and owner route annotations were tightened after static analysis. Request logs use correlation IDs, route templates, status and elapsed time; HTTP failure logs record the exception type.

## Coverage and performance

Coverage.py 7.17.5 measured all Python modules in `backend/core` and `backend/llm_providers` during the complete suite. It measured **881/942 statements (93.52%)**, **163/206 branches (79.13%)**, and **90.94% combined**. The 85% aggregate target was met. Event management individually measured 79.85% combined. HTTP, database and migration code ran in the suite but is outside this coverage denominator.

Local sequential measurements below used 100 warmups and 1,000 timed samples per operation, with coverage disabled. Latencies include Python scheduling and local data processing.

| Operation | Median | p95 |
|---|---:|---:|
| Score six current risk signals | 67.20 µs | 82.61 µs |
| Authorized gateway call with synthetic services, local provider and no-op audit sink | 50.30 µs | 71.51 µs |
| Publish and receive one event with in-memory persistence and transport | 13.30 µs | 17.90 µs |

These numbers do not measure HTTP throughput, provider network calls, concurrent load, database capacity or production tail latency.

## Outstanding limitations

- A vulnerability advisory check was not completed. Automatic approval review rejected sending the exact dependency inventory to public PyPI endpoints. Dependency compatibility passed locally; CVE status remains unknown.
- Redis transport was exercised with mocks. Live Redis, TLS, deployment credentials, external provider SDKs and other agents' implementations were not verified. The mock provider incurred no API costs.
- Pagination is bounded, but sorting event history by a timestamp extracted from JSON can require a per-organization sort. Production-sized query plans, large-table retention, soak testing and multiworker behavior remain unmeasured. Per-worker rate limits, circuit breakers and cancellation have their documented process scope.
- The full Ruff findings and TestClient deprecation warning remain open. Coverage is not exhaustive. Several Phase 1 implementation files were untracked at verification time; reproduce against the tested working tree or a commit containing it. No project-wide CI/CD infrastructure was changed.

## Reproduction

Install the runtime and test requirements into an isolated Python 3.12 environment, plus coverage, Ruff, Pyright and detect-secrets. Put PostgreSQL's initdb and pg_ctl on PATH and use disposable temporary storage.

```text
python -m coverage run --branch --source=backend/core,backend/llm_providers -m pytest -q -p no:cacheprovider backend/tests
python -m coverage report --precision=2
python -m backend.contracts.v1.validate
python -m pip check
ruff check --no-cache backend
pyright --pythonpath <isolated-python> --pythonversion 3.12 backend
python -m detect_secrets scan --all-files --no-verify backend
python -m backend.verification.benchmarks
```

[Machine-readable measurements](../../backend/verification/results.json) · [Benchmark implementation](../../backend/verification/benchmarks.py) · [Regression tests](../../backend/tests/test_phase1_regressions.py)
