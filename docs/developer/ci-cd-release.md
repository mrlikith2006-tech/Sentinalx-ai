# CI/CD, quality gates and release — SentinelAI X

How automated quality assurance runs, how to troubleshoot it, and how
releases work. Companions: [development-workflow.md](development-workflow.md),
[testing-guide.md](testing-guide.md), [release-operations.md](release-operations.md)
(pipeline internals), [dependency-management.md](dependency-management.md).

---

## 26. GitHub Actions workflows

All workflows live in `.github/workflows/`. Top-level `permissions` are
`contents: read` unless a job needs more (CodeQL alone gets
`security-events: write`). No workflow references production secrets;
`pull_request` (never `pull_request_target`) keeps fork PRs safe.

| Workflow | Trigger | Jobs (summary) |
|---|---|---|
| `ci.yml` | PR, push main/feature/** | Backend unit (postgres:16), service suites, lint/compile gates, JUnit artifacts |
| `backend-tests.yml` | PR/push (path-filtered) | 14 jobs: static checks, backend-unit, zero-trust, authorization-regression, mcp-security, human-approval, ml-smoke (CPU), rag-security, privacy, multimodal, digital-twin, api-contract, coverage, test-report |
| `frontend-tests.yml` | PR/push (path-filtered) | static-quality, unit-coverage, production-build, browser-fixture-suites (mock), browser-e2e-mock (chromium×4 viewports + firefox/webkit), test-report |
| `code-quality.yml` | PR, push, dispatch | repo-config, python/frontend quality, dependency-consistency, component-coverage, coverage-frontend, mandatory-invariants (SR-01..28 + API contract), quality-gate aggregator |
| `security-scan.yml` | PR, push, dispatch | gitleaks, bandit, pip-audit×11, npm-audit, trivy-fs, trivy-config, infra-validation, security-invariants, codeql (gated on `vars.ENABLE_CODEQL`), security-gate |
| `dependency-check.yml` | PR, push, dispatch | dependabot-config contract, pip dry-run×13, npm ci dry-run, inventory report, advisory pip/npm audit |
| `cd.yml` | `v*` tags, dispatch (staging only) | preflight quality gates, security evidence, SBOM, image builds + trivy, release evidence, packaging, approval, status — **no auto-production-deploy/publish** |

Path filtering uses `dorny/paths-filter`: PRs run only affected areas;
pushes to `main`/`feature/**` and manual dispatch run everything. Skipped
jobs are visible in the `test-report`/`quality-gate` aggregators — nothing
is silently bypassed.

## 27. CI troubleshooting

| Symptom | Likely cause | Action |
|---|---|---|
| `ImportError: cannot import name 'Actor' from 'conftest'` | Whole-tree `pytest tests` run — `tests/integration/conftest.py` shadows root conftest | Run suites per-directory (every CI job already does) |
| `xfail`/`XPASS` failures | Strict xfails pin known defects (D-MCP-*, D-TWIN-*) | Expected until owners fix; do not remove the xfail — fix the defect |
| 1 intentional failure: `test_release_contract_manifest` | R-09 frozen-contract drift gate (Codex-owned) | Resolve via contract realignment; never delete the test |
| `requires_integrated_system` skips | `SENTINEL_E2E_URL` unset | Correct before Phase 8 — these are honest skips, not failures |
| `requires_gpu` skips | No CUDA | Expected on CPU runners |
| `requires_docker` skips | No daemon | Expected on hosted runners without docker |
| pip-audit/npm-audit advisory failures | `continue-on-error` by design | Blocking adjudication lives in `security-scan.yml` security-gate |
| CodeQL job skipped | `vars.ENABLE_CODEQL != 'true'` | GHAS not in plan — job reports skipped, not passed; alternative coverage via bandit/trivy |
| `next build` env warnings | `NEXT_PUBLIC_*` route config | Non-secret build-time config documented in `frontend-tests.yml` |
| Fixture-server connection refused | `SENTINEL_VERIFY_URL`/`SECURITY_URL`/`A11Y_URL` unset or wrong | CI sets them per job; locally start the fixture server first |

First-run caveat: several workflows (cd.yml image builds, trivy scans,
playwright browser downloads) have **not** been executed — no CI runner or
docker daemon was available during Phase 7. Contract tests verify
structure; the first real run establishes baselines.

## 28. Dependency update procedures

Policy: [dependency-management.md](dependency-management.md);
config: `.github/dependabot.yml` (weekly Mon, grouped minor/patch vs major,
7d cooldown / 14d ml_engine, ML majors ignored, **no auto-merge ever**).

Manual procedure:

1. Let Dependabot open grouped PRs, or bump deliberately for majors it
   ignores (torch, transformers, torch_geometric, sklearn).
2. Every dependency PR must pass `dependency-check.yml` (dry-run installs,
   lockfile consistency, inventory diff) plus the affected service tests.
3. Human review is mandatory — no auto-merge exists to bypass.
4. Never upgrade merely to silence a scanner warning; pin/exception via
   `tests/supply_chain/exceptions.yaml` with justification instead.
5. After merging, regenerate evidence:
   `python -m tests.dependency_management.report` and refresh
   `docs/developer/dependency-security-report.md`.

## 29. Defect reporting

1. Reproduce with a synthetic test or minimal script — never use real
   credentials or customer data.
2. Check [defect-register.md](defect-register.md): if a `D-*` id exists,
   add evidence to that entry's thread rather than filing a duplicate.
3. New defects are added to `tests/reports/defects.yaml` with all 16
   fields (id, title, module, agent, severity, priority, repro_test,
   expected, actual, evidence, depends_on, remediation, status,
   verification, release_impact) by the QA owner **after** human approval —
   agents do not mass-file GitHub issues.
4. Severity: CRITICAL (exploitable/data-loss), HIGH (control bypass,
   crashes, contract breaks), MEDIUM (wrong behavior, missing validation),
   LOW (cosmetic/edge), INFORMATIONAL.
5. States: OPEN → CONFIRMED → ASSIGNED → IN_PROGRESS → RESOLVED → VERIFIED;
   DEFERRED/BLOCKED allowed. **RESOLVED requires verification=PASSED;
   VERIFIED requires human sign-off** — enforced by contract tests.
6. Failing tests are never deleted to green CI; file the defect and pin it
   with a strict xfail that XPASS-fails on fix.

## 30. Pull request review procedures

- PR template: `.github/PULL_REQUEST_TEMPLATE.md`; issue forms under
  `.github/ISSUE_TEMPLATE/`; `CODEOWNERS` routes review to area owners.
- Before requesting review: run the scoped suites for touched trees
  (testing-guide), `ruff check` on changed Python, `npm run typecheck/lint`
  for frontend changes, and report exactly what ran.
- Contract changes require the ADR path in `docs/architecture/decisions.md`
  plus Codex/producer/consumer approval — reviewers must reject silent
  contract drift.
- Security-relevant changes need the SR invariant suite green
  (`python -m tests.security_regression.build_matrix`).
- Dependabot PRs follow §28; no exceptions to review.
- Merging to `main` requires human approval — agents never self-merge.

## 31. Release quality gates

Two gate layers:

**Component gates** (`code-quality.yml` → `quality-gate` job) evaluate
`tests/quality/release_gates.py` over per-job JSON observations. States:
PASSED / FAILED / BLOCKED / NOT_RUN / NOT_APPLICABLE. Phase-7 gates:

- G-CONFIG-REQUIRED, G-HANDOFF-REPORTS, G-DOCS-COMPLETENESS
- G-PY-SYNTAX, G-PY-LINT (gates); G-PY-LINT-REPO, G-PY-FORMAT, G-PY-TYPING (advisory)
- G-TS-TYPECHECK, G-ESLINT, G-PRETTIER, G-BUILD-FRONTEND
- G-DEP-CONSISTENCY
- G-COV-* per component (85% core proposed / 90% authorization +
  privacy-retrieval proposed — **enforcement=proposed pending human approval**)
- G-SEC-INVARIANTS (SR-01..28, 100%), G-API-CONTRACT (100%)

**Phase-8 system gates** — `G-E2E-ACCEPTANCE`, `G-INTEGRATED-CONTRACTS` —
are always NOT_RUN until the assembled system exists; they can never pass
in Phase 7 by design.

**Security gate** (`security-scan.yml` → `security-gate`): blocks release
readiness on unresolved critical/high findings or failed mandatory
invariants. Approved exceptions live in `tests/supply_chain/exceptions.yaml`.

Strict-mode evaluation (`release_gates.py evaluate --strict`) fails on any
gate-enforced FAILED/BLOCKED; advisory/proposed items report but never block.

## 32. Continuous delivery procedures

`cd.yml` is a controlled release pipeline, **not** a deployment pipeline:

- Triggers: `vX.Y.Z[-rc.N]` tags or `workflow_dispatch` (staging only).
- `preflight-quality-gates` requires successful `code-quality.yml`,
  `ci.yml`, `security-scan.yml`, `dependency-check.yml` runs **on the exact
  release SHA** via the Checks API — missing evidence → BLOCKED.
- Produces: CycloneDX SBOM, sha256 manifest of every artifact, image IDs +
  Trivy scans for all 6 Dockerfiles, `RELEASE_NOTES.md` (requires a
  `## vX.Y.Z` CHANGELOG section), tarball + `.sha256`, `ROLLBACK.md`,
  `PUBLICATION_PLAN.md`, approval record on a GitHub `environment:`.
- **Never does**: `docker push`, `gh release create`, `kubectl apply`,
  `helm`, or any production deploy — verified by contract tests scanning
  executed `run:` blocks.
- Environments: dev / test / staging / production-reference (config
  validation only). Production deploy and package/image publication are
  manual, human-gated steps documented in
  [release-operations.md](release-operations.md).
- Phase 7 milestone ≠ production release — stated in the workflow,
  manifest (`"production_release": false`) and docs.

## 33. Final integration acceptance testing

Phase 8 belongs to Claude Code (`integration/` only). Acceptance path:

1. Claude Code populates `integration/contracts/{service_registry,
   compatibility_matrix}.yaml` (D-CONTRACT-7) and wires boundary adapters
   for D-CONTRACT-1/2/3/4/5/6.
2. Module owners clear their defects (see
   [remediation-backlog.md](remediation-backlog.md) — P1s first).
3. Run `python -m tests.integration.build_report` for the INT-01..10
   component-live matrix, then INT-P8-01..05 with real service env vars.
4. Run ACC-01..18: `SENTINEL_E2E_URL=<assembled system> python -m pytest
   tests/end_to_end -q` — every workflow fails loudly until real; a skip
   is honest, a pass is never fabricated.
5. Live browser validation: `cd frontend && node tests/e2e/run.mjs
   --mode=live` against the integrated system.
6. Re-run all gates; only then may release quality gates evaluate the
   Phase-8 system gates (G-E2E-ACCEPTANCE, G-INTEGRATED-CONTRACTS).

## 34. Known environment limitations

- **Python version drift**: `AGENTS.md` targets 3.12; verified interpreter
  is 3.11.9 and `pyproject.toml` ruff target is `py311`. Open conflict —
  needs an ADR, not a silent change.
- **No root requirements.txt**: it is an untracked 0-byte stray; install
  per-service manifests (§3 of development-workflow).
- **Whole-tree pytest collection**: `pytest tests` from root fails on
  conftest shadowing — run per-directory.
- **Intentional failures**: R-09 drift gate + strict-xfail defect pins mean
  the full suite is not expected to be 100% green until owners remediate.
- **No Docker daemon / GPU / pdflatex** on the Phase 7 machine: container
  builds, GPU benchmarks and LaTeX compilation are `prepared`/`not_run`,
  recorded honestly in reports.
- **Dependabot execution unverified**: config is statically validated;
  actual PR creation confirms only after merge (Dependabot insights).
- **CodeQL plan-gated**: job self-skips when GHAS unavailable.
- **Provisional thresholds**: coverage targets and performance baselines
  await human approval/hardware validation.
- **Frontend browser tests are mock-based** until Phase 8; live mode is
  gated on `SENTINEL_E2E_URL`-class configuration.
- **`Makefile` is a 0-byte stub** (untracked) — no make targets exist;
  use the commands in these docs.
