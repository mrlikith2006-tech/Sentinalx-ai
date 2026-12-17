# Phase 8 Prompts 11–20: precondition and regression evidence

**Agent:** Claude Code (integration only)
**Date:** 2026-12-17 (UTC)
**Branch:** `feature/quality-assurance` @ `6901de5` (after the merge of `codex/phase1-qa-remediation`)
**Decision:** **Implementation of Prompts 11–20 is deferred.** The Phase 8 gate from
[phase8_readiness_audit.md](phase8_readiness_audit.md) is still blocked, and Prompts 2–10, which these prompts build on,
have not been carried out. In this session I only ran the existing tests that each prompt asks to be executed and
checked each prompt's environmental preconditions. No adapters, wiring, configurations or containers were created or
changed.

## 1. Gate status at the time of this report

| Blocker | State |
|---|---|
| D-DEP-1 starlette | **Resolved** by merge `6901de5`. pip-audit on `backend/requirements.lock` finds no known vulnerabilities. In an isolated venv built from that lockfile (fastapi 0.133.0, starlette 1.3.1): backend tests 112 passed, 1 skipped; `backend.contracts.v1.validate --candidate` validated |
| R-09 / G-API-CONTRACT | **Still failing.** The reviewed handoff-hash list in `backend/verification/phase7_handoff_hashes.json` has no entries for `PHASE_3_COMPLETION_REPORT.md`, `PHASE_3_REMEDIATION_REPORT.md`, `PHASE_4_COMPLETION_REPORT.md`, `PHASE_7_*`, `PHASE_8_INTEGRATION_READINESS.md`, and the amended `phase_03_deepseek.md` and `phase_04_qwen.md`. That list is Codex's to update |
| HIGH/P1 owner defects | D-TWIN-1/2, D-ML-1, D-CONTRACT-1/4 still open |
| Release baseline | No `main` branch, no remote |
| Container runtime | `docker` not installed on this host |

Note: the global interpreter (`python` 3.11.9) still has fastapi 0.128.8 and starlette 0.52.1. pip could not write to
its site-packages. Unless noted otherwise, the results below come from that interpreter.

## 2. Existing regression suites, run in this session

| Prompt | Suites executed | Result |
|---|---|---|
| 11 Risk and orchestration | `backend/tests/test_risk_engine.py`, `test_orchestrator.py` | 39 passed |
| | `ml_engine/tests/test_multi_agent.py`, `test_graph_intelligence.py`, `test_inference_service.py` | 84 passed |
| | `tests/integration/test_intelligence_boundaries.py` | 10 passed |
| 12 Adaptive learning and XAI | `ml_engine/tests/test_adaptive_learning.py`, `test_explainable_ai.py`, `test_federated_learning.py` | 72 passed |
| 13 RAG and vector DB | 7 `knowledge_security/tests` files (rag_gateway, retrieval_validator, vector_store, access_manager, source_trust, citation_verifier, document_integrity) | 176 passed |
| | `tests/integration/test_knowledge_rag_gateway_qa.py`, `test_knowledge_boundaries.py` | 29 passed |
| 14 Privacy and multimodal | 8 `knowledge_security/tests` files (pii, redactor, privacy_engine, retention, text, image, document_scanner, classification) | 133 passed |
| | `tests/privacy/`, `tests/integration/test_multimodal_pipeline_qa.py` | 92 passed |
| 15 Digital twin | `digital_twin/tests`, `tests/integration/test_twin_api_qa.py`, `test_twin_research_boundaries.py` | 169 passed, 1 skipped, 1 xfailed |
| 16 Events | `backend/tests/test_events.py` | 7 passed |
| 17–20 Frontend, infra, boundaries | `tests/integration/test_frontend_infra_boundaries.py`, `test_phase8_boundaries.py`, `test_mock_boundaries.py`, `tests/infrastructure/` | 181 passed, 9 skipped |
| 17 Frontend unit | `frontend: npm test` | 147 passed, 0 failed |
| All: acceptance | `tests/end_to_end/` | 2 passed, **22 skipped**: "no integrated system configured (set SENTINEL_E2E_URL …)" |

These are **component-level results**. None of them shows that the components work together. Every acceptance and
browser test against an assembled system (ACC-01..18 and the full-system browser suite) skipped.

## 3. Precondition findings by prompt

| Prompt | Can start once the gate passes? | Specific blockers and observations |
|---|---|---|
| 11 Risk aggregation | Partly | Behavioral signals: D-ML-1 (empty `behavioral_analysis`). The adapter must report these signals as *unavailable*, never benign. Approval vocabulary ADR needed (D-CONTRACT-1/5) before the authorization/risk separation can be wired |
| 12 Adaptive and XAI | Partly | Suites green. Model promotion has to go through the existing human-approval path, which uses an in-memory store (`InMemoryApprovalStore`). Federated learning stays **OPTIONAL** |
| 13 RAG and vector DB | Partly | `knowledge_security/vector_store/qdrant_client.py` defines both `QdrantVectorStore` and `LocalVectorStore`, but **no requirements file lists `qdrant-client`**, and no Qdrant server is running here. Correction to the readiness audit §5: a Qdrant adapter does exist. It was untracked when the audit was written. D-CONTRACT-3 envelope mapping is still missing |
| 14 Privacy and multimodal | Partly | Suites green. Frontend display of privacy results needs the gateway contract readers that OpenCode lists as still missing |
| 15 Digital twin | **Blocked** | D-TWIN-1/2 (pause/cancel crash mid-run) block the pause/resume/cancel wiring. D-CONTRACT-4 state vocabulary. `digital_twin/sandbox/isolation_policy.yaml` and `resource_limits.yaml` are 0 bytes |
| 16 Events and WebSocket | **Blocked (config)** | The backend serves `/api/v1/events/ws` (`backend/rest_api.py:120`, `contracts/rest.py:89`), but `infrastructure/nginx/nginx.conf:129` upgrades only `/api/v1/ws`. No Redis is running here |
| 17 Frontend ↔ backend | Blocked | Needs an assembled system and live mode. There is no browser session ↔ gateway credential adapter yet (see `frontend/CLAUDE_INTEGRATION_HANDOFF.md`) |
| 18 Authentication | Blocked | Same-origin session, login, logout and organization routes are not supplied. No local identity provider. The mock-auth flags must stay off in integrated builds |
| 19 Docker / full stack | **Blocked (environment)** | No Docker. `security/Dockerfile` and `knowledge_security/Dockerfile` are 0 bytes, and so is the root `docker-compose.yml`. Port mismatch: the frontend image `EXPOSE 3000` (`frontend/Dockerfile:47`) while compose maps `127.0.0.1:3000:80` (`docker-compose.dev.yml:107`) and nginx upstream is `frontend:80` (`nginx.conf:68`) |
| 20 Proxy and observability | Blocked | Depends on 19. Grafana and MLflow mounts are deliberately not published, and stay off until separately reviewed |

## 4. What is needed before Prompts 11–20 can start

1. **Codex:** extend the reviewed handoff-hash list so that `G-API-CONTRACT` passes, and record the approval-vocabulary ADR.
2. **Cline:** fix D-TWIN-1/2. Fill in the sandbox policies and root compose. Fix the nginx WS location and the frontend port mismatch.
3. **DeepSeek:** implement D-ML-1 or descope it by ADR.
4. **Devin / Qwen:** supply the two Dockerfiles. **Qwen:** declare `qdrant-client` if `QdrantVectorStore` is meant to be used.
5. **Human:** create the release (`main`) branch. Provide a Docker host with Python 3.12.

After that, Prompts 2–10 come first, then 11–20 in order.
