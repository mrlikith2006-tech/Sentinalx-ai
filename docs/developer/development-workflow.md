# Developer workflow and environment setup — SentinelAI X

Audience: any developer (human or agent) setting up a local environment for
the SentinelAI X repository. Companion documents:

- [Testing guide](testing-guide.md) — every test suite and how to run it.
- [CI/CD and release](ci-cd-release.md) — workflows, quality gates, CD, defect
  reporting and PR procedures.
- [Testing strategy](testing-strategy.md) and [QA architecture](qa-architecture.md)
  — design rationale.

Conventions used below:

- **Verified** — the command was executed in this repository during Phase 7
  QA work and produced the stated result.
- **Prepared** — the command is correct against committed configuration but
  has not been executed end-to-end in this environment (e.g. needs Docker,
  a GPU, or the Phase 8 integrated system).

Shell snippets are given for **PowerShell** (Windows), **Bash** (Linux/macOS),
and **WSL2** where behavior differs. Unless noted, commands run from the
repository root.

---

## 1. Repository development workflow

SentinelAI X is a multi-service research platform built by eight agents with
strict ownership boundaries (`AGENTS.md`):

| Area | Owner | Path |
|---|---|---|
| Core backend, contracts | Codex | `backend/` |
| Zero Trust security | Devin | `security/` |
| ML intelligence | DeepSeek V4 Flash | `ml_engine/` |
| Knowledge security / research | Qwen | `knowledge_security/` |
| Digital twin + infrastructure | Cline | `digital_twin/`, `infrastructure/` |
| Frontend | OpenCode | `frontend/` |
| Tests, CI/CD, QA evidence | GitHub Copilot | `tests/`, `.github/`, `docs/developer/` |
| Final integration | Claude Code | `integration/` |

Rules that affect daily work:

1. Edit only inside your owned tree. Cross-module changes require an explicit
   ownership change recorded in `docs/architecture/decisions.md`.
2. Shared contracts under `backend/contracts/v1/` are frozen; breaking changes
   need a documented proposal and approval from Codex plus affected owners.
3. Never commit secrets, credentials, personal data, or real customer
   prompts. `.env.example` carries names and placeholders only.
4. Mocks/stubs must be explicitly named, deterministic, and never implied to
   be production-ready.
5. Report only checks that actually ran. A skip is evidence of a missing
   prerequisite, never a pass.
