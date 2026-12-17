# Full-system acceptance report (Phase 8, Prompt 23)

**Agent:** Claude Code
**Date:** 2026-12-17 (UTC)
**Environment:** Windows 11, Python 3.11.9, Node 24.16.0, **no Docker, PostgreSQL, Redis or Qdrant**, no assembled
system (`SENTINEL_E2E_URL` unset).
**Result:** **0 of 18 mandatory acceptance workflows executed. All 18 are BLOCKED.** No mock results were substituted.

## 1. Executed

`python -m pytest tests/end_to_end -rs`: **2 passed, 22 skipped, 0 failed**.

- The 2 passed are registry self-checks (`test_acceptance_registry.py`). They are not acceptance workflows.
- The 22 skipped are 18 `test_acceptance_workflows.py` + 3 `test_browser_full_system.py` + 1 `test_full_system_smoke.py`.
  Every skip reason is "no integrated system configured (set SENTINEL_E2E_URL in an authorized environment …)".

I made no changes to the tests, so none were weakened. This count comes from a single execution and nothing is counted
twice.

## 2. Prompt-23 workflows → registry → status

Prompt 23 lists 23 workflows. Copilot's registry covers them in 18 IDs: several prompt items share one ACC entry.

| Prompt item(s) | ACC | Required services (from registry) | Status | Blocking cause | Defect owner |
|---|---|---|---|---|---|
| 1 Verified login and dashboard | ACC-01 | backend, identity/SSO, frontend, postgres | BLOCKED | No IdP or session routes (frontend handoff §Human sessions). No Postgres | Codex + Devin + OpenCode; infra Cline |
| 2–3 Agent registration and lifecycle | ACC-02 | backend, security/identity, zero_trust, audit, postgres | BLOCKED | No backend↔security adapter. Identity store is in-memory | Claude Code (adapter), Devin (persistence) |
| 4 Independent authorization | ACC-03 | backend, zero_trust, ml_engine, audit, postgres, redis | BLOCKED | `authorize` port is `mock_unavailable`. Approval vocabulary ADR missing (D-CONTRACT-1) | Codex/Devin, then Claude Code |
| 5 Safe denial | ACC-04 | backend, zero_trust, audit | BLOCKED | Same as above. The smoke test only showed 401 for an *unauthenticated* request | Same as above |
| 6 Human approval | ACC-05 | backend, human_approval, zero_trust, audit | BLOCKED | No adapter. `require_approval`/`approval_required` split (D-CONTRACT-5) | Devin/Codex |
| 7–8 ML assessment, risk aggregation | ACC-06 | ml_engine, risk_engine, audit, postgres | BLOCKED | No ML adapter. DTOs not aligned (D-CONTRACT-2). The inference app has no launch command | DeepSeek, Claude Code |
| 9 Behavioral assessment | ACC-07 | ml_engine/behavioral, identity/trust, audit | **BLOCKED (not implemented)** | `behavioral_analysis/*` are 0 bytes (D-ML-1). The registry note says to mark it BLOCKED, not passed | DeepSeek |
| 10–11 Graph assessment, XAI | ACC-08 | ml_engine/graph_intelligence, backend, frontend | BLOCKED | No assembled system | DeepSeek, Claude Code |
| 12 Mock MCP tool processing | ACC-09 | mcp_gateway, backend, audit | BLOCKED | No adapter. D-MCP-1/2 fail-closed gaps open | Devin, Claude Code |
| 13–14 Authorized RAG, document integrity | ACC-10 | rag_security, vector_store, backend, audit | BLOCKED | No RAG adapter. No Qdrant, and `qdrant-client` is undeclared | Qwen, Claude Code |
| 15 Synthetic redaction | ACC-11 | privacy, backend, audit | BLOCKED | No privacy adapter | Qwen, Claude Code |
| 16 Multimodal | ACC-12 | multimodal, privacy, backend | BLOCKED | Same as above | Qwen, Claude Code |
| 17 Digital twin simulation | ACC-13 | twin api/simulator, backend proxy, frontend | BLOCKED | D-TWIN-1/2 (cancel mid-run crashes). No proxy | Cline |
| 18 Research visualization | ACC-14 | ml_engine research, tracking, mlflow (optional), frontend | BLOCKED | No assembled system or MLflow | DeepSeek, OpenCode |
| 19 Real-time events | ACC-15 | event_manager, dashboard WS, frontend, redis (opt.) | BLOCKED | No authorized WS grant wired. nginx WS path mismatch | Claude Code, Cline |
| 20–21 Audit creation and integrity | ACC-16 | security/audit, backend, postgres | BLOCKED | Audit store is in-memory and not wired to the gateway | Devin, Claude Code |
| 22 Failure and recovery | ACC-17 | backend + injectable failure point | BLOCKED | No integrated dependencies to interrupt | Cline, Claude Code |
| 23 Report generation | ACC-18 | backend/reports, frontend, audit | BLOCKED | No assembled system | Codex, OpenCode |

Execution duration: none of these workflows was executed, so there are no durations. Expected behaviour for each
workflow is defined field by field in `tests/end_to_end/acceptance_registry.py`.

## 3. Related evidence that is **not** acceptance

- Component suites for every area pass (see `final_quality_gate_report.md`).
- The lightweight smoke run `integration/smoke_tests/results/20261217T150550Z` shows the backend, twin and frontend start,
  and that unauthenticated REST, WS and twin calls are refused. This is not ACC-01..18.

## 4. To unblock

Phase 8 gate (R-09), then Prompts 2–20 integration, a Docker host, D-ML-1, D-TWIN-1/2, D-MCP-1/2, and the vocabulary ADRs.
After that, set `SENTINEL_E2E_URL` to the assembled local system and run `python -m pytest tests/end_to_end -rs`.
