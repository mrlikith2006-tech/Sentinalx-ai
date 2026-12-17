# Mock-to-real transition report (Phase 8, Prompt 21)

**Agent:** Claude Code (integration only)
**Date:** 2026-12-17 (UTC)
**Branch:** `feature/quality-assurance` @ `055409d`
**Outcome:** **No mock was replaced.** Replacing a mock requires an existing implementation that has been verified in the
assembled system. No assembled system exists yet: the Phase 8 gate is blocked, there is no Docker or Postgres, and no
boundary adapters have been written. Every mock below is therefore still in place and has been classified.
**SentinelAI X is not fully integrated. Several mandatory services exist only as mocks or are unconnected.**

Correction to [phase8_readiness_audit.md](phase8_readiness_audit.md) §6: in that section I listed `InMemoryCaseStore`,
`MockTaskAdapter` and `InMemoryEventSink` under `backend/core`. They are in `ml_engine`. The table below gives the
correct locations.

Classes: **TEST_ONLY**, **SYNTHETIC_DEMONSTRATION**, **OPTIONAL_FEATURE**, **BLOCKING_IMPLEMENTATION**, **REMOVED**
(none removed).

## 1. Safety properties checked in code

| Property | Evidence | Result |
|---|---|---|
| Unconnected gateway services fail closed instead of returning fake success | `backend/core/gateway_mocks.py`: every port except `publish` is `mock_unavailable`, which raises `ConnectionError`. `security_gateway.py:109-110` maps it to HTTP 503 `dependency_unavailable`, and `:119` maps an audit failure to 503 `audit_unavailable` | ✔ Fails closed |
| Risk access is denied when no verifier is wired | `backend/risk_api.py:20-22` `mock_access` raises 503 `dependency_unavailable` | ✔ |
| Missing risk signals are not treated as benign | `mock_collect` returns an empty `Signals()`. `risk_engine.py:78,118-119` marks each absent observation `missing` and the score can be `None` | ✔ by code inspection. The gateway path was not exercised end to end |
| The local LLM mock is not registered in production | `backend/main.py:80-81` registers `LocalMockProvider` only when `environment in ("testing","development")` | ✔ |
| In-memory stores are not used in production | `main.py:87,93,106`: with `environment == "production"` and no database, events, risk engine and orchestrator are **left unset** instead of falling back to in-memory stores | ✔ |
| Frontend mock auth cannot reach protected resources | `frontend/src/components/auth/README.md:15`: needs both `NODE_ENV=development` and `NEXT_PUBLIC_ENABLE_MOCK_AUTH=true`, gives no permissions, and protected hooks reject mock sessions. `frontend/Dockerfile:33-34` forces both mock flags to `false` | ✔ by inspection. The browser test that proves it runs only in mock mode |
| Frontend API mocks are labelled | `frontend/src/services/development-mock-api.ts:23` is gated on `NEXT_PUBLIC_ENABLE_API_MOCKS==="true"`. Responses are labelled `development-mock` (`CONTRACT_STATUS_FOR_CLAUDE.md:71`) | ✔ |

**Open risk:** `backend/config.py:12` defaults `environment` to `"development"`. A deployment that leaves
`SENTINEL_ENVIRONMENT` unset (`backend/config.py:39-40`) gets the development fallbacks: the local mock LLM provider and in-memory
stores. Codex owns this. Integrated configuration validation (Prompt 5) must reject that state.

## 2. Mock inventory

Column meanings: **Replacement** is the real implementation that is meant to take over, **Avail.** is whether that
replacement exists in code, and **Status** is the integration status today.

### Backend (Codex)

| Mock | Location | Purpose | Replacement | Avail. | Status | Config / remaining dependency | Production impact | Class |
|---|---|---|---|---|---|---|---|---|
| `mock_services()` / `mock_unavailable` (identify, security, privacy, rag, risk, authorize, request_approval, process, validate_output) | `backend/core/gateway_mocks.py:9-25` | Placeholders for services that are not connected yet. They fail closed | Adapters to security/ (Devin), knowledge_security/ (Qwen) and ml_engine/ (DeepSeek) through `integration/adapters/*` | Producer code exists. **The adapters are 0-byte files** | Not integrated | Prompts 7–14 | Every protected request returns 503 | **BLOCKING_IMPLEMENTATION** |
| `mock_publish` | same, `:13` | Writes events to the local log as metadata only | `EventManager` (`Postgres`/`RedisTransport`) | Yes (`main.py:86-90`) | Wired when a DB or Redis is configured | `database_url`, `redis_url` | None if configured | TEST_ONLY / dev fallback |
| `mock_access`, `mock_collect` | `backend/risk_api.py:20-26` | Default risk verifier (denies) and signal collector (empty) | Security verifier and ML/knowledge collectors | Producers exist. No adapter | Not integrated | Prompts 7, 11 | Risk API returns 503. No signals | **BLOCKING_IMPLEMENTATION** |
| `LocalMockProvider` | `backend/llm_providers/local_provider.py:13` | Deterministic LLM for dev/test | A real LLM provider adapter | **None in repo** | Dev/test only | Provider choice not made | No LLM processing in production | **BLOCKING_IMPLEMENTATION** (if production LLM processing is in scope) |
| `MockRiskHistory` | `backend/core/risk_engine.py:162` | Risk history without a DB | `PostgresRiskHistory` | Yes | Selected automatically when a DB is configured. Not run against Postgres this session | `database_url` | None if a DB is configured | TEST_ONLY / dev fallback |
| `MockWorkflowStore` | `backend/core/workflow_store.py:36` | Workflow store without a DB | `PostgresWorkflowStore` | Yes | Same as above | `database_url` | Same as above | TEST_ONLY / dev fallback |
| `MockUnavailableAgent` | `backend/core/orchestrator.py:29` | Stands in for an agent that is not available | Runtime agents in ml_engine | Partial | Not integrated | Prompt 11 | Reports the agent as unavailable | BLOCKING_IMPLEMENTATION |
| `MemoryDeliveryStore`, `MemoryTransport` | `backend/database/event_delivery.py`, `core/event_transport.py` | Events without Postgres or Redis | `PostgresDeliveryStore`, `RedisTransport` | Yes | Same as above | DB, Redis | Not used in production without a DB | TEST_ONLY / dev fallback |

