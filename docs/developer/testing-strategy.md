# SentinelAI X — Testing strategy (Phase 7)

Companion to [qa-architecture.md](qa-architecture.md). This document defines
*what* is tested, *how* fixtures are governed, and *which* commands are
canonical. It does not replace owner test suites; it orchestrates and
verifies them.

## 1. Test taxonomy

| Layer | Owner | Tooling | Runs in CI |
|---|---|---|---|
| Unit / component | Each service owner | pytest (+pytest-asyncio), node:test + Testing Library | Yes — per-service jobs |
| Property / invariant | Service owners; Copilot adds cross-cutting invariants in `tests/` | Hypothesis (Python), fast-check-style manual generators (TS) | Yes where deps allow |
| Contract / API | Codex (frozen v1), OpenCode (OpenAPI drift), Copilot (acceptance) | `backend.contracts.v1.validate`, `backend.verification.release_contracts`, openapi-typescript diff | Yes — hard gate |
| Integration | Codex (Postgres), Cline (compose/nginx/k8s), Copilot (repo-level) | Service containers, TestClient, docker compose config | Yes where daemon/services exist; otherwise recorded BLOCKED |
| Security / defensive validation | Devin (security tests), Copilot (scanners) | pytest security suite, bandit, gitleaks, pip-audit, npm audit, trivy, CodeQL (if plan permits) | Yes |
| Browser / E2E | OpenCode | Playwright-core against production fixture build, axe-core, Lighthouse-class metrics via `frontend/tests/performance-browser.mjs` | Yes — frontend job |
| Reproducibility | Cline/DeepSeek/Qwen owners; Copilot verifies hashes | Seeded generators, frozen artifacts, `reproducibility_hash` comparisons | Yes — deterministic subset |
| Performance | Cline (benchmarks), OpenCode (frontend perf), Copilot (gate thresholds) | `backend.verification.benchmarks`, `digital_twin` benchmark harness, frontend perf script | Scheduled + on-demand; thresholds reviewed, not auto-failed on noisy runners |

## 2. Fixture and synthetic-data policy

- **Fixtures are synthetic by construction.** Reserved domains
  (`example.com`), fictional entity vocabularies, `LicenseRef-SentinelAI-Synthetic-1.0`
  licensing on dataset fixtures. No real customer prompts, credentials,
  personal data, or production identifiers — including inside
  negative/security tests.
- **Canary secrets in tests are fake.** Secret-scanning tests embed
  clearly-invalid patterns (e.g., `AKIA`-prefixed strings with impossible
  checksums or `TEST-ONLY-NOT-A-SECRET` literals) that must never be real
  credentials. Gitleaks allowlists are path-scoped and reviewed.
- **Determinism.** Any test asserting reproducibility fixes the seed and
  asserts hash/metric equality; any test asserting *difference* must show
  the seed/config that differs. Never assert on wall-clock alone.
- **Bounded everything.** Tests respect owner-enforced bounds (page sizes,
  job concurrency, timeouts). A test that needs more than the documented
  bound is a defect report, not a test change.
- **No network.** Loopback only. `pytest` sockets are not blocked globally
  (owner suites need localhost servers), but CI jobs must not reach
  external hosts; provider adapters under test are mocks.

## 3. Coverage policy

- Coverage is measured per service, never as one monorepo number.
- Tests are excluded from the application-code denominator (Phase 3's
  75.44% figure already excludes `tests/`; keep that convention).
- Floors are in [qa-architecture.md §4](qa-architecture.md). A floor may be
  raised but never lowered without an owner-approved, documented exception
  recorded in the PR and `docs/architecture/decisions.md` if material.
- Coverage reports are uploaded as artifacts; the *number in the report
  must come from a real run* — no hand-edited coverage files.

## 4. Flake and quarantine policy

- A flaky test is a defect. Quarantine requires: owner notified, issue
  filed, `pytest.mark.quarantine` (or CI `continue-on-error` scoped to the
  single test) with an expiry date ≤ 14 days, and a tracking entry in the
  verification evidence. Quarantined tests are reported as
  `skipped/quarantined`, never deleted silently.
