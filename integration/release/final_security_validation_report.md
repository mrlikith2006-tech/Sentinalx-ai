# Final defensive security and privacy validation (Phase 8, Prompt 24)

**Agent:** Claude Code
**Date:** 2026-12-17 (UTC)
**Branch:** `feature/quality-assurance` (HEAD `102f20c` plus this commit's documents)
**Decision:** **Release readiness is BLOCKED.** None of the 18 mandatory invariants could be verified **against an
integrated platform**, because none exists. All of them pass at **component level**. Component evidence is necessary,
but it cannot stand in for integrated verification. No claim of absolute security, certification or compliance is made.

I wrote no exploit scripts or attack payloads and ran no external scans. Only the repository's existing defensive
suites and synthetic fixtures were used.

## 1. Mandatory invariants

Component evidence comes from this session's runs: `tests/security_regression` 73 passed, `tests/authorization` 315
passed + 2 xfailed, `tests/privacy` 81 passed, `tests/integration` 240 passed + 8 skipped + 1 xfailed, `security/tests`
173 passed, `knowledge_security/tests` 321 passed, `digital_twin/tests` 137 passed + 1 skipped, `ml_engine/tests` 350
passed, `backend/tests` 112 passed + 1 skipped.

| # | Invariant (Prompt 24) | Registry ID | Component | Integrated | Notes |
|---|---|---|---|---|---|
| 1 | Independent authorization | SR-02 | PASSED | **NOT_RUN** | The gateway's `authorize` port is `mock_unavailable`, so it fails closed with 503 |
| 2 | Default deny | SR-03 | PASSED | **NOT_RUN** | Smoke test: unauthenticated REST → 401, WS → 403, twin → 401 (lightweight profile, real processes) |
| 3 | Least privilege | SR-04 | PASSED | NOT_RUN | — |
| 4 | Organization isolation | SR-05 | PASSED | NOT_RUN | — |
| 5 | Expired sessions | SR-06 | PASSED | NOT_RUN | Session store is in-memory |
| 6 | Revoked permissions | SR-07 | PASSED | NOT_RUN | Not durable across restart (in-memory) |
| 7 | Pending approvals do not authorize | SR-08 | PASSED | NOT_RUN | — |
| 8 | No self-approval | SR-08 | PASSED | NOT_RUN | — |
| 9 | ML cannot override denial | SR-02, SR-23 | PASSED | NOT_RUN | `advisory_only` asserted in contracts |
| 10 | Source trust cannot override retrieval authorization | SR-12 | PASSED | NOT_RUN | — |
| 11 | Protected documents inaccessible | SR-12, SR-05 | PASSED | NOT_RUN | — |
| 12 | Sensitive data out of logs | SR-16, SR-17 | PASSED | NOT_RUN | The smoke-test logs were redacted and contained no credentials |
| 13 | Audit integrity verification | SR-18 | PASSED | NOT_RUN | Audit store is in-memory and **not durable** |
| 14 | Model promotion requires human review | SR-20 | PASSED | NOT_RUN | `InMemoryApprovalQueue` is not wired to Devin's approval service |
| 15 | Simulations isolated | SR-21 | PASSED | NOT_RUN | D-TWIN-3: the fictional flag is only checked after construction |
| 16 | Safe outcomes on mandatory service failure | SR-23 | PASSED | NOT_RUN | Code inspection: unconnected ports → 503 (`gateway_mocks.py`, `security_gateway.py:109-119`) |
| 17 | Development mocks isolated | SR-25, SR-26 | PASSED | NOT_RUN | **Observation:** `SENTINEL_ENVIRONMENT` defaults to `development` (`backend/config.py:12`), so an unset variable enables dev fallbacks. Recommend that Codex require it explicitly in deployments |
| 18 | Internal services not exposed | SR-27, SR-28 | PASSED (config tests) | **NOT_RUN** | Compose dev publishes the twin on `127.0.0.1` only (`docker-compose.dev.yml:89`). Never deployed |

Known component gaps that are still open: **D-MCP-1** (remote-$ref schema escapes validation) and **D-MCP-2**
(authorizer exception not contained). Both are pinned as strict xfails in `tests/authorization`. They weaken SR-09
fail-closed behaviour.

## 2. Static analysis, dependency and secret scans (re-run in this session)

| Check | Result |
|---|---|
| pip-audit, all 14 tracked Python manifests (lockfile with `--require-hashes`) | **0 known vulnerabilities in every manifest** (3 spot-checked with full output) |
| Frontend secret scan (`npm run scan:secrets`) | 262 files, **0 findings** |
| Repository secret scan (`python -m tests.secret_scanning.build_report`) | Working tree: 0 medium or high findings; 403 low-severity entropy heuristics (model and report JSON, freeze hashes) and 25 allowlisted synthetic findings (AWS documentation example key). **Git history: 64 revisions, 0 findings** |
| ruff (owner trees) | backend 17, security 30, ml_engine 238, knowledge_security 153, digital_twin 9 (advisory baselines, unchanged). `tests/` clean |
| mypy | Not re-run. The evaluator reports 75 / 502 / 701 errors (advisory) |
| Container image scan (Trivy) | **NOT_RUN**: no Docker. OS-package CVEs are unassessed |

Note: the first run of `tests/secret_scanning` failed `test_history_scan_coverage` (59 ≠ 64 revisions). The stored
history-scan result was older than this session's 5 new commits. After the re-scan the suite is **10/10 passed**. The
regenerated `docs/developer/secret-scan-report.md` belongs to Copilot. Its only change was the timestamp and the
revision count, so I restored it.

## 3. Status of earlier security findings

| ID | Status now | Evidence |
|---|---|---|
| D-DEP-1 starlette | **RESOLVED on this branch** (merge `6901de5`) | pip-audit clean. Backend 112 passed under starlette 1.3.1 (isolated venv) |
| D-DEP-2 skops | Resolved | pip-audit clean |
| D-DEP-3 pytest | Resolved. Fully committed since `95aa893` | pytest 9.0.3. pip-audit clean |
| D-MCP-1, D-MCP-2 | OPEN (Devin) | 2 strict xfails |
| R-09 | OPEN (Codex) | Contract governance, not a vulnerability |

## 4. Release decision

The mandatory invariants are **unverified at integrated level**, so release readiness stays **BLOCKED** under the
Prompt 24 rule.
