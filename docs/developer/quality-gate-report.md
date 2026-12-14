# Quality gate report

Generated: 2026-12-14T13:54:21+00:00

Gate states: **PASSED / FAILED / BLOCKED / NOT_RUN / NOT_APPLICABLE**

| State | Count |
|---|---|
| PASSED | 17 |
| FAILED | 5 |
| BLOCKED | 0 |
| NOT_RUN | 3 |
| NOT_APPLICABLE | 0 |

## Phase 7 — component-level gates

| Gate | Title | Owner | Enforcement | State | Actual | Detail |
|---|---|---|---|---|---|---|
| `G-CONFIG-REQUIRED` | Required configuration files present | Copilot | gate | **PASSED** | — | 8 files verified |
| `G-HANDOFF-REPORTS` | Required handoff reports present | Copilot | gate | **PASSED** | — | 6 phase reports, matrices_v1.md present |
| `G-DOCS-COMPLETENESS` | QA evidence documentation present | Copilot | gate | **PASSED** | — | 14 non-empty qa-evidence docs (min 10) |
| `G-PY-SYNTAX` | Python syntax validation | Copilot | gate | **PASSED** | — | compileall clean on 7 trees |
| `G-PY-LINT` | Python linting (tests/ gate) | Copilot | gate | **PASSED** | — | ruff check tests/ clean |
| `G-PY-LINT-REPO` | Python linting (service trees, advisory) | per-owner | advisory | **FAILED** | backend=17 security=30 ml_engine=238 knowledge_security=153 digital_twin=9 ruff violations (owner baselines, advisory) | advisory — per-owner remediation tracked in code-quality-report.md |
| `G-PY-FORMAT` | Python formatting (advisory) | per-owner | advisory | **FAILED** | 414 files would be reformatted (ruff format --check, advisory) |  |
| `G-PY-TYPING` | Python static typing (advisory) | per-owner | advisory | **FAILED** | mypy: backend+security=75, mlks+dt=502, tests=701 errors (advisory) |  |
| `G-TS-TYPECHECK` | TypeScript type checking | OpenCode | gate | **PASSED** | — | tsc --noEmit clean |
| `G-ESLINT` | ESLint | OpenCode | gate | **PASSED** | — | eslint clean |
| `G-PRETTIER` | Frontend formatting | OpenCode | gate | **PASSED** | — | prettier --check clean after workflows-browser.mjs fix |
| `G-DEP-CONSISTENCY` | Dependency specification & lockfile consistency | Copilot | gate | **PASSED** | — | 53 python specs parse; npm lockfile consistent |
| `G-API-CONTRACT` | API contract compatibility | Copilot | gate | **FAILED** | — | 1133 passed, 323 skipped, 1 failed: R-09 intentional frozen-contract drift (Codex-owned) |
| `G-SEC-INVARIANTS` | Mandatory security invariants (SR-01..SR-28) | Copilot | gate | **PASSED** | — | security_regression 73 passed; SR matrix green |
| `G-COV-BACKEND` | Core backend logic coverage | Codex | proposed | **PASSED** | 87.9% | target 85% (met) — proposed, pending human approval |
| `G-COV-AUTHORIZATION` | Critical authorization logic coverage | Devin | proposed | **PASSED** | 90.1% | target 90% (met) — proposed, pending human approval |
| `G-COV-ML` | Core ML application logic coverage | DeepSeek | proposed | **FAILED** | 75.6% | target 85% (NOT met) — proposed, pending human approval |
| `G-COV-KNOWLEDGE` | Core knowledge security logic coverage | Qwen | proposed | **PASSED** | 85.4% | target 85% (met) — proposed, pending human approval |
| `G-COV-PRIVACY-RETRIEVAL` | Critical privacy and retrieval authorization coverage | Qwen | proposed | **PASSED** | 91.3% | target 90% (met) — proposed, pending human approval |
| `G-COV-TWIN` | Core digital twin logic coverage | Cline | proposed | **PASSED** | 89.5% | target 85% (met) — proposed, pending human approval |
| `G-COV-FRONTEND` | Core frontend logic coverage | OpenCode | proposed | **PASSED** | 92.18% lines / 85.68% branches (all files); core modules >=85% enforced |  |
| `G-BUILD-PYTHON` | Python package/deploy artifact validation | per-owner | advisory | **NOT_RUN** | — | container builds require docker; no daemon in Phase 7 env — cd.yml covers post-build |
| `G-BUILD-FRONTEND` | Frontend production build | OpenCode | gate | **PASSED** | — | next build OK (Next 16.5.0 Turbopack, 68 routes) |

## Phase 8 — full-system gates

| Gate | Title | State | Detail |
|---|---|---|---|
| `G-E2E-ACCEPTANCE` | Full-system acceptance workflows (ACC-01..18) | **NOT_RUN** | Phase 8 — integrated system not yet available |
| `G-INTEGRATED-CONTRACTS` | Cross-service integrated contract checks | **NOT_RUN** | Phase 8 — integrated system not yet available |

## Proposed release quality targets (pending human approval)

These coverage targets are acceptance criteria proposed for release; they are measured per component — never as an aggregate — and do not block merges until a human approves them.

| Gate | Target | Actual | State |
|---|---|---|---|
| `G-COV-BACKEND` | 85% | 87.9% | PASSED |
| `G-COV-AUTHORIZATION` | 90% | 90.1% | PASSED |
| `G-COV-ML` | 85% | 75.6% | FAILED |
| `G-COV-KNOWLEDGE` | 85% | 85.4% | PASSED |
| `G-COV-PRIVACY-RETRIEVAL` | 90% | 91.3% | PASSED |
| `G-COV-TWIN` | 85% | 89.5% | PASSED |
| `G-COV-FRONTEND` | 85% | 92.18% lines / 85.68% branches (all files); core modules >=85% enforced | PASSED |

## Verdict

**FAILED** — blocking Phase-7 gates not passing: `G-API-CONTRACT`

Phase-8 system gates remain **NOT_RUN** until the integrated system exists; this report does not claim release readiness.
