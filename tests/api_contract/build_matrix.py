"""Build the API/service contract compatibility matrix.

Emits tests/api_contract/compatibility_matrix.yaml — the deliverable
matrix with provider, consumer, endpoint/interface, contract version,
expected vs actual schema, compatibility status, blocking issue, and
responsible agent. Regenerate after contract changes:

    python tests/api_contract/build_matrix.py
"""

from __future__ import annotations

from pathlib import Path

import yaml

REPO = Path(__file__).resolve().parents[2]
OUT = Path(__file__).parent / "compatibility_matrix.yaml"

# Compatibility statuses:
#   compatible    — verified aligned in this pass
#   incompatible  — confirmed mismatch; blocking issue recorded
#   unverified    — surface exists but cross-service check not runnable here
#   placeholder   — contract artifact declared but empty/absent

MATRIX = [
    # --- Backend (Codex) providers ---
    {
        "provider": "backend", "provider_agent": "Codex",
        "consumer": "frontend", "consumer_agent": "OpenCode",
        "interface": "REST /api/v1/* + /v1/* (OpenAPI 3.x)",
        "contract_version": "1.0.0",
        "expected": "backend/contracts/openapi.yaml + rest.py DTOs",
        "actual": "frontend/src/types/generated-api.ts (openapi-typescript 7.13.0)",
        "status": "compatible",
        "blocking_issue": None,
        "evidence": "test_consumer_provider.py::test_generated_types_in_sync",
    },
    {
        "provider": "backend", "provider_agent": "Codex",
        "consumer": "frontend", "consumer_agent": "OpenCode",
        "interface": "zod mirror schemas (src/lib/api/schemas.ts)",
        "contract_version": "1.0",
        "expected": "rest.py records, ListQuery, Envelope, Event",
        "actual": "strictObject zod schemas",
        "status": "compatible",
        "blocking_issue": None,
        "evidence": "test_consumer_provider.py::TestZodBackendAlignment",
    },
    {
        "provider": "backend", "provider_agent": "Codex",
        "consumer": "frontend", "consumer_agent": "OpenCode",
        "interface": "WebSocket /api/v1/events/ws frames",
        "contract_version": "1.0",
        "expected": "security_events.Event + DashboardConnected/Notification",
        "actual": "WebSocketEventSchema + DashboardFrameSchema (zod)",
        "status": "compatible",
        "blocking_issue": None,
        "evidence": "test_events_contracts.py + test_consumer_provider.py",
    },
    {
        "provider": "backend", "provider_agent": "Codex",
        "consumer": "security", "consumer_agent": "Devin",
        "interface": "Decision outcome vocabulary",
        "contract_version": "1.0.0",
        "expected": "Decision.outcome Literal[allow|deny|approval_required]",
        "actual": "Outcome enum {allow, deny, require_approval, unavailable}",
        "status": "incompatible",
        "blocking_issue": (
            "D-CONTRACT-1: security emits 'require_approval' and 'unavailable' "
            "which the frozen backend Decision Literal cannot represent; an "
            "adapter mapping is required at the boundary (Claude Code)."
        ),
        "evidence": "test_consumer_provider.py::test_decision_outcome_vocabularies",
    },
    {
        "provider": "backend", "provider_agent": "Codex",
        "consumer": "ml_engine", "consumer_agent": "DeepSeek",
        "interface": "risk/explainability/behavior/graph endpoints",
        "contract_version": "1.0.0",
        "expected": "rest.py AnalysisRequest family + Envelope[Page[T]]",
        "actual": "ml_engine.multi_agent.contracts + inference DTOs",
        "status": "unverified",
        "blocking_issue": (
            "D-CONTRACT-2: ml_engine DTOs are not yet aligned to the frozen "
            "AnalysisRequest/Envelope wire shape; requires Phase 8 "
            "integration verification (Claude Code)."
        ),
        "evidence": "test_model_contracts.py domain sweep",
    },
    {
        "provider": "backend", "provider_agent": "Codex",
        "consumer": "knowledge_security", "consumer_agent": "Qwen",
        "interface": "RAG/privacy/multimodal endpoints (/api/v1/rag|privacy)",
        "contract_version": "1.0.0",
        "expected": "RetrievalRequest/PrivacyRequest -> Envelope responses",
        "actual": "rag_security/vector_store/privacy/multimodal contracts",
        "status": "unverified",
        "blocking_issue": (
            "D-CONTRACT-3: knowledge DTOs use their own envelopes; boundary "
            "adapter conformance pending Phase 8 (Claude Code)."
        ),
        "evidence": "test_model_contracts.py domain sweep",
    },
    {
        "provider": "backend", "provider_agent": "Codex",
        "consumer": "digital_twin", "consumer_agent": "Cline",
        "interface": "digital-twin endpoints + SimulationState vocabulary",
        "contract_version": "1.0.0",
        "expected": "SimulationRequest -> twin API schemas",
        "actual": "api.schemas.SimulationState vs simulator.types.SimulationState",
        "status": "incompatible",
        "blocking_issue": (
            "D-CONTRACT-4: twin API uses {pending,running,paused,completed,"
            "failed,cancelled}; engine uses {created,initializing,ready,"
            "running,paused,completed,failed,cancelled} — 'pending' vs "
            "'created/initializing/ready' vocabularies diverge; boundary "
            "mapping required (Claude Code + Cline)."
        ),
        "evidence": "test_consumer_provider.py::test_twin_simulation_state_vocabularies",
    },
    # --- Security service internal/provider boundaries ---
    {
        "provider": "security.zero_trust", "provider_agent": "Devin",
        "consumer": "security.mcp_gateway", "consumer_agent": "Devin",
        "interface": "authorization outcome -> invocation outcome",
        "contract_version": "internal",
        "expected": "consistent approval-required vocabulary",
        "actual": "Outcome.REQUIRE_APPROVAL='require_approval' vs InvocationOutcome.APPROVAL_REQUIRED='approval_required'",
        "status": "incompatible",
        "blocking_issue": (
            "D-CONTRACT-5: intra-service vocabulary split — zero_trust uses "
            "'require_approval', mcp_gateway/audit comments/backend use "
            "'approval_required'. Internal adapter or enum alignment needed "
            "(Devin)."
        ),
        "evidence": "policy_engine.Outcome vs gateway.InvocationOutcome",
    },
    {
        "provider": "security.mcp_gateway", "provider_agent": "Devin",
        "consumer": "external MCP clients", "consumer_agent": "n/a",
        "interface": "tool invocation contract",
        "contract_version": "internal",
        "expected": "tool_registry.ToolRecord + validator DTOs",
        "actual": "ValidationErrorDetail lacks extra='forbid'",
        "status": "compatible",
        "blocking_issue": (
            "Observation O-CONTRACT-1 (MINOR): ValidationErrorDetail has no "
            "explicit extra policy — error detail DTO, low risk (Devin)."
        ),
        "evidence": "test_model_contracts.py::test_mcp_tool_schemas_closed",
    },
    # --- Knowledge service ---
    {
        "provider": "knowledge_security.vector_store", "provider_agent": "Qwen",
        "consumer": "knowledge_security.rag_security", "consumer_agent": "Qwen",
        "interface": "SearchHit/IndexedDocument DTOs",
        "contract_version": "internal",
        "expected": "extra='forbid' closed DTOs like Evidence schemas",
        "actual": "SearchHit/IndexedDocument/StoreMetrics lack extra='forbid'",
        "status": "compatible",
        "blocking_issue": (
            "Observation O-KNOW-1 (MINOR, carried from Phase 4 QA): store DTOs "
            "permit extra fields — inconsistent with Evidence schema "
            "strictness (Qwen)."
        ),
        "evidence": "tests/unit knowledge vector store QA",
    },
    # --- Twin service ---
    {
        "provider": "digital_twin.api", "provider_agent": "Cline",
        "consumer": "frontend", "consumer_agent": "OpenCode",
        "interface": "twin-benchmark-contract.ts <-> twin API schemas",
        "contract_version": "internal",
        "expected": "benchmarkRequest/Result zod vs api.schemas Benchmark*",
        "actual": "frontend/src/lib/api/twin-benchmark-contract.ts",
        "status": "unverified",
        "blocking_issue": (
            "D-CONTRACT-6: twin benchmark zod contract not yet diffed against "
            "api.schemas BenchmarkRequest/BenchmarkResultView field-by-field "
            "(Phase 8, Claude Code)."
        ),
        "evidence": "pending",
    },
    # --- Integration placeholders (Claude Code) ---
    {
        "provider": "integration/contracts", "provider_agent": "Claude Code",
        "consumer": "all services", "consumer_agent": "all",
        "interface": "service_registry.yaml + compatibility_matrix.yaml",
        "contract_version": "n/a",
        "expected": "populated registry + matrix",
        "actual": "0-byte placeholder files",
        "status": "placeholder",
        "blocking_issue": (
            "D-CONTRACT-7: integration/contracts/*.yaml are empty "
            "placeholders; Claude Code must populate during Phase 8 wiring."
        ),
        "evidence": "filesystem check",
    },
]


def main() -> None:
    doc = {
        "schema": "sentinelai-x/contract-compatibility-matrix/1",
        "generated_by": "tests/api_contract/build_matrix.py",
        "note": (
            "Statuses: compatible (verified aligned), incompatible (confirmed "
            "mismatch — blocking_issue required), unverified (check pending "
            "Phase 8), placeholder (artifact absent). Automated contract "
            "checks do not establish runtime integration."
        ),
        "entries": MATRIX,
    }
    OUT.write_text(yaml.safe_dump(doc, sort_keys=False, allow_unicode=True), encoding="utf-8")
    counts = {}
    for e in MATRIX:
        counts[e["status"]] = counts.get(e["status"], 0) + 1
    print(f"wrote {OUT} — {len(MATRIX)} entries {counts}")


if __name__ == "__main__":
    main()
