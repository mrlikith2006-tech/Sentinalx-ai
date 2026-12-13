"""Integration suite registry — the 21 boundary pairs and their status.

Modes:
- ``component-live``: real in-process service classes on both sides of
  the boundary (possibly with test-side protocol adapters; labeled).
- ``mock-boundary``: one or both sides are named test doubles because the
  real dependency is unavailable locally (DB, Redis, Qdrant, MLflow,
  external HTTP). Results are mock-based evidence only.
- ``phase8-pending``: genuine cross-service test prepared but gated on an
  integrated environment (SENTINEL_E2E_URL); Claude Code owns execution.

This registry is validated by test_suite_registry.py and summarized in
the integration report. It does NOT wire services together.
"""

from __future__ import annotations

SUITES = [
    # id, boundary pair, test file, mode, owners, notes
    {
        "id": "INT-01",
        "pair": "backend <-> database",
        "file": "test_backend_core_boundaries.py",
        "mode": "mock-boundary",
        "owners": ["Codex"],
        "notes": "PostgresDeliveryStore/RedisTransport are real classes but "
                 "need Postgres/Redis; MemoryDeliveryStore/MemoryTransport/"
                 "MockRiskHistory used and labeled. Phase 8: real Postgres.",
    },
    {
        "id": "INT-02",
        "pair": "backend <-> event manager",
        "file": "test_backend_core_boundaries.py",
        "mode": "component-live",
        "owners": ["Codex"],
        "notes": "Real EventManager + MemoryTransport + MemoryDeliveryStore; "
                 "publish/recover/fanout and org scoping verified in-process.",
    },
    {
        "id": "INT-03",
        "pair": "backend <-> authorization",
        "file": "test_backend_core_boundaries.py",
        "mode": "component-live",
        "owners": ["Codex", "Devin"],
        "notes": "api_access protocol implemented by a test adapter over the "
                 "real security AccessController (InMemoryPermissionStore). "
                 "Test-side glue only; no production adapter written.",
    },
    {
        "id": "INT-04",
        "pair": "backend <-> ML inference",
        "file": "test_backend_domain_boundaries.py",
        "mode": "mock-boundary",
        "owners": ["Codex", "DeepSeek"],
        "notes": "Inference/risk ports are protocol callables; ml_engine "
                 "inference requires torch models — mock provider used, "
                 "contract shapes asserted against ml_engine DTOs.",
    },
    {
        "id": "INT-05",
        "pair": "backend <-> knowledge security (RAG)",
        "file": "test_backend_domain_boundaries.py",
        "mode": "component-live",
        "owners": ["Codex", "Qwen"],
        "notes": "rag port callable contract-checked against "
                 "RetrievalValidator/SearchHit shapes; live retrieval "
                 "composition covered in test_knowledge_boundaries.py.",
    },
    {
        "id": "INT-06",
        "pair": "backend <-> privacy",
        "file": "test_backend_domain_boundaries.py",
        "mode": "component-live",
        "owners": ["Codex", "Qwen"],
        "notes": "privacy Assessment port contract-checked against "
                 "PrivacyEngine outcomes (allow/review/block vocabulary).",
    },
    {
        "id": "INT-07",
        "pair": "backend <-> digital twin",
        "file": "test_backend_domain_boundaries.py",
        "mode": "mock-boundary",
        "owners": ["Codex", "Cline", "OpenCode"],
        "notes": "Twin is a separate FastAPI service behind a verified "
                 "proxy; only reachable via HTTP in Phase 8. Domain-service "
                 "dict + TWIN_VERIFIED_PROXY flag contract asserted; real "
                 "call is phase8-pending (INT-P8-01).",
    },
    {
        "id": "INT-08",
        "pair": "identity <-> authorization",
        "file": "test_security_boundaries.py",
        "mode": "component-live",
        "owners": ["Devin"],
        "notes": "VerifiedPrincipal/SessionRecord -> PermissionActor -> "
                 "AccessController.check chain, org-scoped, deny-by-default.",
    },
    {
        "id": "INT-09",
        "pair": "authorization <-> human approval",
        "file": "test_security_boundaries.py",
        "mode": "component-live",
        "owners": ["Devin"],
        "notes": "ApprovalEngine create/decide/consume binding verified "
                 "against org/subject; approvals never create permission "
                 "grants (asserted); requester cannot self-decide.",
    },
    {
        "id": "INT-10",
        "pair": "authorization <-> MCP gateway",
        "file": "test_security_boundaries.py",
        "mode": "component-live",
        "owners": ["Devin"],
        "notes": "PolicyDecision/AccessController -> McpGateway invocation "
                 "gating; documents D-CONTRACT-5 vocabulary split "
                 "(require_approval vs approval_required) as a pinned finding.",
    },
    {
        "id": "INT-11",
        "pair": "ML inference <-> risk aggregation",
        "file": "test_intelligence_boundaries.py",
        "mode": "mock-boundary",
        "owners": ["DeepSeek", "Codex"],
        "notes": "Real InferenceResult DTO (MOCK origin, labeled) -> "
                 "backend risk_engine Signals.threat; unavailable inference "
                 "maps to unavailable factor, never zero/healthy.",
    },
    {
        "id": "INT-12",
        "pair": "behavioral intelligence <-> trust assessment",
        "file": "test_intelligence_boundaries.py",
        "mode": "mock-boundary",
        "owners": ["DeepSeek", "Devin"],
        "notes": "TrustSignals.behavioral is a documented placeholder the "
                 "baseline scorer ignores; ml_engine/behavioral_analysis is "
                 "unimplemented (0-byte modules) — pinned honestly, revisit "
                 "when DeepSeek lands detectors.",
    },
    {
        "id": "INT-13",
        "pair": "graph intelligence <-> risk assessment",
        "file": "test_intelligence_boundaries.py",
        "mode": "component-live",
        "owners": ["DeepSeek", "Codex"],
        "notes": "Real SecurityGraph -> GraphFeatureExtractor/"
                 "GraphAnomalyScorer/GraphRiskAnalyzer -> backend "
                 "risk_engine graph factor; non-synthetic graphs refused.",
    },
    {
        "id": "INT-14",
        "pair": "RAG <-> vector database",
        "file": "test_knowledge_boundaries.py",
        "mode": "component-live",
        "owners": ["Qwen"],
        "notes": "LocalVectorStore (real, deterministic) + RetrievalValidator "
                 "+ embedder doubles; org scoping, revocation, integrity. "
                 "Qdrant path is phase8-pending (driver unavailable locally).",
    },
    {
        "id": "INT-15",
        "pair": "RAG <-> privacy",
        "file": "test_knowledge_boundaries.py",
        "mode": "component-live",
        "owners": ["Qwen"],
        "notes": "RetrievalValidator privacy port -> real PrivacyEngine/"
                 "PII detector; sensitive content blocked or minimized "
                 "before context assembly.",
    },
    {
        "id": "INT-16",
        "pair": "multimodal validation <-> privacy",
        "file": "test_knowledge_boundaries.py",
        "mode": "component-live",
        "owners": ["Qwen"],
        "notes": "Text/image/document validators -> PrivacyEngine entity "
                 "assessment; extracted text privacy-scored; quarantine "
                 "recommendations preserved.",
    },
    {
        "id": "INT-17",
        "pair": "digital twin <-> simulation events",
        "file": "test_twin_research_boundaries.py",
        "mode": "component-live",
        "owners": ["Cline"],
        "notes": "SimulationEngine event stream -> API SimulationEventView/"
                 "state consistency; ground-truth separation asserted.",
    },
    {
        "id": "INT-18",
        "pair": "research experiments <-> MLflow",
        "file": "test_twin_research_boundaries.py",
        "mode": "mock-boundary",
        "owners": ["DeepSeek", "Qwen", "Cline"],
        "notes": "mlflow is not installed locally; experiment/registry "
                 "contract shapes asserted against ml_engine experiment "
                 "DTOs; real tracking server is phase8-pending.",
    },
    {
        "id": "INT-19",
        "pair": "frontend <-> backend API",
        "file": "test_frontend_infra_boundaries.py",
        "mode": "component-live",
        "owners": ["Codex", "OpenCode"],
        "notes": "Live TestClient HTTP: request validation, Envelope shape, "
                 "error envelope, pagination, org scoping — the same "
                 "contracts the frontend zod schemas mirror (cross-checked "
                 "in tests/api_contract).",
    },
    {
        "id": "INT-20",
        "pair": "frontend <-> WebSocket events",
        "file": "test_frontend_infra_boundaries.py",
        "mode": "component-live",
        "owners": ["Codex", "OpenCode"],
        "notes": "Real websocket_connect: dashboard_token grant, "
                 "DashboardConnected frame, EventFilter query validation, "
                 "policy-violation close codes, org-scoped delivery.",
    },
    {
        "id": "INT-21",
        "pair": "infrastructure health",
        "file": "test_frontend_infra_boundaries.py",
        "mode": "component-live",
        "owners": ["Codex", "Cline", "Copilot"],
        "notes": "Live /health, /health/live, /health/ready responses; "
                 "readiness semantics without DB/Redis (memory fallbacks).",
    },
    # --- Phase 8 genuine cross-service tests (Claude Code executes) ---
    {
        "id": "INT-P8-01",
        "pair": "backend <-> digital twin (real HTTP proxy)",
        "file": "test_phase8_boundaries.py",
        "mode": "phase8-pending",
        "owners": ["Claude Code", "Cline", "Codex"],
        "notes": "Requires running twin service + TWIN_VERIFIED_PROXY; "
                 "gated on SENTINEL_E2E_URL.",
    },
    {
        "id": "INT-P8-02",
        "pair": "backend <-> Postgres/Redis",
        "file": "test_phase8_boundaries.py",
        "mode": "phase8-pending",
        "owners": ["Claude Code", "Codex", "Cline"],
        "notes": "PostgresDeliveryStore/PostgresRiskHistory/PostgresWorkflowStore "
                 "+ RedisTransport against real services; gated on "
                 "SENTINEL_DATABASE_URL / SENTINEL_E2E_URL.",
    },
    {
        "id": "INT-P8-03",
        "pair": "RAG <-> Qdrant vector DB",
        "file": "test_phase8_boundaries.py",
        "mode": "phase8-pending",
        "owners": ["Claude Code", "Qwen"],
        "notes": "QdrantVectorStore against a live local Qdrant; cygrpc "
                 "driver was unavailable on the QA host.",
    },
    {
        "id": "INT-P8-04",
        "pair": "research <-> MLflow tracking server",
        "file": "test_phase8_boundaries.py",
        "mode": "phase8-pending",
        "owners": ["Claude Code", "DeepSeek"],
        "notes": "Real MLflow tracking; mlflow package absent locally.",
    },
    {
        "id": "INT-P8-05",
        "pair": "full assembled system smoke",
        "file": "test_phase8_boundaries.py",
        "mode": "phase8-pending",
        "owners": ["Claude Code"],
        "notes": "End-to-end request path across all services; exclusively "
                 "Claude Code's integration scope.",
    },
]

VALID_MODES = {"component-live", "mock-boundary", "phase8-pending"}