- Tests requiring unavailable prerequisites (Docker daemon, GPU, licensed
  dataset, live Qdrant, real JWKS) must `skipif`/`pytest.skip` with a
  machine-readable reason and be listed in the evidence as BLOCKED, not
  passed. CI supplies what it can (Postgres, Redis, browsers, Docker).

## 5. Canonical commands

Python 3.12 is the target. On this Windows host `py -3.12` selects 3.12.10;
`python` is 3.11.9 (used for local smoke only — results labeled as such).

The centralized suite lives in `tests/` with category directories
(`unit/ integration/ api_contract/ security_regression/ authorization/
privacy/ performance/ accessibility/ end_to_end/` plus `fixtures/`,
`mocks/`, `reports/`). Full layout and per-category commands:
`tests/README.md`. Summary:

```bash
# Cross-project acceptance suite (this directory)
python -m pytest tests/ -q
python -m pytest tests/ -m unit -q                    # by marker
python -m pytest tests/unit tests/api_contract -n auto  # parallel (pytest-xdist)

# Owner suites — run by explicit path; pytest.ini testpaths only covers two owners
python -m pytest backend/tests -q
python -m pytest security/tests -q
python -m pytest ml_engine/tests -q
python -m pytest knowledge_security/tests -q
python -m pytest digital_twin/tests -q
python -m pytest integration -q            # currently collects 0 tests (Phase 8 scope)

# Contract gates
python -m backend.contracts.v1.validate --candidate
python -m backend.verification.release_contracts

# Coverage examples
python -m pytest backend/tests -q --cov=backend/core --cov=backend/llm_providers --cov-report=term-missing
python -m pytest knowledge_security/tests -q --cov=knowledge_security --cov-report=term-missing
python -m pytest tests/ -q --cov=tests/fixtures --cov=tests/mocks --cov-report=term-missing
```

Frontend (from `frontend/`, Node 24):

```bash
npm ci
npm run typecheck && npm run lint && npm run format:check
npm run test && npm run test:coverage          # unit/RTL + core coverage
npm run build                                  # production build
# Contract drift: regenerate and diff
npm run generate:api-types   # then `git diff --exit-code src/types/generated-api.ts`
npm run test:workflows && npm run test:security && npm run test:accessibility
npm run test:performance     # fixture build served on loopback
npm audit && npm run scan:secrets
```

## 6. What `tests/` contains (Phase 7)

Category layout (see `tests/README.md` for the full table):

| Directory | Purpose |
|---|---|
| `unit/` | Seed/env-guard helpers, fixture builders, repo config & hygiene invariants |
| `integration/` | Mock-boundary tests wiring `tests/mocks/*` doubles together |
| `api_contract/` | Frozen v1 validator + event-envelope shape checks |
| `security_regression/` | Production-target guard verification |
| `authorization/`, `privacy/` | Cross-project authz/privacy contract invariants |
| `performance/`, `accessibility/` | Advisory budgets / pointers to owner evidence |
| `end_to_end/` | Phase 8 placeholder — skips unless `SENTINEL_E2E_URL` set |
| `fixtures/`, `mocks/` | Synthetic builders + deterministic service doubles |
| `reports/` | Gitignored `latest-run.json` session summaries |
| `conftest.py`, `pytest.ini` | Markers, guards, seeds, cleanup registry, async config, timeout |

Deliberately *not* in `tests/`: re-running owner unit suites (they run in
their own jobs), Phase 8 assembled-system smoke (Claude Code), and any
check that would duplicate an owner gate.

## 7. Evidence standard

Every reported result must include: git revision, OS, Python/Node version,
command, duration, pass/fail/skip counts, and tool versions for scanners.
CI uploads artifacts; local runs are recorded in
`docs/developer/` verification notes. Phase reports are claims — CI
artifacts are evidence.
