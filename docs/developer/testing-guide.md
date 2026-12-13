# Testing guide — SentinelAI X

How to execute every test layer locally. Companion:
[development-workflow.md](development-workflow.md) (setup),
[ci-cd-release.md](ci-cd-release.md) (CI, gates, release).

Labels: **Verified** = executed during Phase 7 with stated results;
**Prepared** = correct against committed config, not executed end-to-end
here (needs Docker/GPU/Phase 8 services).

All Python commands assume an activated venv with the relevant manifests
installed (see development-workflow §3). All pytest runs emit
`-rs`/`-ra` so skips and xfails are always visible.

---

## 9. Unit test execution

Cross-service unit/QA contracts:

```powershell
python -m pytest tests/unit -q
python -m pytest tests/unit/test_fixture_consistency.py -q
```

```bash
python -m pytest tests/unit -q
```

Service-internal unit suites (run in the service's own environment):

```powershell
cd backend;      python -m pytest tests -q
cd ..\security;  python -m pytest tests -q
cd ..\ml_engine; python -m pytest tests -q          # CPU profile by default
cd ..\knowledge_security; python -m pytest tests -q
cd ..\digital_twin; python -m pytest tests -q
```

```bash
(cd backend && python -m pytest tests -q)
(cd security && python -m pytest tests -q)
(cd ml_engine && python -m pytest tests -q)
(cd knowledge_security && python -m pytest tests -q)
(cd digital_twin && python -m pytest tests -q)
```

Backend DB-backed tests need PostgreSQL — locally either run
`docker compose -f docker-compose.test.yml up -d postgres` (**prepared**) or
set `SENTINEL_DATABASE_URL`; CI provides a `postgres:16` service container.

## 10. Component test execution

Component suites are the per-area directories under `tests/`:

```powershell
python -m pytest tests/authorization -q     # Zero Trust authorization
python -m pytest tests/privacy -q           # Privacy regression
python -m pytest tests/accessibility -q     # Accessibility contracts
python -m pytest tests/infrastructure -q    # Compose/Dockerfile/k8s/nginx/monitoring QA
python -m pytest tests/secret_scanning tests/supply_chain -q
python -m pytest tests/security_scan -q     # Finding aggregator
python -m pytest tests/dependency_management -q
python -m pytest tests/quality -q           # Release-gate framework
python -m pytest tests/research_integrity -q
python -m pytest tests/reports -q           # Defect register + RTM (verified: 11 passed)
python -m pytest tests/performance -q       # Benchmark registry/harness contracts
```

Same paths work identically in Bash/WSL2 (pytest is platform-neutral).

## 11. API contract test execution

```powershell
python -m pytest tests/api_contract -q
python -m tests.api_contract.build_matrix    # rebuild compatibility matrix report
```

Contract discovery hard-imports every owner's modules — install **all five**
service dependency sets (backend, security, ml_engine, knowledge_security,
digital_twin) into the environment first (**prepared**; CI job
`api-contract-tests` does exactly this). Known pinned defects D-CONTRACT-1..7
and the intentional R-09 drift gate are documented in
[defect-register.md](defect-register.md); expect xfails and one intentional
failure until owners resolve them.

## 12. Component-level integration test execution

```powershell
python -m pytest tests/integration -q
```

INT-01..10 are component-boundary suites that run against mocks/loopback —
**verified** pattern (mock-boundary). INT-P8-01..05 are Phase-8 gates that
stay `NOT_RUN` until these env vars point at real services:

| Gate | Variable | Service |
|---|---|---|
| INT-P8-01 | `SENTINEL_E2E_URL` | backend ↔ twin real HTTP |
| INT-P8-02 | `SENTINEL_DATABASE_URL` | backend ↔ Postgres/Redis |
| INT-P8-03 | `SENTINEL_QDRANT_URL` | RAG ↔ Qdrant |
| INT-P8-04 | `SENTINEL_MLFLOW_URL` | research ↔ MLflow |
| INT-P8-05 | `SENTINEL_E2E_URL` | full-system smoke |

## 13. Authorization regression test execution

```powershell
python -m pytest tests/authorization -q
python -m pytest tests/security_regression -q
```

`tests/security_regression` executes the SR-01..SR-28 mandatory invariants.
To rebuild the traceability matrix with real per-test results:

```powershell
python -m tests.security_regression.build_matrix
```

This runs every mapped pytest target and rewrites
`docs/developer/security-requirements-matrix.md`; exit code is non-zero if
any mandatory requirement fails (**verified** — it is the release gate used
by `code-quality.yml` and `security-scan.yml`). Two strict xfails pin
D-MCP-1/D-MCP-2 — they XPASS-fail once Devin fixes them.

## 14. Privacy regression test execution

```powershell
python -m pytest tests/privacy -q
python -m pytest knowledge_security/tests -q -k "privacy or redaction or classification"
```

The knowledge-security privacy subtree (`knowledge_security/privacy`) is
measured separately at the proposed 90% target — see
[release gates](ci-cd-release.md#31-release-quality-gates). Requires the
knowledge_security environment (§3).

## 15. ML smoke test execution (CPU-only)

```powershell
cd ml_engine
python -m pytest tests -q          # CPU profile: base + dev requirements only
```

The CPU profile deliberately excludes torch/transformers/torch_geometric —
transformer tests are duck-typed to run without PyTorch, and GPU/training
experiments are excluded by design (**verified** in CI `ml-smoke-tests`).
Known findings: `behavioral_analysis` stubs (D-ML-1) and 3 multi_agent
failures + 1 flaky (D-ML-2) — see the defect register.

### Optional GPU / extended profile (**prepared**)

```powershell
pip install -r ml_engine\requirements-transformer.txt   # adds torch stack
pip install -r ml_engine\requirements-graph.txt
$env:PYTORCH_ENABLE_MPS_FALLBACK="1"                    # Apple Silicon only
python -m pytest tests -q -m "requires_gpu"
```

GPU-marked tests self-skip when CUDA is absent. No GPU present on the Phase 7
machine — GPU benchmarks are `planned` in `tests/performance/registry.py`.

## 16. Digital twin test execution

```powershell
python -m pytest tests/unit -q -k twin
python -m pytest tests/integration/test_twin_api_qa.py -q
cd digital_twin; python -m pytest tests -q
```

Deterministic: dataset/event streams are seeded (`SENTINEL_SIMULATION_SEED`);
wall-clock latency metrics are excluded from determinism assertions.
Expect strict xfails for D-TWIN-1..6 — see defect register.

## 17. Frontend browser test execution

Mock-mode only until Phase 8. From `frontend/`:

```powershell
npm run test:e2e                                   # Playwright runner, mock mode default
node tests/e2e/run.mjs --mode mock --suite all     # explicit mock, all suites
node tests/e2e/run.mjs --mode mock --suite smoke   # chromium × 4 viewports + firefox/webkit desktop
npm run test:workflows                            # mock workflow suite (needs fixture server)
npm run test:security                             # security browser suite
npm run test:accessibility                        # accessibility browser suite
npm run test:performance                          # frontend perf suite
```

```bash
cd frontend && node tests/e2e/run.mjs --mode mock --suite all
```

- `--mode=live` exists but **must not be run** until `SENTINEL_E2E_URL`-class
  integrated services exist; it is Phase 8 scope.
- **Server requirement (verified)**: the workflow tier needs `next dev`, not
  a production build. `trustedLoginDestination` only allows `http://localhost`
  redirect targets when `NODE_ENV=development`, and
  `NEXT_PUBLIC_ENABLE_MOCK_AUTH=true` (as in a local `.env.local`) activates
  the dev mock provider which hides the SSO flow. Run:
  `NEXT_PUBLIC_ENABLE_MOCK_AUTH=false npm run dev -- --hostname 127.0.0.1 --port 3118`
  then `node tests/e2e/run.mjs --mode mock --base-url http://127.0.0.1:3118`.
  The CI `browser-e2e-mock` job is configured the same way. Smoke tier alone
  passes against a production build; workflow tier fails there by design.
- Browser-channel suites need `SENTINEL_VERIFY_URL`, `SENTINEL_SECURITY_URL`,
  `SENTINEL_A11Y_URL` pointing at the fixture servers the runner starts, or
  set them to the runner's printed URLs (**prepared** — CI starts fixture
  builds; locally the runner prints the ports).
- `SENTINEL_BROWSER_CHANNEL=chromium` selects bundled Playwright chromium on
  machines without branded Chrome/Edge.
- Artifacts (screenshots/traces on failure) land in `frontend/test-artifacts/`
  and `frontend/test-results/` — gitignored.

## 18. Accessibility test execution

```powershell
python -m pytest tests/accessibility -q           # contract tests (always runnable)
cd frontend; npm run test:accessibility            # axe browser suite (mock)
```

Contract tests verify the framework, taxonomy, committed report schema and
the 25-area coverage claim. The browser suite needs a **dev server with the
mock auth provider** — it drives the "Enter isolated preview" flow that only
exists when `NODE_ENV=development` and `NEXT_PUBLIC_ENABLE_MOCK_AUTH=true`
(verified: 294 layouts / 90 scans / 6 keyboard scenarios, 0 findings):

```powershell
cd frontend
$env:NEXT_PUBLIC_ENABLE_MOCK_AUTH="true"
npm run dev -- --hostname 127.0.0.1 --port 3108
# second terminal:
$env:SENTINEL_A11Y_URL="http://127.0.0.1:3108"; npm run test:accessibility
```

A production build cannot run this suite — the preview button does not
exist there (CI `browser-fixture-suites` starts a dedicated dev server for
it). `test:workflows`/`test:security` pass against a normal production
build since they mock at the route layer.

## 19. Performance benchmark execution

```powershell
python -m tests.performance.run list              # all 26 registered benchmarks
python -m tests.performance.run run --bench BEN-RISK --profile lightweight
python -m tests.performance.run baseline --bench BEN-RISK
python -m tests.performance.run compare --bench BEN-RISK
python -m tests.performance.run report            # → docs/developer/performance-report.md
```

```bash
python -m tests.performance.run list
python -m tests.performance.run run --bench BEN-EVT --profile lightweight --runs 150
```

- Profiles: `lightweight` (CI smoke), `standard`, `extended` (research).
  `SENTINEL_PERF_RUNS` overrides trial counts.
- Only `wired` benchmarks (5 synthetic offline workloads) execute locally;
  `owner-suite` entries point at authoritative owner harnesses and report
  NOT_RUN rather than duplicating them; `planned` GPU entries record only
  when CUDA exists.
- All thresholds are **provisional** pending hardware validation; baselines
  live under `tests/performance/baselines/` (committed) and results under
  gitignored `tests/performance/results/`.
- Comparisons require matching OS + Python + profile or they report
  `NOT_COMPARABLE`.

## 20. Research reproducibility checks

```powershell
python -m tests.research_integrity.build_report    # → docs/developer/research-integrity-report.md
python -m pytest tests/research_integrity -q
```

Validates dataset provenance/licensing/versioning, seeds, model versions,
configs, hardware/dependency records, experiment IDs, metric ranges,
baseline/ablation/statistics inputs, result tables, figure source data,
artifact refs, citations/bibliography, LaTeX (skipped `not_run` without
pdflatex), reproducibility instructions, AI-assistance and author
contribution disclosure — across DeepSeek's ml_engine experiments, Qwen's
research tree, and Cline's twin results. Findings are pass/warn/fail/
manual_review — never auto-declared fraud. First run: 237 pass / 61 warn /
0 fail / 2 manual_review / 1 not_run.

## 21. Static analysis execution

```powershell
python -m ruff check tests/                     # hard gate — must be clean
python -m ruff check backend security ml_engine knowledge_security digital_twin   # per-service (owner baselines)
python -m compileall -q backend security ml_engine knowledge_security digital_twin tests frontend/scripts
cd frontend; npm run typecheck; npm run lint; npm run format:check
```

```bash
python -m ruff check tests/
python -m compileall -q backend security ml_engine knowledge_security digital_twin tests
cd frontend && npm run typecheck && npm run lint && npm run format:check
```

- `ruff check tests/` is a **gate** (verified clean).
- Per-service ruff/mypy are **advisory** in CI pending owner baselines —
  findings are reported, not suppressed.
- mypy is run per-service where configured; there is no repo-wide mypy gate.

## 22. Dependency security checks

```powershell
python -m pip_audit -r backend\requirements.txt --format json --output pip-audit-backend.json
cd frontend; npm audit --json > npm-audit.json
```

```bash
python -m pip_audit -r backend/requirements.txt --format json
cd frontend && npm audit --json
```

The CI equivalents iterate all 13 Python manifests + the npm lockfile —
see `.github/workflows/security-scan.yml` (`pip-audit`, `npm-audit` jobs) and
`tests/security_scan/aggregate.py` for normalization/dedup/exception
handling (`tests/supply_chain/exceptions.yaml`). Dependency inventory +
update policy: [dependency-management.md](dependency-management.md).

## 23. Secret scanning

```powershell
python -m pytest tests/secret_scanning -q
cd frontend; npm run scan:secrets
```

```bash
python -m pytest tests/secret_scanning -q
cd frontend && npm run scan:secrets
```

CI uses pinned **gitleaks v8.24.3** over full history (SARIF upload) —
see `security-scan.yml`. Reports mask secret-shaped tokens; never paste
real secret values into issues or docs.

## 24. Container configuration validation

```powershell
python -m pytest tests/infrastructure -q
python -m trivy config .
```

```bash
python -m pytest tests/infrastructure -q
trivy config .
```

`tests/infrastructure` statically validates compose files, Dockerfiles,
k8s manifests, nginx and monitoring config (**verified** contract tests).
`trivy config` (**prepared** — needs trivy installed; CI runs it via
`aquasecurity/trivy-action@0.28.0`). Known defects D-INFRA-1..3 in the
register. Actual image builds/scans happen in `cd.yml` post-build —
requires Docker (**prepared**, no daemon verified locally).

## 25. Coverage report generation

```powershell
python -m pytest tests/quality -q --cov=tests.quality --cov-report=term-missing
python -m pytest <suite> -q --cov=<package> --cov-report=xml:coverage.xml
cd frontend; npm run test:coverage        # enforces 85% on verified core modules
```

Coverage is measured **per component**, never as one aggregate — the
release-gate evaluator computes per-file coverage for each gate's path
prefixes and excludes test files themselves. Proposed targets (85% core /
90% authorization + privacy-retrieval, all `enforcement=proposed` pending
human approval): see [ci-cd-release.md](ci-cd-release.md#31-release-quality-gates)
and `tests/quality/release_gates.py`.

---
