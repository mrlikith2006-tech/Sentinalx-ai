# SentinelAI X — Phase 7 implementation roadmap

Ordered work packages for the verification/CI/CD workstream. Each package
lists deliverables, verification, and dependencies on other owners. Status
is updated as work lands on `feature/quality-assurance`.

## WP-0 — Repository assessment (DONE)

- Read AGENTS.md, all six phase completion reports, handoff matrices,
  contract index, per-service requirements and test trees.
- Measured local collectability: backend 108, security 173,
  knowledge_security 321, ml_engine ~350, digital_twin 138 tests;
  frontend 48 node tests + 4 Playwright suites.
- Confirmed: no git remote (CI cannot run until pushed), no Docker daemon,
  Python 3.12 available via `py -3.12`, Node 24.16.0 present.

## WP-1 — QA documentation (DONE with this commit)

- `docs/developer/README.md`, `qa-architecture.md`,
  `testing-strategy.md`, `dependency-assessment.md`, this roadmap.

## WP-2 — Cross-project acceptance suite `tests/` (DONE with this commit)

- `conftest.py`, `test_contract_freeze.py`, `test_repository_config.py`,
  `test_test_infrastructure.py`, `README.md`.
- Verified locally on Python 3.11 (CI authoritative on 3.12).

## WP-3 — GitHub automation surface (DONE with this commit)

- `.github/workflows/`: `ci.yml` aggregator + `backend-tests.yml`,
  `frontend-tests.yml`, `security-scan.yml`, `code-quality.yml`,
  `dependency-check.yml`, `cd.yml`.
- `.github/dependabot.yml`, `CODEOWNERS`, `copilot-instructions.md`,
  `PULL_REQUEST_TEMPLATE.md`, `ISSUE_TEMPLATE/`.
- Static validation only until a remote exists; first real run happens on
  push. CodeQL job self-skips if GHAS unavailable.

## WP-4 — First CI evidence run (PENDING remote)

- Push `feature/quality-assurance`, open PR, capture first green/red run.
- Expect initial failures reflecting *real* state: ml_engine 4 known
  failures + coverage <85%, Phase 2 security defects once exercised,
  Phase 5 docker checks now runnable.
- Triage failures to owners; do not patch owner code.

## WP-5 — Baseline and ratchet (NEXT)

- Record per-service coverage/type/lint baselines as artifacts.
- Convert advisory checks to required only after a green baseline exists.
- Add branch-protection recommendation doc (required checks list) for the
  human repo admin — Copilot cannot set branch protection via files alone.

## WP-6 — Release readiness (FINAL)

- `cd.yml` verified end-to-end on a tag in a non-production environment.
- Evidence pack assembled: contract validation, coverage, scan reports,
  reproducibility hashes, frontend browser results.
- Release gate review with human approver; no production deploy without
  explicit approval.

## Dependencies on other owners

| Need | Owner | Unblocks |
|---|---|---|
| Push remote / GitHub repo | Human admin | WP-4 entirely |
| Python 3.12 compatibility fixes | All Python owners | QA-1 |
| ml_engine coverage + 4 failing tests | DeepSeek | QA-1, release gate |
| Phase 2 defect fixes | Devin | Security release gate |
| Owner Dockerfiles (security, knowledge_security, frontend stub status) | Owners | Full compose-up job |
| Phase 8 assembled smoke suite | Claude Code | Integration gate (post-Phase-7) |
| Branch protection / GHAS decision | Human admin | Required-check enforcement, CodeQL |

## Explicit non-goals (per AGENTS.md and phase mandate)

- No product features, no contract changes, no Phase 8 integration.
- No production deployment, no real secrets, no external security testing.
- No weakening of checks to force green.