6. Defects go to the owning agent via the [defect register](defect-register.md)
   process — see [ci-cd-release.md](ci-cd-release.md#29-defect-reporting).

Branch workflow: feature branches (`feature/<name>`) merge to `main` only
with human approval. `main` and `release/**` pushes trigger the full CI
matrix; `feature/**` pushes run path-filtered subsets.

## 2. Development environment prerequisites

| Tool | Version used in Phase 7 | Notes |
|---|---|---|
| Python | 3.11.9 (verified); project targets 3.12 per `AGENTS.md` — see limitations | `pyproject.toml` ruff target is `py311` |
| Node.js | 24.x (verified v24.16.0) | Required for `frontend/` |
| npm | 11.x (verified 11.13.0) | Lockfile `frontend/package-lock.json` is authoritative |
| Git | any recent | |
| Docker + Compose | optional for local services | Needed for container/infra verification |
| PostgreSQL 16 | optional | Only for backend DB-backed tests (CI provides a service container) |
| Redis | optional | Backend tests use in-memory paths; not required locally |
| GPU (CUDA) | optional | Only for extended ML benchmarks; everything else is CPU-only |
| Playwright browsers | optional | `npx playwright-core install` inside `frontend/` |

Verified on this machine: Python 3.11.9, Node v24.16.0, npm 11.13.0,
pytest 8.4.2, ruff 0.17.6, PyYAML 6.0.3.

## 3. Python environment setup

There is **no single root dependency file** — the repository-root
`requirements.txt` is an untracked 0-byte stray and installing it installs
nothing. Each service owns its manifest:

```
backend/requirements.txt            backend/requirements-test.txt
security/requirements.txt
digital_twin/requirements.txt
knowledge_security/requirements.txt
knowledge_security/requirements-documents.txt
knowledge_security/requirements-documents-test.txt
knowledge_security/requirements-retrieval-research.txt
ml_engine/requirements.txt          ml_engine/requirements-dev.txt
ml_engine/requirements-graph.txt    ml_engine/requirements-transformer.txt
```

### Minimal environment for the centralized `tests/` suite (recommended)

The acceptance suite under `tests/` needs: `pytest`, `pytest-asyncio`,
`PyYAML`, `jsonschema`, `coverage`, `ruff`, `httpx`, `pydantic`, `PyJWT[crypto]`,
`cryptography`. Most are already present in a dev environment; the safest
prepared path is a dedicated venv with the manifests you need:

PowerShell:

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install --upgrade pip
pip install -r backend\requirements-test.txt   # pytest stack + backend deps
pip install -r security\requirements.txt
pip install pyyaml jsonschema coverage
```

Bash / WSL2:

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install --upgrade pip
pip install -r backend/requirements-test.txt
pip install -r security/requirements.txt
pip install pyyaml jsonschema coverage
```

> **Prepared, not verified as a single command block** — the per-manifest
> installs were exercised individually during Phase 7; version conflicts
> between service manifests are documented in
> [dependency-assessment.md](dependency-assessment.md) and are why CI
> installs per-job rather than merging everything into one environment.

### Per-service environments

For service-internal suites (`security/tests`, `ml_engine/tests`,
`knowledge_security/tests`, `digital_twin/tests`, `backend/tests`), create a
venv per service or install that service's manifest into the shared venv.
Service suites have pinned, sometimes conflicting requirements — do not
merge them blindly; run each suite in its own environment, matching CI.

## 4. Frontend environment setup

```powershell
cd frontend
npm ci            # lockfile-based install — never npm install for CI parity
```

```bash
cd frontend && npm ci
```

Verified scripts (from `frontend/package.json` — do not invent others):

| Script | Purpose |
|---|---|
| `npm run dev` | Next.js dev server |
| `npm run build` | Production build |
| `npm run typecheck` | `tsc --noEmit` |
| `npm run lint` | ESLint over `src tests scripts next.config.ts` |
| `npm run format:check` | Prettier check |
| `npm run scan:secrets` | Secret-pattern scan of frontend sources |
| `npm test` | node:test + React Testing Library unit suite |
| `npm run test:coverage` | Coverage over verified core modules (enforces 85%) |
| `npm run test:e2e` | Playwright runner (`tests/e2e/run.mjs`) |
| `npm run test:accessibility` | axe-based accessibility browser suite |
| `npm run test:security` | Frontend security regression browser suite |
| `npm run test:workflows` | Mock workflow browser suite |
| `npm run test:performance` | Frontend performance browser suite |
| `npm run generate:api-types` | Regenerate TS types from `backend/contracts/openapi.yaml` |

Browser tests default to locally installed Chrome/Edge channels
(`SENTINEL_BROWSER_CHANNEL` overrides; CI uses bundled chromium). Install
browsers once with `npx playwright-core install` inside `frontend/`
(**prepared** — version pinned by lockfile, verified CLI locally).

## 5. Local testing environment setup

Environment variables use placeholders only — never real credentials.
Copy `.env.example` to `.env` and fill values locally; `.env` is gitignored.

| Variable | Purpose | Example value |
|---|---|---|
| `SENTINEL_ENVIRONMENT` | Runtime environment label | `development` |
| `SENTINEL_DATABASE_URL` | AsyncPG DSN (backend DB tests) | `postgresql+asyncpg://localhost/sentinel_dev` |
| `SENTINEL_REDIS_URL` | Redis DSN (optional) | `redis://localhost:6379/0` |
| `SENTINEL_TEST_SEED` | Deterministic test seed | `42` |
| `SENTINEL_SIMULATION_SEED` | Twin simulation seed | `42` |
| `SENTINEL_E2E_URL` | Phase 8 assembled-system base URL — **leave unset until integration exists** | `http://localhost:8080` |
| `SENTINEL_VERIFY_URL` | Fixture server URL for browser verify suite | `http://localhost:<port>` |
| `SENTINEL_SECURITY_URL` | Fixture server URL for security browser suite | `http://localhost:<port>` |
| `SENTINEL_A11Y_URL` | Fixture server URL for accessibility suite | `http://localhost:<port>` |
| `SENTINEL_PERF_URL` / `SENTINEL_PERF_RUNS` | Performance suite target/trials | `http://localhost:<port>` / `150` |
| `SENTINEL_QDRANT_URL` | Real Qdrant for INT-P8-03 | `http://localhost:6333` |
| `SENTINEL_MLFLOW_URL` | Real MLflow for INT-P8-04 | `http://localhost:5000` |
| `SENTINEL_DATABASE_URL` (integration) | Real Postgres for INT-P8-02 | `postgresql://...` |
| `SENTINEL_HANDOFF_URL` | Handoff-report URL checks | service URL |
| `SENTINEL_BROWSER_CHANNEL` | Browser channel override | `chrome` / `msedge` / `chromium` |
| `SENTINEL_FIXTURE_MODE` | Frontend fixture mode flag | `mock` |
| `SENTINEL_ALLOW_PROD_TESTS` | Explicit opt-in for prod-targeted tests | unset = refused |
| `SENTINEL_OBSERVABILITY_ENABLED` | Observability toggle | `false` |

PowerShell:

```powershell
$env:SENTINEL_ENVIRONMENT="development"
$env:SENTINEL_TEST_SEED="42"
```

Bash / WSL2:

```bash
export SENTINEL_ENVIRONMENT=development
export SENTINEL_TEST_SEED=42
```

## 6. Shared test architecture

`tests/` is the Phase 7 acceptance suite owned by GitHub Copilot. Layout:

| Directory | Contents |
|---|---|
| `tests/conftest.py` | Root fixtures + `pytest_terminal_summary` → `tests/reports/latest-run.json` (gitignored) |
| `tests/pytest.ini` | `asyncio_mode = auto`, `faulthandler_timeout = 300`, `-ra` — used whenever pytest runs under `tests/` |
| `tests/fixtures/` | Deterministic synthetic-data builders (see §7) |
| `tests/mocks/` | 15 deterministic mock services + `contract_check.py` (see §8) |
| `tests/unit/` | Cross-service unit/QA contract tests |
| `tests/api_contract/` | Frozen v1 contract compatibility matrix |
| `tests/authorization/` | Zero Trust authorization regression |
| `tests/security_regression/` | SR-01..SR-28 mandatory invariants + `build_matrix.py` |
| `tests/integration/` | Component-boundary suites INT-01..10 + Phase-8 gates INT-P8-01..05 |
| `tests/end_to_end/` | ACC-01..18 acceptance registry (Phase 8 gated) |
| `tests/performance/` | Benchmark registry, harness, workloads, `run.py` CLI |
| `tests/quality/` | Release-gate framework (`release_gates.py`, `check_repo.py`) |
| `tests/security_scan/` | Security-scan aggregator (`aggregate.py`) |
| `tests/dependency_management/` | Dependency inventory + contract tests |
| `tests/research_integrity/` | Reproducibility/academic-integrity checks |
| `tests/reports/` | Defect register + RTM (`defects.yaml`, `requirements.yaml`, `build_register.py`) |
| `tests/accessibility/` | Accessibility contract tests |
| `tests/privacy/`, `tests/infrastructure/`, `tests/release/`, `tests/secret_scanning/`, `tests/supply_chain/` | Area suites |

Service-owned suites live in each service tree (`security/tests`,
`ml_engine/tests`, `knowledge_security/tests`, `digital_twin/tests`,
`backend/tests`) and run with that service's own dependency set.

> **Known limitation — whole-tree collection:** running bare
> `python -m pytest tests` from the repo root currently fails at collection
> with `ImportError: cannot import name 'Actor'/'assert_safe_test_environment'
> from 'conftest'` — `tests/integration/conftest.py` shadows
> `tests/conftest.py` for sibling modules that do `from conftest import ...`.
> **Run suites per-directory** (as every CI job does), e.g.
> `python -m pytest tests/reports`, `python -m pytest tests/quality`.
> Verified: 3,434 tests collect; the 3 collection errors are exactly the
> conftest-shadowed modules above. This is a known Phase-7 limitation, not a
> product defect.

## 7. Test fixture usage

`tests/fixtures/` provides pure, deterministic builders — no I/O, no
randomness, no real data. Every record carries `synthetic: True`.

| Module | Builders |
|---|---|
| `synthetic.py` | organizations, users, agent identities/permissions/sessions, policies, approval requests, documents, audit records, security events |
| `assessments.py` | risk/behavioral/graph/model/privacy/redaction assessment shapes |
| `research.py` | simulation configs, benchmark results, experiment metadata |
| `infra.py` | Infrastructure fixtures |

Rules (enforced by `tests/unit/test_fixture_consistency.py`):

- Deterministic — same call, same output; fixed synthetic epoch
  (2026-01-01 UTC); pass explicit IDs/seeds for distinct instances.
- Synthetic only — `example.com` domains, credential *references* (never key
  material), placeholder content.
- Events are metadata-only — no prompts, payloads, or content fields.
- Assessments carry `advisory_only: True` — evidence, never authorization
  inputs.

Usage:

```python
from tests.fixtures.synthetic import make_organization, make_agent_identity

org = make_organization()
agent = make_agent_identity(organization_id=org["id"])
```

## 8. Mock service usage

`tests/mocks/` contains 15 deterministic mock services covering every service
boundary (`mock_backend`, `mock_identity`, `mock_authorization`,
`mock_approval`, `mock_mcp`, `mock_inference`, `mock_behavioral`,
`mock_graph`, `mock_xai`, `mock_rag`, `mock_privacy`, `mock_vector_db`,
`mock_events`, `mock_simulation`, `mock_monitoring`).

- Every module declares `PRODUCTION_READY = False`;
  `contract_check.py` enforces the declaration and scans production trees for
  illegal imports.
- Every service accepts `outcome=` per call and `default_outcome=` at
  construction for failure-path testing.
- **Mocks are Phase 7 scope.** Anything running against mocks must be
  labelled mock-based in reports; never imply integrated-system validation.

```python
from tests.mocks.mock_authorization import MockAuthorizationService

authz = MockAuthorizationService(default_outcome="deny")
decision = authz.authorize(agent_ref="agent-1", tool="tool.x")
```

---
