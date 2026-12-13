# SentinelAI X — Developer documentation

This directory holds cross-project engineering documentation maintained by
the verification/CI owner (GitHub Copilot, Phase 7). Service-internal docs
remain with their owning agents.

| Document | Contents |
|---|---|
| [QA architecture](qa-architecture.md) | Testing architecture, CI/CD pipeline design, release quality gates, acceptance criteria, risk register |
| [Testing strategy](testing-strategy.md) | Test taxonomy, fixture and synthetic-data policy, coverage targets, quarantine and flake policy |
| [Dependency assessment](dependency-assessment.md) | Tool availability, licensing, GitHub plan constraints, per-service dependency risks |
| [Implementation roadmap](implementation-roadmap.md) | Phased delivery plan for the verification and CI/CD workstream |
| [Backend QA evidence](backend-qa-evidence.md) | Phase 1 backend acceptance tests, measured coverage (96.2% core logic), untested-path register, owner observations |
| [Defect register](defect-register.md) | Centralized defect register (21 defects) generated from `tests/reports/defects.yaml` — severity, owner, repro, status, release impact |
| [Requirements traceability matrix](requirements-traceability-matrix.md) | 17 requirement areas mapped to SR-01..28, ACC-01..18 and explicit requirements with verification status |
| [Remediation backlog](remediation-backlog.md) | Prioritized defect backlog for Claude Code (Phase 8) and module owners |
| [Development workflow](development-workflow.md) | Repo workflow, environment prerequisites, Python/frontend/test-env setup, fixtures and mocks |
| [Testing guide](testing-guide.md) | Commands for every suite: unit, contract, integration, security, ML, twin, browser, a11y, performance, research, static analysis |
| [CI/CD and release](ci-cd-release.md) | Workflows, CI troubleshooting, dependency updates, defect reporting, PR review, release gates, CD, Phase-8 acceptance, limitations |
| [Phase 7 QA verification](phase7-qa-verification.md) | Comprehensive executed verification: ~4,300 tests, static analysis, security/dependency findings, gate status, Phase-8 readiness |

## Ownership boundary

Phase 7 owns `tests/`, `.github/` (workflows, issue templates, PR template,
dependabot, CODEOWNERS, copilot-instructions), and this directory. Shared
root-level files (`pytest.ini`, `pyproject.toml`, `requirements.txt`,
`docker-compose.yml`, `.pre-commit-config.yaml`) belong to their existing
owners; changes to them are coordinated, not made unilaterally.

## Ground rules for everyone

- Report only checks that actually ran, with commands, revisions, and
  environment. Never claim unrun or skipped checks as passed.
- A skipped prerequisite (missing database, daemon, credential, licensed
  dataset) is recorded as skipped/blocked evidence — never a pass.
- Tests use synthetic data and loopback fixtures only. No real credentials,
  customer prompts, or production endpoints in fixtures or CI.
- Do not weaken a gate to force a pass. File defects to the owning agent
  with a synthetic reproducer per `AGENTS.md`.