### Security / Zero Trust (Devin)

| Mock | Location | Replacement | Avail. | Status | Production impact | Class |
|---|---|---|---|---|---|---|
| `InMemoryIdentityStore`, `InMemorySessionStore`, `InMemoryTrustStore`, `InMemoryServiceCatalog` | `security/identity/{agent_registry:210, session_manager:96, trust_score:196, authentication:384}` | Persistent stores | **None in repo** | Unintegrated | Identities and sessions are lost on restart. Revocations are not durable | **BLOCKING_IMPLEMENTATION** |
| `StaticJwksProvider` | `security/identity/authentication.py:155` | Remote JWKS from a real IdP | **None in repo** | Labelled "tests and the synthetic dev issuer" | No external IdP | **BLOCKING_IMPLEMENTATION** (IdP) / TEST_ONLY |
| `InMemoryPermissionStore`, `InMemoryPolicyStore` | `security/zero_trust/{access_control:225, policy_engine:169}` | Persistent policy store | None | Unintegrated | Policies are not durable | **BLOCKING_IMPLEMENTATION** |
| `InMemoryApprovalStore` | `security/human_approval/approval_engine.py:135` | Persistent approval store | None | Unintegrated | Pending approvals are lost on restart. Single-use consumption only holds within one process | **BLOCKING_IMPLEMENTATION** |
| `InMemoryAuditStore`, `NullAuditIntegritySink` | `security/audit/audit_logger.py:114,146` | Append-only persistent audit | None | Unintegrated | **The audit trail is not durable** | **BLOCKING_IMPLEMENTATION** |
| `MockToolExecutor` | `security/mcp_gateway/gateway.py:135` | Approved real tool executors | None. Prompt 9 requires harmless mock tools | Unintegrated | No real tool execution (intended) | SYNTHETIC_DEMONSTRATION |
| `InMemoryToolStore`, `InMemoryInvocationStore` | `security/mcp_gateway/{tool_registry:104, gateway:186}` | Persistent registry | None | Unintegrated | Registry is not durable | BLOCKING_IMPLEMENTATION |
| `Null*EventSink`, `NullApprovalNotifier` (6) | identity, trust, access_control, approval, mcp | Backend `EventManager` through an adapter | Backend side exists | Unintegrated | Security events are not published | BLOCKING_IMPLEMENTATION (event wiring, Prompt 16) |

### ML engine (DeepSeek)

| Mock | Location | Replacement | Avail. | Status | Class |
|---|---|---|---|---|---|
| `MockTaskAdapter` | `ml_engine/inference/inference_service.py:1709` | Trained baseline/transformer task adapters | Baseline artifacts exist (reports under `ml_engine/docs/reports/`). Serving is not verified in an assembled system | Unintegrated | BLOCKING_IMPLEMENTATION (until real adapters are verified) |
| `NullEventSink`, `InMemoryEventSink` | same file, `:973,980` | Backend events | Backend side exists | Unintegrated | TEST_ONLY / BLOCKING for Prompt 16 |
| `InMemorySecurityEventPublisher`, `NullSecurityEventPublisher` | `ml_engine/multi_agent/contracts.py:816,836` | Backend events | Same as above | Unintegrated | Same as above |
| `InMemoryCaseStore` | `ml_engine/multi_agent/decision_aggregator.py:1023` | Persistent case store | None | Unintegrated | BLOCKING_IMPLEMENTATION |
| `InMemoryDriftEventBus`, `NullDriftEventPublisher` | `ml_engine/adaptive_learning/drift_detector.py:1032,1052` | Backend events | Backend side exists | Unintegrated | TEST_ONLY / BLOCKING for Prompt 12 |
| `InMemoryApprovalQueue` | `ml_engine/adaptive_learning/model_update.py:202` | Devin's human approval service | Exists (in-memory itself) | Unintegrated | **BLOCKING_IMPLEMENTATION**: model promotion must go through the real approval path |
| `behavioral_analysis/*` | 3 × 0-byte files | — | **Not implemented** (D-ML-1) | — | BLOCKING_IMPLEMENTATION |
| `SyntheticStream`, `SyntheticModel`, `LocalRun`, `SyntheticCase`, `SyntheticDataset`, `SyntheticGraphGenerator` (+ configs), `SyntheticSecurityEventSource`, `InMemoryDatasetSource` | adaptive_learning, explainable_ai, multi_agent, federated_learning, graph_intelligence, training | Research and experiment fixtures | n/a | Used by experiments | SYNTHETIC_DEMONSTRATION (research) |
| Federated learning (`client.py`) | `ml_engine/federated_learning/` | — | Not verified for integration | — | OPTIONAL_FEATURE |

