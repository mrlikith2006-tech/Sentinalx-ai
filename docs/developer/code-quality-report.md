# Code Quality Report

Generated 2026-12-13 08:59 UTC by `tests/quality/run_quality.py`. Static analysis evidence only — not a certification.

## Tool outcomes

| Check | Result |
|---|---|
| ruff check (lint) | **459 violations** (exit 1) |
| ruff format --check | **389 files** would be reformatted (exit 1) |
| mypy backend+security | 75 errors in 19 files |
| mypy ml_engine+knowledge_security+digital_twin | 502 errors in 96 files |
| mypy tests | 681 errors in 128 files |
| frontend typecheck | PASS |
| frontend lint | PASS |
| frontend format:check | PASS |
| frontend build | PASS |

## Ruff violations by rule

| Rule | Count |
|---|---|
| UP042 | 91 |
| ISC004 | 88 |
| BLE001 | 51 |
| PERF401 | 41 |
| I001 | 15 |
| RUF005 | 13 |
| B905 | 12 |
| S110 | 12 |
| C420 | 11 |
| S311 | 10 |
| S101 | 9 |
| B007 | 8 |
| F841 | 8 |
| RUF059 | 8 |
| S607 | 7 |
| E702 | 6 |
| SIM105 | 5 |
| C408 | 5 |
| B904 | 5 |
| F401 | 5 |
| E731 | 5 |
| FURB167 | 4 |
| S105 | 4 |
| RUF001 | 4 |
| SIM115 | 3 |
| SIM108 | 3 |
| SIM118 | 2 |
| S314 | 2 |
| E741 | 2 |
| SIM103 | 2 |
| RUF012 | 2 |
| S112 | 2 |
| RUF021 | 2 |
| W293 | 1 |
| UP017 | 1 |
| FURB171 | 1 |
| SIM102 | 1 |
| PERF402 | 1 |
| F811 | 1 |
| PERF102 | 1 |
| C416 | 1 |
| PIE810 | 1 |
| S603 | 1 |
| E402 | 1 |
| W291 | 1 |

## Ruff violations by owner

| Owner | Count |
|---|---|
| Copilot (shared/root) | 459 |

## Classification

- Lint violations in files **unchanged by this branch** (existing issues): **415**
- Lint violations in files **added/modified on this branch** (newly introduced): **0**
- Lint violations in **uncommitted working-tree files** (other agents' WIP, not this branch): **44**

## Mypy detail (top files per area)

### backend+security — 75 errors
- `security\zero_trust\policy_engine.py`: 14
- `security\tests\test_trust_score.py`: 12
- `backend\rest_api.py`: 11
- `security\identity\agent_registry.py`: 7
- `security\identity\authentication.py`: 6
- `security\tests\test_session_manager.py`: 4
- `security\mcp_gateway\tool_registry.py`: 3
- `backend\tests\test_providers.py`: 3

### ml_engine+knowledge_security+digital_twin — 502 errors
- `ml_engine\tests\test_splitting.py`: 40
- `ml_engine\adaptive_learning\experiment.py`: 22
- `ml_engine\tests\test_explainable_ai.py`: 18
- `ml_engine\tests\test_multi_agent.py`: 16
- `ml_engine\tests\test_adaptive_learning.py`: 16
- `ml_engine\inference\inference_service.py`: 16
- `ml_engine\explainable_ai\experiment.py`: 15
- `security\zero_trust\policy_engine.py`: 14

### tests — 681 errors
- `tests\authorization\test_approvals.py`: 34
- `tests\unit\test_backend_gateway_invariants.py`: 25
- `backend\rest_api.py`: 23
- `ml_engine\adaptive_learning\experiment.py`: 22
- `tests\authorization\test_mcp_approval_regression.py`: 22
- `tests\unit\test_ml_behavioral_qa.py`: 19
- `ml_engine\tests\test_explainable_ai.py`: 18
- `ml_engine\tests\test_multi_agent.py`: 16

## General quality review (12 areas)

| Area | Status | Evidence |
|---|---|---|
| 1. Naming conventions | OK | snake_case/PEP8 enforced via ruff; PEP8-naming rules not enabled (recommendation) |
| 2. Directory organization | OK | per-owner service dirs + tests/<area> layout consistent |
| 3. Duplicate code | partial | no automated detector run (vulture/jscpd unavailable); PII recognizer patterns recur across privacy tests |
| 4. Error handling consistency | findings | 51 BLE001 blind-except + 12 S110 try-except-pass, mostly DeepSeek/Qwen areas; documented-degradation pattern used but not uniform |
| 5. Configuration consistency | findings | root configs were 0-byte stubs (now populated); per-service requirements files vary; digital_twin has scoped ruff.toml |
| 6. Documentation completeness | partial | owner README/docs vary; QA evidence docs maintained under docs/developer/ |
| 7. Testability | OK | pytest markers, fixtures and contract harnesses in place; mypy tests-area errors are typing debt |
| 8. Dependency management | findings | pinned requirements + dependabot present; deptry unused-dep audit not automated |
| 9. Code maintainability | findings | PERF401/SIM/C4 counts concentrated in ml_engine + knowledge_security |
| 10. Resource cleanup | OK | context-manager usage enforced partially (3 SIM115 open-without-with findings) |
| 11. Logging consistency | partial | structured logging convention documented in AGENTS.md; no automated check configured |
| 12. API schema consistency | OK | contract framework (tests/api_contract) + frozen v1 manifest gate |

## Unsupported / not run

- **Unused dependency detection**: `deptry` not installed; requirements↔import audit not automated. Manual review needed.
- **Unreachable code**: `vulture` not installed; ruff has no unreachable-code rule. Partial coverage via F841/ISC only.
- **Pyright**: not installed; mypy used as the type checker.
- **pip-audit / bandit CLI**: not installed; ruff `S` rules cover the bandit subset in-tree.
- **Production build**: run and passed (`next build`, Next.js 16.5.0, 68 routes).

## Blocking vs non-blocking

- **Blocking**: `ruff check` violations in *application* code owned by each agent must trend to zero; `code-quality.yml` runs `ruff check .` and will fail until owners remediate. Mypy errors are reported per-area for owner ratcheting, not yet a hard gate.
- **Non-blocking recommendations**: adopt `ruff format` incrementally per owner (389 files unformatted is a formatting backlog, not a defect per se); add react-hooks/next ESLint plugins (see frontend-qa-evidence.md); per-package mypy tightening.
- **Approved exceptions**: documented per-file-ignores in pyproject.toml (tests assert/random/subprocess fixtures, Alembic autogen migrations); digital_twin/ruff.toml scoped relaxations.
