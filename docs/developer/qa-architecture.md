# SentinelAI X — Quality assurance architecture (Phase 7)

Status: design + initial implementation on `feature/quality-assurance`.
Owner: GitHub Copilot (verification, CI/CD, release readiness).
Scope rule: this document defines *how the repository is verified*. It does
not change product behavior, contracts, or ownership boundaries in `AGENTS.md`.

## 1. System under test

| Service | Owner | Test home | Measured suite state (2026-12-11, local) |
|---|---|---|---|
| Backend gateway, REST, risk, events, providers, workflows | Codex | `backend/tests/` | 108 tests collect (Python 3.11.9); 90.92% core coverage reported in Phase 1; requires disposable PostgreSQL for DB tests |
| Zero Trust security (identity, policy, MCP, approvals, audit) | Devin | `security/tests/` | 173 tests collect; Phase 2 review found acceptance-blocking defects (§6) |
| ML engine (inference, detection, graph, adaptive, explanation, federation) | DeepSeek | `ml_engine/tests/` | ~350 tests collect incl. transformer/graph subdirs; Phase 3 reports 4 failing multi-agent tests and 75.4% application coverage (< 85% gate) |
| Knowledge security (privacy, RAG, multimodal, datasets, research) | Qwen | `knowledge_security/tests/` | 321 tests collect; Phase 4 reports 321 passed, 89% coverage |
| Digital twin + infrastructure | Cline | `digital_twin/tests/` | 138 tests collect (137 pass, 1 skip — optional pyarrow); 92% coverage reported |
| Frontend (Next.js 16, React 19) | OpenCode | `frontend/tests/` + `frontend/scripts/` | 48 node:test/RTL tests; Playwright-core browser suites (workflows, security, accessibility, performance); 90.40% line coverage on 11 core modules |
| Integration adapters and smoke validation | Claude Code | `integration/` | Adapters and validators exist; no pytest suite yet — Phase 8 scope |
| Cross-project acceptance | Copilot | `tests/` (this directory) | New: contract freeze, config validity, hygiene gates |

## 2. Testing architecture

### 2.1 Pyramid and distribution

```
                 ┌─────────────────────────────┐
                 │  Release / acceptance gates  │  tests/ + contract validator + evidence report
                 ├─────────────────────────────┤
                 │  Integration & contract tests│  backend DB tests, v1 contract validator,
                 │  (owner suites + tests/)     │  cross-service smoke (Phase 8, Claude)
                 ├─────────────────────────────┤
                 │  Service unit/component tests│  backend, security, ml_engine,
                 │  (owner suites)              │  knowledge_security, digital_twin, frontend
                 ├─────────────────────────────┤
                 │  Static analysis & hygiene   │  ruff, mypy/pyright, eslint, prettier,
                 │                              │  bandit, pip-audit, gitleaks, trivy
                 └─────────────────────────────┘
```

Owner suites remain the authoritative unit/component evidence. The
`tests/` directory holds *cross-project* checks that no single owner can
own: frozen-contract integrity, repository configuration validity,
secret-pattern scanning of committed files, and dependency manifest sanity.

### 2.2 Test execution environments

| Environment | Purpose | Provisioning |
|---|---|---|
| GitHub Actions `ubuntu-24.04`, Python 3.12 | Authoritative CI for all Python suites | `actions/setup-python`, per-service `pip install -r <svc>/requirements*.txt` |
| Disposable PostgreSQL 16 service container | Backend DB integration tests, Alembic up/down/up | `services: postgres` in workflow; ephemeral, synthetic data only |
| Redis service container (optional job) | Event transport interop check | `services: redis`; skipped-with-evidence if not provisioned |
| Node 24 + Playwright browsers | Frontend unit, RTL, and browser suites | `actions/setup-node`, `npx playwright install --with-deps chromium` (+ firefox/webkit for the compatibility matrix job) |
| Docker-enabled runner | Image build smoke, compose config validation, Trivy image scan | `ubuntu-24.04` with Docker preinstalled |
| Local dev (Windows/Linux/macOS) | Developer fast loop | Owner-documented commands; results are *indicative*, CI is authoritative |

Target runtime is **Python 3.12** (project rule). Local verification on this
host used Python 3.11.9 where noted; the 3.12 job is authoritative and any
3.11-only result is labeled as such.

### 2.3 Isolation rules

- Each service installs only its own pinned requirements in its own job.
  Do **not** create a monorepo venv: the services intentionally pin
  different `fastapi`/`starlette` versions (backend `fastapi==0.128.8`;
  digital_twin `fastapi==0.162.7`, `starlette==1.3.1`). A merged environment
  is a known conflict risk (§7, R-04).
- No test may reach external networks. LLM/provider/RAG/vector-store/
  database calls use owner-provided mocks, loopback fixtures, or disposable
  service containers.
