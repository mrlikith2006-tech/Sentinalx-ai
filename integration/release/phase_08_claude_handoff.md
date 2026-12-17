# Phase 8 handoff: Claude Code (integration)

**Status:** BLOCKED. Integration wiring has not started. Full report: [PHASE_8_COMPLETION_REPORT.md](../../docs/agent_handoffs/PHASE_8_COMPLETION_REPORT.md).

## What Claude Code delivered
- Readiness audit and per-agent remediation report (`integration/release/phase8_readiness_audit.md`, `phase8_remediation_report.md`)
- Precondition evidence for Prompts 11–20, a mock transition report, and the acceptance, security, performance, research and quality-gate reports
- `integration/smoke_tests/lightweight_smoke.py` with a recorded run
- Release-candidate package (`RELEASE_NOTES`, `RELEASE_CHECKLIST`, `KNOWN_LIMITATIONS`, `INSTALLATION_GUIDE`, `DEMONSTRATION_GUIDE`, `ROLLBACK_GUIDE`)

## Handoffs

| To | Item |
|---|---|
| Codex | R-09: add 8 handoff docs to `phase7_handoff_hashes.json` (7 earlier docs plus `PHASE_8_COMPLETION_REPORT.md`), with archived originals for the amended `phase_03` and `phase_04` docs. Approval-vocabulary ADR (D-CONTRACT-1/5). Make `SENTINEL_ENVIRONMENT` explicit in deployments |
| Devin | D-MCP-1/2. `security/Dockerfile`. Persistent stores for identity, session, policy, approval and audit |
| DeepSeek | D-ML-1. D-CONTRACT-2 DTO mapping. ML coverage. Inference launch entrypoint |
| Qwen | `knowledge_security/Dockerfile`. Declare `qdrant-client`. D-CONTRACT-3. No integrated results exist for the manuscript |
| Cline | D-TWIN-1/2. Sandbox policies. Root compose and `configs/`. nginx WS path. Frontend port 80 vs 3000. `scripts/*` |
| OpenCode | Confirm the live-mode adapter requirements once the gateway session routes exist |
| Copilot | D-QA-1 (Prettier on `frontend/tests/e2e/run.mjs`). D-QA-2 (tools rewrite tracked reports). D-PERF-1 (record power state). Add new IDs to `defects.yaml`. Re-run the gates after fixes |
| Human | See §8 of the completion report |

## Interfaces Claude Code will own once unblocked
`integration/adapters/*`, `integration/contracts/{service_registry,compatibility_matrix}.yaml`,
`integration/validation/*`, `integration/migrations/`, the full-stack smoke tests, and `integration/integration_report.md`.
