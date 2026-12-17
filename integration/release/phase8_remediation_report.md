# Phase 8 remediation report: blockers routed to their owners

**From:** Claude Code (integration)
**Date:** 2026-12-17
**Basis:** [phase8_readiness_audit.md](phase8_readiness_audit.md). Every item here was reproduced in this session.
**Phase 8 status:** gate **BLOCKED**. No integration code, branch or merge has been made.

Claude Code does not fix other agents' code (AGENTS.md). Each item names who owns it, how to reproduce it, and what
"done" looks like.

## A. Human / repository maintainer (decisions only you can make)

1. **Commit or decide on Phase 4.** `knowledge_security/` (109 files) has never been committed on any branch.
   Reproduce: `git log --all -- knowledge_security` (empty).
2. **Resolve the uncommitted work** on `feature/quality-assurance`: 13 `ml_engine/` files and 2 handoff docs
   (`phase_03_deepseek.md`, `phase_04_qwen.md`). The owners should commit or discard them. Claude Code will not touch them.
3. **Approve the merge of `codex/phase1-qa-remediation` @ `f7a5f9b`** (it merges without conflicts; I checked with
   `git merge-tree`). Do this **after** item 2: if the phase_03/04 doc edits land afterwards, the freeze drift comes back.
4. **Create a `main` (release) branch** and decide whether a remote exists. Prompt 2 assumes both.
5. **Provide a Docker-capable host and Python 3.12** for Phase 8 execution. This host has no `docker` and runs Python 3.11.9.

## B. Codex (core backend / contracts)

- **R-09 / G-API-CONTRACT.** Reproduce: `python -m pytest tests/api_contract/test_contract_freeze.py`
  → `test_release_contract_manifest` fails. After the merge, re-run it. If items A.1 and A.2 changed any covered docs,
  re-freeze. Done: 2/2 pass on the merged branch.
- **D-DEP-1.** Reproduce: `pip-audit -r backend/requirements.lock --require-hashes` shows 5 starlette 0.52.1 advisories.
  Done: 0 findings on the merged branch.
- **D-CONTRACT-1 / D-CONTRACT-5.** Record an ADR that picks the canonical approval literal and the mapping for
  `unavailable`. Claude Code will implement that mapping in the adapter, with every unmapped value treated as deny.
- **D-TEST-1 (new, low).** `test_v1_contract_validation_candidate` failed on one cold run out of 4 and passed in the
  other 3. Please check whether a timeout or first-import effect makes this gate intermittent.

## C. Devin (Zero Trust)

- **D-MCP-1, D-MCP-2.** These are strict xfails in `tests/authorization/test_mcp_approval_regression.py` (I confirmed both
  XFAIL). Done: both XPASS, with the xfail markers removed in coordination with Copilot.
- **D-INFRA-1.** `security/Dockerfile` is 0 bytes.
- Align producers with the D-CONTRACT-5 ADR once Codex records it.

## D. DeepSeek V4 Flash (ML)

- **D-ML-1.** `ml_engine/behavioral_analysis/{agent_profiler,behavioral_fingerprint,deviation_detector}.py` are 0 bytes.
  Either implement them or descope them by ADR. If they stay unimplemented, the ML adapter will report behavioral signals
  as *unavailable*, never as benign.
- **D-CONTRACT-2.** Publish the DTO ↔ frozen `AnalysisRequest` mapping.
- **G-COV-ML** is 75.6% against a proposed 85%. This is advisory until a human approves the targets.
- Commit or discard the uncommitted `ml_engine/` edits (item A.2).

## E. Qwen (knowledge security)

- **D-GIT-1.** Commit `knowledge_security/`, including `requirements-documents-test.txt`, which carries part of the
  D-DEP-3 fix.
- **D-INFRA-1.** `knowledge_security/Dockerfile` is 0 bytes.
- **D-CONTRACT-3.** Document the mapping from your envelopes to the frozen wire contracts.

## F. Cline (twin and infrastructure)

- **D-TWIN-1 / D-TWIN-2.** Reproduce: `python -m pytest tests/unit/test_twin_simulation_engine_qa.py -rx` (both XFAIL).
- **D-CONTRACT-4.** Agree the SimulationState mapping table with Codex.
- Fill in the 0-byte `digital_twin/sandbox/isolation_policy.yaml`, `resource_limits.yaml` and the root
  `docker-compose.yml`/`configs/*.yaml` (or remove them from the tree).
- Proxy mismatches reported by OpenCode: the frontend container listens on port 3000 but compose and nginx target port 80;
  the nginx WS location is `/api/v1/ws` while the canonical path is `/api/v1/events/ws`.
- Pin policy: `digital_twin/requirements.txt` uses fastapi 0.162.7 + starlette 1.3.1, while the backend (after the
  merge) uses 0.133.0 + 1.3.1. Confirm the services never share a Python environment, or align them.

## G. GitHub Copilot (verification)

- After items A–F, re-run `python -m tests.quality.release_gates evaluate --strict` and the full central suite, and
  update `defects.yaml` (new IDs D-GIT-1..3, D-ENV-1 and D-TEST-1 are proposed in the audit, §7).
- Note: `release_gates evaluate` rewrites `docs/developer/quality-gate-report.md` even when the run is only meant to
  check. Consider a `--no-write` mode for read-only audits.

## Re-entry criteria for Phase 8

1. A committed baseline that contains every phase, with a clean working tree.
2. `G-API-CONTRACT` PASSED and pip-audit clean on that baseline.
3. D-TWIN-1/2, D-ML-1 (fixed or descoped) and the approval-vocabulary ADR settled.
4. A Docker host is available.

When these hold, Claude Code will start Prompt 2 (consolidation on `feature/final-integration`).