### Knowledge security (Qwen)

| Mock | Location | Replacement | Avail. | Status | Class |
|---|---|---|---|---|---|
| `LocalVectorStore` | `knowledge_security/vector_store/qdrant_client.py:415` | `QdrantVectorStore` (same file, `:115`) | Code exists, but **`qdrant-client` is in no requirements file** and no Qdrant server is available | Unintegrated | BLOCKING_IMPLEMENTATION (for production RAG) |
| `InMemoryVaultStore` | `knowledge_security/privacy/anonymizer.py:45` | Secure persistent vault | None | Unintegrated | **BLOCKING_IMPLEMENTATION**: pseudonym mappings are not durable |
| `InMemoryRecordStore` | `knowledge_security/privacy/data_retention.py:89` | Persistent retention records | None | Unintegrated | BLOCKING_IMPLEMENTATION |
| `SyntheticCollection`, `SyntheticCitationEnvironment`, fictional datasets | `knowledge_security/research/*`, `datasets/synthetic` | — | n/a | Research | SYNTHETIC_DEMONSTRATION |

### Digital twin (Cline)

| Mock | Location | Class |
|---|---|---|
| `SyntheticIdentity`, `SyntheticBusinessDocument` (`_Fictional`), `SyntheticRequest`, `SyntheticDataGenerator` | `digital_twin/simulator/virtual_enterprise.py:69,134`, `policy_simulation/policy_validator.py:67`, `synthetic_data/data_generator.py:111` | SYNTHETIC_DEMONSTRATION (by design: the twin must stay fictional. D-TWIN-3 weakens the fictional guard) |

### Frontend (OpenCode)

| Mock | Location | Guard | Class |
|---|---|---|---|
| Development mock auth | `frontend/src/services/authentication.ts:494` | `NODE_ENV=development` and `NEXT_PUBLIC_ENABLE_MOCK_AUTH=true`, no permissions, forced off in the image | TEST_ONLY (dev preview) |
| Development API mocks | `frontend/src/services/development-mock-api.ts` | `NEXT_PUBLIC_ENABLE_API_MOCKS=true`, labelled `development-mock`, forced off in the image | TEST_ONLY. They stand in for gateway readers that are missing (see `frontend/API_COMPATIBILITY_MATRIX.md`) |
| Playwright loopback fixtures | `frontend/tests/` | Test runner only | TEST_ONLY |

### Monitoring and infrastructure (Cline)

No mock metric producers were found. Prometheus, Grafana and Alertmanager are reference configurations that have not
been started (no Docker). They are **OPTIONAL_FEATURE** until Prompt 20.

## 3. Summary

| Class | Count (approx.) | Meaning for release |
|---|---|---|
| BLOCKING_IMPLEMENTATION | ~25 | Blocks any claim of a production-ready integrated system |
| TEST_ONLY / dev fallback | ~12 | Keep. Configuration validation must keep them out of production |
| SYNTHETIC_DEMONSTRATION | ~16 | Keep. They must stay labelled |
| OPTIONAL_FEATURE | 2 (federated learning, monitoring stack) | Keep optional |
| REMOVED | 0 | — |

The largest gap is **persistence for the security domain**. Identity, sessions, policies, approvals and audit all use
in-memory stores, and the repository contains no persistent implementations for them. That is a product-feature gap
owned by Devin. Claude Code cannot close it, because AGENTS.md forbids it from implementing missing features.

## 4. Verification evidence

- Class inventory: `grep -rnE "^class (Mock|Stub|Fake|InMemory|Local|Synthetic|Null|Static)…"` over all service trees,
  excluding tests.
- Fail-closed paths: code inspection at the line references above. `backend/tests` passed (112 passed, 1 skipped) under
  the merged pins in an isolated venv. The component suites for every area passed (see
  [phase8_prompts_11_20_precondition_report.md](phase8_prompts_11_20_precondition_report.md)).
- None of the replacement paths has been exercised against real Postgres, Redis or Qdrant. **NOT_RUN**: no Docker.