- Synthetic data only: `LicenseRef-SentinelAI-Synthetic-1.0` fixtures,
  `example.com` domains, fictional names. No real prompts, PII, or
  credentials — including in negative security tests (use harmless
  canary strings, never live attack payloads).
- Tests asserting *denial* verify the denial happened **before** dispatch
  (no provider/tool call observed), per the Phase 7 contract.

## 3. CI/CD pipeline design

Workflows live in `.github/workflows/`. Path filters keep owner pushes
cheap; a scheduled run provides full coverage.

| Workflow | Trigger | Jobs | Gate role |
|---|---|---|---|
| `ci.yml` | PR + push to `main`, `feature/*` | `changes` (dorny/paths-filter), then fan-out to owner workflows via `workflow_call`, plus `acceptance` aggregator | Required-check aggregator |
| `backend-tests.yml` | `backend/**`, `tests/**`, contract files | lint (ruff), unit+API tests on py3.12, Postgres integration job, coverage report, contract validator | Required for backend changes |
| `frontend-tests.yml` | `frontend/**`, `backend/contracts/openapi.yaml` | typecheck, eslint, prettier, unit/RTL + coverage, contract-drift check (regen OpenAPI types), production build, Playwright workflows/security/a11y on fixture server | Required for frontend changes |
| `security-scan.yml` | PR + weekly schedule + push to `main` | gitleaks (full history on main), bandit, pip-audit per requirements set, npm audit, trivy fs scan | Required; findings triaged, not auto-failed on unreviewed mediums |
| `code-quality.yml` | Python paths | ruff (per-owner config where present), mypy/pyright scoped per service, complexity report | Advisory → required per-service once baselined |
| `dependency-check.yml` | requirements/package manifests, weekly | dependabot metadata check, `pip install --dry-run` resolution per manifest, lockfile integrity (`npm ci --dry-run` equivalent), license inventory | Advisory |
| `cd.yml` | tag `v*` / manual `workflow_dispatch` | build images, trivy image scan, push to GHCR (only if registry secrets configured), attach SBOM | Manual approval gate before any deploy; **no production deploy without explicit human approval** |

### 3.1 Required status checks (release gate)

A pull request is merge-eligible only when:

1. All triggered owner workflows are green, or failures are triaged to the
   owning agent with a filed issue (per `AGENTS.md` cross-module rule).
2. `tests/` acceptance suite passes, including the frozen v1 contract
   validator (`python -m backend.contracts.v1.validate --candidate`).
3. Secret scan (gitleaks) reports zero *verified* findings; candidate
   findings are dispositioned in the PR.
4. Coverage does not regress below the per-service floor (§4) without a
   documented owner-approved exception.
5. Phase-blocking known defects (§6) are either fixed by the owner or the
   milestone is explicitly held — CI reports them; it does not hide them.

### 3.2 Evidence and artifacts

Every CI run uploads: JUnit XML, coverage reports (Cobertura/JSON),
Playwright traces/screenshots/videos on failure, gitleaks/bandit/pip-audit/
trivy reports, and a generated `verification-evidence.md` summary
(revision, runner, tool versions, pass/fail/skip counts, duration).
Evidence artifacts are retained per the repository's artifact policy and
are the input to release review — not a substitute for it.

## 4. Release quality gates

Per-service coverage floors (statement coverage, tests excluded from the
denominator where the owner measures that way):

| Service | Floor | Current evidence | Gate status |
|---|---|---|---|
| backend core/providers | ≥85% (Phase 1 measured 90.92%) | Phase 1 report | enforced when job lands |
| security | ≥85% statement / ≥80% branch (Phase 2 measured 93/91) | Phase 2 report | enforced |
| ml_engine application code | ≥85% excluding tests (Phase 3 measured 75.44%) | **FAILS today** | gate will correctly fail until DeepSeek closes the gap |
| knowledge_security | ≥85% (Phase 4 measured 89%) | Phase 4 report | enforced |
| digital_twin | ≥85% (Phase 5 measured 92%) | Phase 5 report | enforced |
| frontend core modules | ≥85% lines on the declared core list (measured 90.40%) | Phase 6 report | enforced via `npm run test:coverage` |

Additional release gates:

- **Contract freeze:** `backend/contracts/v1/` and `backend/contracts/`
  exports must validate; any diff to frozen files requires the documented
  proposal + Codex/affected-owner approval process.
- **API drift:** regenerated `frontend/src/types/generated-api.ts` must
  match `backend/contracts/openapi.yaml` after line-ending normalization.
- **Lint:** ruff clean per service config; mypy/pyright clean for owned
  scopes (Phase 5 reports mypy clean for `digital_twin/`; other services
  pending baselines).
- **Security:** zero high/critical unreviewed pip-audit/npm-audit/bandit
  findings on release tags; gitleaks clean.
