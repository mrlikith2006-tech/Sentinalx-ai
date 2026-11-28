# Phase 1 dependencies and integration readiness — 1.0.0

## Dependency matrix

| Consumer | Required producer and interface | Optional or offline input | Behavior when absent |
|---|---|---|---|
| Codex gateway | Devin Identity, Authorization, approval and output controls; security/privacy checks; independent risk signals; scoped event publisher | RAG check only for retrieval; provider alias selected after allow | Mandatory failure stops processing. No provider call for deny or pending approval. |
| Devin | Backend Context, InferenceRequest, Risk, SecurityEvent and identity/policy references | Dashboard grant and MCP review adapter for enabled clients | No verified grant, no protected action. |
| DeepSeek | Verified organization, agent/evidence references, model version and runtime task | Candidate review and explanation submissions | Unavailable ML evidence contributes no usable coverage. |
| Qwen | Identity scope, policy/source references, gateway privacy and RAG ports | Synthetic media, corpus and research catalog | Unvalidated protected retrieval is withheld. |
| Cline | Backend simulation submission, scoped experiment references, PostgreSQL migration contract | Synthetic datasets, Redis for distributed event fanout | Simulations unavailable independently; readiness reflects required storage. |
| OpenCode | REST OpenAPI, event and WS schemas, access and dashboard grant adapters | Live notifications supplement REST history | Show 401/403/501/503 or disconnected state; do not invent data. |
| GitHub Copilot | Owner fixtures, pinned backend manifests, frozen schema validator | PostgreSQL binaries for integration; owner CI evidence | Missing required environment is skipped/blocked evidence, never a pass. |
| Claude Code | All owner-provided ports and compatible versions, validated release inputs | Explicitly labeled mocks for wiring smoke tests | Record incompatible/unavailable/mock_only and escalate to owner. |

## Integration readiness matrix

| Boundary | Contract and backend status | Missing production dependency or exit evidence |
|---|---|---|
| Identity, independent authorization, approval, MCP | Typed ports, gateway enforcement and reference reads implemented; default verification fails closed; MCP submission unbound | Devin adapter with negative and expiry cases, scoped issuer/policy configuration |
| Security events and audit | Versioned event schema, tenant-scoped storage and live notification contract; audit reference reads implemented | Devin integrity service, live Redis interoperability and recovery operations |
| ML, behavior, graph, adaptive detection, explanation | Signals, runtime roles, scoring consumer and submission contracts available; model implementations absent | DeepSeek model/version evidence, model-owner review and latency verification |
| RAG, privacy, multimodal, research | Gateway checks and submission contracts, research metadata read API; media review artifact specified | Qwen source/asset controls and actual validation evidence; no multimodal network endpoint |
| Twin, benchmarks, infrastructure | Simulation submission contract and database-backed experiment/benchmark reads; health probes implemented | Cline simulation adapter, sandbox/limits evidence, target deployment and real benchmark measurements |
| Frontend | REST/WS schemas and backend contract tests available; production subscription requires DashboardAccess | OpenCode UI, credential transport and scoped reconnect tests |
| QA and delivery | Backend test suite and v1 integrity verifier available; CI/CD policy specified | Copilot CI implementation, Python 3.12 job and release evidence |
| Integration | Adapter seams and compatibility result format available; no cross-service release certified | Claude composition, supported versions, live tenant-scoped smoke evidence from each owner |

These states distinguish implementation from specification. A frozen contract records what can be integrated; it does not certify a downstream service or authorize deployment.