- **Reproducibility:** seeded deterministic suites (digital_twin exp15,
  ml_engine frozen artifacts, knowledge_security seeded research) must
  produce identical hashes/metrics on re-run.
- **No fabrication:** release notes must cite measured evidence only;
  mock/unavailable adapters must be labeled.

## 5. Measurable acceptance criteria (Phase 7 exit)

| ID | Criterion | Measure |
|---|---|---|
| QA-1 | All owner Python suites execute in CI on Python 3.12 | Green `backend-tests`, `security` (in backend-tests or dedicated job), `ml-engine`, `knowledge-security`, `digital-twin` jobs; skip counts reported |
| QA-2 | `tests/` acceptance suite green | `pytest tests/` passes in CI and locally |
| QA-3 | Frozen contracts validate | `release_contracts` + `v1.validate --candidate` pass in CI |
| QA-4 | Frontend gates green | typecheck, lint, format, unit+coverage ≥85% lines, contract drift, production build, Playwright fixture suites |
| QA-5 | Security scanning operational | gitleaks, bandit, pip-audit, npm audit, trivy produce artifacts every PR; dispositions recorded |
| QA-6 | Dependency automation | dependabot.yml covers pip/npm/docker/github-actions ecosystems; PRs opened |
| QA-7 | Release gate documented + enforced | This document + branch protection recommendation recorded; `cd.yml` gated on manual approval |
| QA-8 | Evidence pack | `docs/developer/` + CI artifacts allow a reviewer to reproduce every claimed result |

## 6. Known quality risks carried into Phase 7

Verified from phase reports (not re-litigated here — owned elsewhere):

- **R-01 Phase 2 security defects (owner: Devin).** Cross-tenant approval
  decision/cancel/revoke; attribute-merge overwrite of verified identity in
  policy conditions; service-principal self-grant via `permissions.request`;
  MCP approval cannot be consumed; audit replay dedup unimplemented; S6
  composition layer absent. Phase 2 verdict: NOT COMPLETE.
- **R-02 Phase 3 ML gaps (owner: DeepSeek).** 4 failing multi-agent tests;
  behavioral fingerprinting modules are empty files; application coverage
  75.44% < 85%; ~93 ruff findings; pip-audit unavailable at report time.
- **R-03 Phase 5 infra unverified (owner: Cline / Phase 8).** No Docker
  daemon on dev host: image builds, `compose config`, `nginx -t`, K8s dry-run,
  live Prometheus/Grafana/MLflow all BLOCKED — CI must supply the daemon.
- **R-04 Dependency version skew.** backend `fastapi==0.128.8` vs
  digital_twin `fastapi==0.162.7`/`starlette==1.3.1`; Phase 4 flagged Pillow
  CVEs; Phase 4 environment pip-audit reported ~310 findings mostly outside
  Phase 4 ownership. Per-service CI jobs contain this; a merged-env job
  would mask it.
- **R-05 Python 3.12 gap.** Target is 3.12; Phase 2/3/4 ran on 3.11. CI must
  run 3.12 and surface any incompatibility rather than assume parity.
- **R-06 Phase 6 frontend integration pending (owner: OpenCode + Claude).**
  Session adapter, WS proxy path, port mismatch (app 3000 vs compose/nginx
  80) are integration items; frontend fixture suites must stay isolated
  from production-credential jobs.
- **R-07 `pytest.ini` testpaths** cover only `backend/tests` and
  `security/tests`; other owner suites run by explicit path. `pytest.ini`
  is shared config — Phase 7 documents canonical commands rather than
  editing it unilaterally (see testing-strategy.md §5).
- **R-08 No git remote** is configured in this clone; CI cannot execute
  until the repository is pushed to GitHub. All workflow YAML is validated
  statically until then.
- **R-09 Frozen-contract drift (owner: Codex).** `backend/verification/
  release_contracts.py` currently fails: `freeze.json` (28 files, v1.0.0)
  no longer matches the tree — 10 handoff/report files were added after the
  freeze (PHASE_1–6 reports, phase5 handoffs, twin_api_integration) and 5
  phase handoff docs (`phase_02_devin.md` … `phase_06_opencode.md`) changed
  content. The Phase 1 checker was designed to permit exactly one added
  report; the contract process has not been extended for phases 2–6.
  `tests/test_contract_freeze.py::test_release_contract_manifest` encodes
  this gate and currently fails with the full drift detail — this is
  intentional failing evidence, not a test bug. Codex must either amend
  the freeze manifest through the documented proposal process or narrow
  the frozen discovery scope; Phase 7 does not modify frozen contract
  files.

## 7. What Phase 7 will NOT do

- Implement missing product features or fix owner defects (file them).
- Perform Phase 8 cross-service integration or assembled-system smoke.
- Deploy to production or provision real secrets/receivers.
- Weaken checks, skip-without-evidence, or mark mocks as production-ready.
